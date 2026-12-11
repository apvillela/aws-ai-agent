"""
Postgres access shared by the API and the worker: connection, job queue, quotas, tenants,
caches and LLM cost accounting.

The queue is a plain table claimed with FOR UPDATE SKIP LOCKED, so any number of workers
can pull from it without ever handing the same job to two of them.
"""

import json
import os
import threading
from typing import Any

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://sentinel:sentinel@localhost:5432/sentinel")
MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "3"))
VISIBILITY_TIMEOUT = int(os.environ.get("VISIBILITY_TIMEOUT", "300"))  # seconds
OVERAGE_TOLERANCE = 0.20  # the plan's monthly quota may be exceeded by 20%, with a warning
GLOBAL_LLM_BUDGET_USD = float(os.environ.get("LLM_DAILY_BUDGET_USD", "2.00"))  # all tenants

_local = threading.local()


def conn() -> psycopg.Connection:
    """
    One autocommit connection per thread, reopened if the server dropped it. Per thread,
    not per process: FastAPI runs handlers in a threadpool, and a shared connection would
    let one request's statements land inside another's transaction or advisory lock.
    """
    c = getattr(_local, "conn", None)
    if c is None or c.closed:
        c = psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row)
        register_vector(c)
        _local.conn = c
    return c


def migrate() -> None:
    """Apply app/schema.sql (idempotent) so an existing volume picks up new tables and columns."""
    path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with conn().transaction():
        conn().execute("SELECT pg_advisory_xact_lock(hashtext('sentinel-migrate'))")
        conn().execute(open(path, encoding="utf-8").read())


# ── Token encryption ──────────────────────────────────────────────────────────

def _fernet():
    from cryptography.fernet import Fernet

    key = os.environ.get("TOKEN_ENCRYPTION_KEY", "")
    if not key:
        # Fails closed: no key means no OAuth tokens are stored or read, ever in plaintext.
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not set")
    return Fernet(key.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()


# ── Queue ─────────────────────────────────────────────────────────────────────

def enqueue(topic: str, payloads: list[dict], tenant_id: int = 1,
            dedup_keys: list[str | None] | None = None) -> int:
    """Insert jobs; a dedup_key already seen for this topic (any status) is skipped."""
    inserted = 0
    keys = dedup_keys or [None] * len(payloads)
    for payload, key in zip(payloads, keys):
        row = conn().execute(
            "INSERT INTO jobs (topic, tenant_id, payload, dedup_key) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (topic, dedup_key) DO NOTHING RETURNING id",
            (topic, tenant_id, Jsonb(payload), key),
        ).fetchone()
        inserted += bool(row)
    return inserted


def lead_usage(tenant_id: int) -> dict:
    return conn().execute(
        """
        SELECT count(*) FILTER (WHERE created_at > now() - interval '1 day') AS day,
               count(*) FILTER (WHERE created_at >= date_trunc('month', now())) AS month
        FROM jobs
        WHERE tenant_id = %s AND topic = 'enrich'
          AND created_at >= least(date_trunc('month', now()), now() - interval '1 day')
        """,
        (tenant_id,),
    ).fetchone()


def enqueue_leads(tenant: dict, leads: list[dict]) -> dict:
    """
    The only way leads enter the enrichment queue (API, webhook and poller all call it), so
    the quotas hold on every path. Per tenant: a daily cost fuse, and the plan's monthly
    quota with +20% tolerance. Crossing the plan quota logs a warning once a month; leads
    over the cap are not queued, and the poller picks them up again when room frees up.
    """
    out = {"queued": 0, "duplicates": 0, "over_quota": 0, "warning": None}
    if not leads:
        return out
    tenant_id = tenant["id"]
    with conn().transaction():
        # Serialises concurrent webhook deliveries for one tenant so they can't both
        # read the same remaining room and overshoot the quota together.
        conn().execute("SELECT pg_advisory_xact_lock(hashtext('sentinel-quota'), %s::int)", (tenant_id,))
        usage = lead_usage(tenant_id)
        month_cap = int(tenant["monthly_lead_quota"] * (1 + OVERAGE_TOLERANCE))
        room = max(0, min(tenant["daily_lead_quota"] - usage["day"], month_cap - usage["month"]))
        for lead in leads:
            if room <= 0:
                key = lead.get("dedup_key") or lead["lead_id"]
                seen = conn().execute("SELECT 1 FROM jobs WHERE topic = 'enrich' AND dedup_key = %s", (key,)).fetchone()
                out["duplicates" if seen else "over_quota"] += 1
                continue
            if enqueue("enrich", [lead], tenant_id, [lead.get("dedup_key") or lead["lead_id"]]):
                out["queued"] += 1
                room -= 1
            else:
                out["duplicates"] += 1

        month_total = usage["month"] + out["queued"]
        if month_total >= tenant["monthly_lead_quota"] or out["over_quota"]:
            first_this_month = conn().execute(
                "UPDATE tenants SET quota_warned_month = date_trunc('month', now())::date "
                "WHERE id = %s AND quota_warned_month IS DISTINCT FROM date_trunc('month', now())::date "
                "RETURNING id",
                (tenant_id,),
            ).fetchone()
            out["warning"] = (
                f"tenant {tenant_id}: {month_total} leads this month on a plan of "
                f"{tenant['monthly_lead_quota']} (hard cap {month_cap}); {out['over_quota']} deferred"
            )
            if first_this_month or out["over_quota"]:
                print(f"QUOTA WARNING {out['warning']}")
    return out


def claim(topic: str, limit: int = 1) -> list[dict]:
    """
    A job whose lease expired after its last attempt (the worker died mid-job: OOM, hang)
    is parked as dead here instead of being retried forever, each retry re-paying Gemini.
    """
    conn().execute(
        "UPDATE jobs SET status = 'dead', last_error = coalesce(last_error, 'worker died on the last attempt') "
        "WHERE topic = %s AND status = 'pending' AND attempts >= %s AND available_at <= now()",
        (topic, MAX_ATTEMPTS),
    )
    return _claim(topic, limit)


def _claim(topic: str, limit: int) -> list[dict]:
    """
    Lease up to `limit` jobs. The lease is a timestamp, not a lock held open, so a slow
    Gemini call never keeps a transaction idle, and a crashed worker's jobs come back on
    their own once VISIBILITY_TIMEOUT passes.
    """
    return conn().execute(
        """
        UPDATE jobs
        SET attempts = attempts + 1,
            available_at = now() + make_interval(secs => %s)
        WHERE id IN (
            SELECT id FROM jobs
            WHERE topic = %s AND status = 'pending' AND available_at <= now() AND attempts < %s
            ORDER BY id
            FOR UPDATE SKIP LOCKED
            LIMIT %s
        )
        RETURNING id, tenant_id, payload, attempts
        """,
        (VISIBILITY_TIMEOUT, topic, MAX_ATTEMPTS, limit),
    ).fetchall()


# Personal data a finished job no longer needs. Done rows are kept for the quota count, so
# they must not keep the contact's e-mail or name (LGPD data minimisation).
PII_KEYS = ["contact_email", "contact_name"]
DONE_RETENTION_DAYS = 40  # the quotas look back at most one calendar month


def ack(job_ids: list[int]) -> None:
    conn().execute(
        "UPDATE jobs SET status = 'done', payload = payload - %s::text[] WHERE id = ANY(%s)",
        (PII_KEYS, job_ids),
    )


def purge_old_jobs() -> int:
    """Delete old finished jobs; old dead ones keep their dedup key but lose the contact's PII."""
    conn().execute(
        "UPDATE jobs SET payload = payload - %s::text[] WHERE status = 'dead' "
        "AND created_at < now() - make_interval(days => %s)",
        (PII_KEYS, DONE_RETENTION_DAYS),
    )
    return conn().execute(
        "DELETE FROM jobs WHERE status = 'done' AND created_at < now() - make_interval(days => %s)",
        (DONE_RETENTION_DAYS,),
    ).rowcount


def fail(job: dict, error: str) -> None:
    """Back off and retry, or park the job as dead once it has used up its attempts."""
    dead = job["attempts"] >= MAX_ATTEMPTS
    conn().execute(
        """
        UPDATE jobs
        SET status = %s,
            last_error = %s,
            available_at = now() + make_interval(secs => %s)
        WHERE id = %s
        """,
        ("dead" if dead else "pending", error[:2000], 30 * 2 ** job["attempts"], job["id"]),
    )


# ── Leads ─────────────────────────────────────────────────────────────────────

LEAD_COLUMNS = [
    "lead_id", "tenant_id", "company_name", "sector", "company_size", "contact_email",
    "email_domain", "source", "hubspot_contact_id", "owner_id", "received_at", "score", "tier",
    "summary", "rag_similarity", "rag_context_snippet", "cnpj", "cnpj_fonte", "cnpj_prova",
    "cnpj_evidencias", "empresa", "fatores", "llm_used", "processed_at", "status",
]
JSON_COLUMNS = {"empresa", "fatores", "cnpj_evidencias"}


def upsert_lead(lead: dict[str, Any]) -> None:
    """
    Overwrites on conflict: a redelivered HubSpot lead (deterministic `hs-<hub>-<id>` key)
    replaces itself instead of duplicating.
    """
    cols = [c for c in LEAD_COLUMNS if c in lead]
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != "lead_id")
    # Writes nothing if the tenant uninstalled while this lead was being scored, so a job
    # in flight can't resurrect data that uninstall_tenant just deleted.
    conn().execute(
        f"INSERT INTO leads ({', '.join(cols)}) SELECT {', '.join(['%s'] * len(cols))} "
        f"WHERE EXISTS (SELECT 1 FROM tenants WHERE id = %s AND status = 'active') "
        f"ON CONFLICT (lead_id) DO UPDATE SET {updates}",
        [Jsonb(lead[c]) if c in JSON_COLUMNS and lead[c] is not None else lead[c] for c in cols]
        + [lead.get("tenant_id", 1)],
    )


# ── Tenants ───────────────────────────────────────────────────────────────────

def get_tenant(tenant_id: int) -> dict | None:
    return conn().execute("SELECT * FROM tenants WHERE id = %s", (tenant_id,)).fetchone()


def tenant_by_hub(hub_id: int | str) -> dict | None:
    return conn().execute("SELECT * FROM tenants WHERE hub_id = %s", (int(hub_id),)).fetchone()


def active_hubspot_tenants() -> list[dict]:
    return conn().execute(
        "SELECT * FROM tenants WHERE status = 'active' AND hub_id IS NOT NULL "
        "AND refresh_token_enc IS NOT NULL ORDER BY id"
    ).fetchall()


def install_tenant(hub_id: int, name: str, access: str, refresh: str, expires_in: int,
                   icp: dict, icp_docs: list[dict]) -> dict:
    """Create or reactivate the tenant for a portal and store its tokens encrypted."""
    with conn().transaction():
        tenant = conn().execute(
            """
            INSERT INTO tenants (hub_id, name, access_token_enc, refresh_token_enc, token_expires_at, icp)
            VALUES (%s, %s, %s, %s, now() + make_interval(secs => %s), %s)
            ON CONFLICT (hub_id) DO UPDATE SET
                access_token_enc = EXCLUDED.access_token_enc,
                refresh_token_enc = EXCLUDED.refresh_token_enc,
                token_expires_at = EXCLUDED.token_expires_at,
                status = 'active', uninstalled_at = NULL, installed_at = now(),
                icp = CASE WHEN tenants.icp = '{}'::jsonb THEN EXCLUDED.icp ELSE tenants.icp END
            RETURNING *
            """,
            (hub_id, name, encrypt(access), encrypt(refresh), max(0, expires_in - 60), Jsonb(icp)),
        ).fetchone()
        if not conn().execute("SELECT 1 FROM profiles WHERE tenant_id = %s LIMIT 1", (tenant["id"],)).fetchone():
            seed_icp_docs(tenant["id"], icp_docs)
    return tenant


def seed_icp_docs(tenant_id: int, docs: list[dict]) -> None:
    for doc in docs:
        conn().execute(
            "INSERT INTO profiles (id, tenant_id, text, category) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (id) DO UPDATE SET text = EXCLUDED.text, category = EXCLUDED.category",
            (f"t{tenant_id}-{doc['id']}", tenant_id, doc["texto"], doc["categoria"]),
        )


def icp_docs(tenant_id: int) -> list[dict]:
    return conn().execute(
        "SELECT id, text AS texto, category AS categoria FROM profiles WHERE tenant_id = %s ORDER BY id",
        (tenant_id,),
    ).fetchall()


def save_tokens(tenant_id: int, access: str, refresh: str, expires_in: int) -> None:
    conn().execute(
        "UPDATE tenants SET access_token_enc = %s, refresh_token_enc = %s, "
        "token_expires_at = now() + make_interval(secs => %s) WHERE id = %s AND status = 'active'",
        (encrypt(access), encrypt(refresh), max(0, expires_in - 60), tenant_id),
    )


def uninstall_tenant(tenant_id: int) -> dict:
    """
    Delete everything held for a portal: leads, pending jobs, ICP documents and tokens.
    Finished and dead jobs stay with an empty payload, and LLM usage stays: neither holds
    personal data, and keeping them means an uninstall/reinstall cycle can't reset the
    quotas, the dedup keys or the LLM budget. A tombstone row (hub_id, status) remains.
    The public-company cache is not tenant data and stays.
    """
    with conn().transaction():
        counts = {
            table: conn().execute(f"DELETE FROM {table} WHERE tenant_id = %s", (tenant_id,)).rowcount
            for table in ("leads", "profiles")
        }
        counts["jobs"] = conn().execute(
            "DELETE FROM jobs WHERE tenant_id = %s AND status = 'pending'", (tenant_id,)).rowcount
        conn().execute("UPDATE jobs SET payload = '{}'::jsonb WHERE tenant_id = %s", (tenant_id,))
        conn().execute(
            "UPDATE tenants SET status = 'uninstalled', uninstalled_at = now(), access_token_enc = NULL, "
            "refresh_token_enc = NULL, token_expires_at = NULL, icp = '{}'::jsonb, name = 'removido' "
            "WHERE id = %s",
            (tenant_id,),
        )
    return counts


# ── Webhooks journal position ─────────────────────────────────────────────────

def journal_offset() -> str | None:
    row = conn().execute("SELECT last_offset FROM journal_state WHERE id = 1").fetchone()
    return row["last_offset"] if row else None


def save_journal_offset(offset: str) -> None:
    conn().execute(
        "INSERT INTO journal_state (id, last_offset) VALUES (1, %s) "
        "ON CONFLICT (id) DO UPDATE SET last_offset = EXCLUDED.last_offset, updated_at = now()",
        (offset,),
    )


# ── Cache (public company data only) ──────────────────────────────────────────

class DbCache:
    def get(self, ns: str, key: str, ttl_days: int = 30):
        row = conn().execute(
            "SELECT value FROM cache WHERE ns = %s AND key = %s "
            "AND fetched_at > now() - make_interval(days => %s)",
            (ns, key, ttl_days),
        ).fetchone()
        return row["value"] if row else None

    def set(self, ns: str, key: str, value) -> None:
        conn().execute(
            "INSERT INTO cache (ns, key, value) VALUES (%s, %s, %s) "
            "ON CONFLICT (ns, key) DO UPDATE SET value = EXCLUDED.value, fetched_at = now()",
            (ns, key, Jsonb(json.loads(json.dumps(value)))),
        )


# ── LLM cost accounting ───────────────────────────────────────────────────────

class DbBudget:
    """Daily LLM spend, per tenant and for the whole install."""

    def __init__(self, tenant: dict):
        self.tenant_id = tenant["id"]
        self.limit = float(tenant["daily_llm_budget_usd"])

    def allows(self) -> bool:
        row = conn().execute(
            """
            SELECT coalesce(sum(cost_usd) FILTER (WHERE tenant_id = %s), 0) AS mine,
                   coalesce(sum(cost_usd), 0) AS everyone
            FROM llm_usage WHERE day = current_date
            """,
            (self.tenant_id,),
        ).fetchone()
        return float(row["mine"]) < self.limit and float(row["everyone"]) < GLOBAL_LLM_BUDGET_USD

    def record(self, input_tokens: int, output_tokens: int, cost: float) -> None:
        conn().execute(
            """
            INSERT INTO llm_usage (tenant_id, day, calls, input_tokens, output_tokens, cost_usd)
            VALUES (%s, current_date, 1, %s, %s, %s)
            ON CONFLICT (tenant_id, day) DO UPDATE SET
                calls = llm_usage.calls + 1,
                input_tokens = llm_usage.input_tokens + EXCLUDED.input_tokens,
                output_tokens = llm_usage.output_tokens + EXCLUDED.output_tokens,
                cost_usd = llm_usage.cost_usd + EXCLUDED.cost_usd
            """,
            (self.tenant_id, input_tokens, output_tokens, cost),
        )
