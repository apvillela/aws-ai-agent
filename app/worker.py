"""
Queue consumer: install setup, enrichment, CRM write-back, HOT-lead tasks, and the
scheduled HubSpot reconciliation.

Event-driven without a broker. Inserting a job fires pg_notify, which wakes this loop
through LISTEN; the IDLE_WAIT timeout only exists to pick up jobs whose retry backoff
has expired, since nothing notifies on those.
"""

import os
import time
from collections import defaultdict
from datetime import datetime, timezone

import psycopg

import cnpj
import db
import hubspot as hs
import scoring
from agent import enrich_lead

IDLE_WAIT = 5
# On by default: it is what scores contacts deferred by the quota (the webhook already
# answered 200 for them). Dedup keeps it from re-buying anything.
POLL_ENABLED = os.environ.get("HUBSPOT_POLL_ENABLED", "true").lower() == "true"
POLL_INTERVAL = int(os.environ.get("HUBSPOT_POLL_MINUTES", "15")) * 60
JOURNAL_ENABLED = (os.environ.get("HUBSPOT_JOURNAL_ENABLED", "true").lower() == "true"
                   and bool(os.environ.get("HUBSPOT_CLIENT_ID")))
JOURNAL_INTERVAL = 60
USE_LLM = os.environ.get("USE_LLM", "true").lower() == "true"


def _tenant(tenant_id: int) -> dict | None:
    tenant = db.get_tenant(tenant_id)
    return tenant if tenant and tenant["status"] == "active" else None


def tenant_icp(tenant: dict) -> tuple[dict, list[dict]]:
    """The tenant's ICP and its RAG documents; the demo tenant uses the example ICP."""
    icp = tenant.get("icp") or scoring.DEFAULT_ICP
    docs = [d for d in db.icp_docs(tenant["id"]) if d["categoria"] in ("positivo", "red_flag")]
    return icp, docs or icp.get("perfis", [])


# ── install: create the contact properties in the new portal ──────────────────

def install(job: dict) -> None:
    tenant = _tenant(job["tenant_id"])
    if tenant:
        created = hs.ensure_properties(tenant)
        print(f"Portal {tenant['hub_id']}: properties ready ({len(created)} created)")
        try:
            hs.ensure_uninstall_subscription(tenant["hub_id"])
        except Exception as exc:  # optional: invalid_grant on refresh still detects the uninstall
            print(f"WARN portal {tenant['hub_id']}: uninstall journal subscription failed: {exc}")


# ── enrich: lead → agent → leads table ────────────────────────────────────────

def enrich(job: dict) -> None:
    body = job["payload"]
    tenant = _tenant(job["tenant_id"])
    if not tenant:
        print(f"Dropping lead {body['lead_id']}: tenant {job['tenant_id']} is not active")
        return
    icp, docs = tenant_icp(tenant)
    result = enrich_lead(body, icp, docs, tenant_id=tenant["id"], cache=db.DbCache(),
                         budget=db.DbBudget(tenant), use_llm=USE_LLM, hot_threshold=tenant["hot_threshold"])
    empresa = result["empresa"] or {}

    # Writing the row also enqueues crm_sync (and hot_task for HOT leads) in the same
    # transaction: see the leads_crm_sync trigger. Demo leads have no contact id and stop here.
    db.upsert_lead({
        "lead_id":             body["lead_id"],
        "tenant_id":           tenant["id"],
        "company_name":        empresa.get("nome_fantasia") or empresa.get("razao_social") or body.get("company_name"),
        "sector":              empresa.get("cnae_descricao") or body.get("industry"),
        "company_size":        body.get("numemployees"),
        "email_domain":        result["email_domain"],
        "source":              body.get("source"),
        "hubspot_contact_id":  body.get("hubspot_contact_id"),
        "owner_id":            body.get("owner_id"),
        "received_at":         body.get("received_at"),
        "score":               result["score"],
        "tier":                result["tier"],
        "summary":             result["summary"],
        "rag_similarity":      result["rag_similarity"],
        "rag_context_snippet": result["rag_context_snippet"],
        "cnpj":                result["cnpj"],
        "cnpj_fonte":          result["cnpj_fonte"],
        "cnpj_prova":          result["cnpj_prova"],
        "cnpj_evidencias":     result["cnpj_evidencias"],
        "empresa":             result["empresa"],
        "fatores":             result["fatores"],
        "llm_used":            result["llm_used"],
        "processed_at":        datetime.now(timezone.utc),
        "status":              "enriched",
    })
    print(f"Saved lead {body['lead_id']}: tier={result['tier']} score={result['score']} "
          f"cnpj={'yes' if result['cnpj'] else 'no'} llm={result['llm_used']}")


# ── crm_sync: scored lead → HubSpot sentinel_* properties ─────────────────────

def _epoch_ms(value: str | None) -> str | None:
    if not value:
        return None
    return str(int(datetime.fromisoformat(value).timestamp() * 1000))


def _contact_update(job: dict) -> dict:
    p = job["payload"]
    properties = {
        "sentinel_score": str(p["score"]) if p.get("score") is not None else None,
        "sentinel_tier": p.get("tier"),
        "sentinel_motivo": (p.get("summary") or "")[:hs.SUMMARY_MAX],
        "sentinel_cnpj": cnpj.fmt(p["cnpj"]) if p.get("cnpj") else None,
        "sentinel_cnpj_fonte": p.get("cnpj_prova") or None,
        "sentinel_scored_at": _epoch_ms(p.get("processed_at")),
    }
    return {"id": p["hubspot_contact_id"], "properties": {k: v for k, v in properties.items() if v is not None}}


def crm_sync(jobs: list[dict]) -> None:
    """
    Per tenant, so one portal's revoked token or bad data never fails another portal's
    jobs. Inside a tenant, a failed batch falls back to one call per contact, so a single
    deleted or merged contact doesn't drag the other nine into the dead-letter state.
    """
    by_tenant: dict[int, list[dict]] = defaultdict(list)
    for job in jobs:
        by_tenant[job["tenant_id"]].append(job)
    for tenant_id, tenant_jobs in by_tenant.items():
        tenant = _tenant(tenant_id)
        if not tenant:
            db.ack([j["id"] for j in tenant_jobs])
            continue
        # Later jobs win: a batch can hold several revisions of one contact.
        latest = {j["payload"]["hubspot_contact_id"]: j for j in tenant_jobs}
        try:
            hs.update_contacts(tenant, [_contact_update(j) for j in latest.values()])
            db.ack([j["id"] for j in tenant_jobs])
            print(f"Synced {len(latest)} contact(s) back to portal {tenant['hub_id']}")
            continue
        except hs.Uninstalled:
            print(f"Portal {tenant['hub_id']} revoked the app: deleting its data")
            db.uninstall_tenant(tenant_id)
            continue
        except Exception as exc:
            print(f"WARN crm_sync batch for portal {tenant['hub_id']} failed ({exc}); retrying one by one")
        for contact_id, job in latest.items():
            same_contact = [j for j in tenant_jobs if j["payload"]["hubspot_contact_id"] == contact_id]
            try:
                hs.update_contacts(tenant, [_contact_update(job)])
                db.ack([j["id"] for j in same_contact])
            except hs.Uninstalled:
                db.uninstall_tenant(tenant_id)
                break
            except Exception as exc:
                for j in same_contact:
                    db.fail(j, f"{type(exc).__name__}: {exc}")


# ── hot_task: a task in the owner's queue (at most one per contact) ───────────

def hot_task(job: dict) -> None:
    p = job["payload"]
    tenant = _tenant(job["tenant_id"])
    if not tenant or not tenant["create_hot_tasks"]:
        return
    company = (p.get("company_name") or "empresa do lead").title().rstrip(". ")
    task_id = hs.create_task(
        tenant, p["hubspot_contact_id"], p.get("owner_id"),
        subject=f"Lead HOT ({float(p['score']):.0f}): {company}. Ligar hoje",
        body=f"{p.get('summary') or ''}\n\nCriado pelo Sentinel.",
    )
    print(f"Task {task_id} created for contact {p['hubspot_contact_id']} on portal {tenant['hub_id']}")


# ── Scheduled reconciliation ──────────────────────────────────────────────────

def poll_hubspot() -> None:
    """
    Covers what the webhook leaves open: contacts that predate the install, deliveries
    HubSpot gave up retrying, leads deferred by the quota. Dedup keys make it safe: a
    contact whose job is pending, done or dead is never enqueued again.
    """
    for tenant in db.active_hubspot_tenants():
        try:
            contacts = hs.search_unscored(tenant)
            leads = [lead for lead in (hs.to_lead(c, tenant) for c in contacts) if lead]
            result = hs.publish(tenant, leads)
            print(f"Poll portal {tenant['hub_id']}: {len(contacts)} unscored, {result}")
        except hs.Uninstalled:
            print(f"Portal {tenant['hub_id']} revoked the app: deleting its data")
            db.uninstall_tenant(tenant["id"])
        except Exception as exc:  # one broken portal must not stop the others from being polled
            print(f"ERROR poll portal {tenant['hub_id']}: {type(exc).__name__}: {exc}")


def _occurred_at(value) -> datetime | None:
    """HubSpot sends ISO-8601 (with Z) in the journal; accept epoch milliseconds and naive times too."""
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
        parsed = datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def read_lifecycle_journal() -> int:
    """Apply uninstall events from HubSpot's webhooks journal. Returns how many portals it removed."""
    removed = 0
    for events, offset in hs.journal_files(db.journal_offset()):
        for event in events:
            try:
                if not hs.is_uninstall(event) or not event.get("portalId"):
                    continue
                tenant = db.tenant_by_hub(event["portalId"])
                occurred = _occurred_at(event.get("occurredAt"))
                if occurred is None:
                    print(f"WARN journal event without a usable occurredAt, skipped: {str(event)[:200]}")
                    continue
                # A replayed or late event must not remove a portal that reinstalled afterwards.
                if tenant and tenant["status"] == "active" and occurred > tenant["installed_at"]:
                    print(f"Portal {tenant['hub_id']} uninstalled the app (journal): deleting its data")
                    db.uninstall_tenant(tenant["id"])
                    removed += 1
            except Exception as exc:  # one bad entry must not block every later uninstall
                print(f"ERROR journal event {str(event)[:200]}: {type(exc).__name__}: {exc}")
        db.save_journal_offset(offset)
    return removed


def ensure_subscriptions() -> None:
    """Retry the per-portal uninstall subscription for portals whose install-time attempt failed."""
    for tenant in db.active_hubspot_tenants():
        try:
            if hs.ensure_uninstall_subscription(tenant["hub_id"]):
                print(f"Portal {tenant['hub_id']}: uninstall journal subscription created")
        except Exception as exc:
            print(f"WARN portal {tenant['hub_id']}: uninstall journal subscription failed: {exc}")


# ── Loop ──────────────────────────────────────────────────────────────────────

HANDLERS = {"install": install, "enrich": enrich, "hot_task": hot_task}


def _run(job: dict, handler) -> None:
    try:
        handler(job)
        db.ack([job["id"]])
    except hs.Uninstalled:
        print(f"Tenant {job['tenant_id']} revoked the app: deleting its data")
        db.uninstall_tenant(job["tenant_id"])
    except Exception as exc:
        print(f"ERROR {handler.__name__} job {job['id']} (attempt {job['attempts']}): {type(exc).__name__}: {exc}")
        db.fail(job, f"{type(exc).__name__}: {exc}")


def drain() -> bool:
    worked = False
    for topic, handler in HANDLERS.items():
        for job in db.claim(topic, limit=1):
            worked = True
            _run(job, handler)

    batch = db.claim("crm_sync", limit=10)
    if batch:
        worked = True
        crm_sync(batch)
    return worked


def main() -> None:
    db.migrate()
    listener = psycopg.connect(db.DATABASE_URL, autocommit=True)
    listener.execute("LISTEN jobs")

    # With several workers running, only the one holding this lock runs the poller.
    is_scheduler = (POLL_ENABLED or JOURNAL_ENABLED) and db.conn().execute(
        "SELECT pg_try_advisory_lock(hashtext('sentinel-hubspot-poll')) AS ok"
    ).fetchone()["ok"]
    next_poll = time.monotonic()
    next_journal = time.monotonic()
    next_subscriptions = time.monotonic()
    next_purge = time.monotonic()

    print(f"Worker started (hubspot poll: {'on' if is_scheduler and POLL_ENABLED else 'off'}, "
          f"uninstall journal: {'on' if is_scheduler and JOURNAL_ENABLED else 'off'}, llm: {USE_LLM})")
    while True:
        if is_scheduler and POLL_ENABLED and time.monotonic() >= next_poll:
            next_poll = time.monotonic() + POLL_INTERVAL
            try:
                poll_hubspot()
            except Exception as exc:
                print(f"ERROR hubspot poll: {type(exc).__name__}: {exc}")

        if is_scheduler and JOURNAL_ENABLED and time.monotonic() >= next_subscriptions:
            next_subscriptions = time.monotonic() + 3600
            ensure_subscriptions()

        if is_scheduler and JOURNAL_ENABLED and time.monotonic() >= next_journal:
            next_journal = time.monotonic() + JOURNAL_INTERVAL
            try:
                read_lifecycle_journal()
            except Exception as exc:
                print(f"ERROR reading the uninstall journal: {type(exc).__name__}: {exc}")

        if time.monotonic() >= next_purge:
            next_purge = time.monotonic() + 3600
            purged = db.purge_old_jobs()
            if purged:
                print(f"Purged {purged} finished job(s) older than {db.DONE_RETENTION_DAYS} days")

        if not drain():
            for _ in listener.notifies(timeout=IDLE_WAIT, stop_after=1):
                pass


if __name__ == "__main__":
    main()
