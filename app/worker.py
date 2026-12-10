"""
Queue consumer: enrichment, CRM write-back, and the scheduled HubSpot reconciliation.

Event-driven without a broker. Inserting a job fires pg_notify, which wakes this loop
through LISTEN; the IDLE_WAIT timeout only exists to pick up jobs whose retry backoff
has expired, since nothing notifies on those.
"""

import os
import time
from datetime import datetime, timezone

import psycopg

import db
import hubspot as hs
from agent import enrich_lead

IDLE_WAIT = 5
POLL_ENABLED = os.environ.get("HUBSPOT_POLL_ENABLED", "false").lower() == "true"
POLL_INTERVAL = int(os.environ.get("HUBSPOT_POLL_MINUTES", "15")) * 60

SUMMARY_MAX = 65536  # HubSpot's limit for a multi-line text property


# ── enrich: lead → agent → leads table ────────────────────────────────────────

def enrich(job: dict) -> None:
    body = job["payload"]
    print(f"Processing lead {body['lead_id']}: {body.get('company_name', 'unknown')}")

    enrichment = enrich_lead(body, verbose=False)

    # Writing the row also enqueues the crm_sync job, in the same transaction (see the
    # leads_crm_sync trigger). Manual leads carry no hubspot_contact_id and never sync.
    db.upsert_lead({
        "lead_id":             body["lead_id"],
        "company_name":        body.get("company_name"),
        "sector":              body.get("sector"),
        "company_size":        body.get("company_size"),
        "budget_signal":       body.get("budget_signal"),
        "contact_email":       body.get("contact_email"),
        "source":              body.get("source"),
        "hubspot_contact_id":  body.get("hubspot_contact_id"),
        "received_at":         body.get("received_at"),
        "score":               enrichment.get("score", 0),
        "tier":                enrichment.get("tier", "COLD"),
        "summary":             enrichment.get("summary", ""),
        "rag_similarity":      enrichment.get("rag_similarity", 0),
        "rag_context_snippet": enrichment.get("rag_context_snippet", ""),
        "processed_at":        datetime.now(timezone.utc),
        "status":              "enriched",
    })
    print(f"Saved lead {body['lead_id']}: tier={enrichment.get('tier')}, score={enrichment.get('score')}")


# ── crm_sync: scored lead → HubSpot sentinel_* properties ─────────────────────

def crm_sync(jobs: list[dict]) -> None:
    updates = {}
    for job in jobs:
        p = job["payload"]
        properties = {
            "sentinel_score": str(p["score"]) if p.get("score") is not None else None,
            "sentinel_tier": p.get("tier"),
            "sentinel_summary": (p.get("summary") or "")[:SUMMARY_MAX],
            "sentinel_scored_at": p.get("processed_at"),
        }
        # Later jobs win: a batch can hold several revisions of one contact.
        updates[p["hubspot_contact_id"]] = {
            "id": p["hubspot_contact_id"],
            "properties": {k: v for k, v in properties.items() if v is not None},
        }

    hs.update_contacts(list(updates.values()))
    print(f"Synced {len(updates)} contact(s) back to HubSpot")


# ── Scheduled reconciliation ──────────────────────────────────────────────────

def poll_hubspot() -> None:
    """
    Covers what the webhook leaves open: contacts that predate the integration,
    deliveries HubSpot gave up retrying, and portals where webhooks are unavailable.
    """
    contacts = hs.search_unscored()
    leads = [lead for lead in map(hs.to_lead, contacts) if lead]
    queued = hs.publish(leads)
    print(f"Poll: {len(contacts)} unscored contact(s), {queued} queued, {len(contacts) - len(leads)} unmappable")


# ── Loop ──────────────────────────────────────────────────────────────────────

def drain() -> bool:
    worked = False

    for job in db.claim("enrich", limit=1):
        worked = True
        try:
            enrich(job)
            db.ack([job["id"]])
        except Exception as exc:
            print(f"ERROR enrich job {job['id']} (attempt {job['attempts']}): {type(exc).__name__}: {exc}")
            db.fail(job, str(exc))

    batch = db.claim("crm_sync", limit=10)
    if batch:
        worked = True
        try:
            crm_sync(batch)
            db.ack([j["id"] for j in batch])
        except Exception as exc:
            print(f"ERROR crm_sync batch of {len(batch)}: {type(exc).__name__}: {exc}")
            for job in batch:
                db.fail(job, str(exc))

    return worked


def main() -> None:
    listener = psycopg.connect(db.DATABASE_URL, autocommit=True)
    listener.execute("LISTEN jobs")

    # With several workers running, only the one holding this lock runs the poller.
    is_scheduler = POLL_ENABLED and db.conn().execute(
        "SELECT pg_try_advisory_lock(hashtext('sentinel-hubspot-poll')) AS ok"
    ).fetchone()["ok"]
    next_poll = time.monotonic()

    print(f"Worker started (hubspot poll: {'on' if is_scheduler else 'off'})")
    while True:
        if is_scheduler and time.monotonic() >= next_poll:
            next_poll = time.monotonic() + POLL_INTERVAL
            try:
                poll_hubspot()
            except Exception as exc:
                print(f"ERROR hubspot poll: {type(exc).__name__}: {exc}")

        if not drain():
            for _ in listener.notifies(timeout=IDLE_WAIT, stop_after=1):
                pass


if __name__ == "__main__":
    main()
