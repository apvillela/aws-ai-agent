"""
Postgres access shared by the API and the worker: connections, the job queue and leads.

The queue is a plain table claimed with FOR UPDATE SKIP LOCKED, so any number of workers
can pull from it without ever handing the same job to two of them.
"""

import os
from typing import Any

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://sentinel:sentinel@localhost:5432/sentinel")
MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "3"))
VISIBILITY_TIMEOUT = int(os.environ.get("VISIBILITY_TIMEOUT", "300"))  # seconds

_conn: psycopg.Connection | None = None


def conn() -> psycopg.Connection:
    """One autocommit connection per process, reopened if the server dropped it."""
    global _conn
    if _conn is None or _conn.closed:
        _conn = psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row)
        register_vector(_conn)
    return _conn


# ── Queue ─────────────────────────────────────────────────────────────────────

def enqueue(topic: str, payloads: list[dict]) -> int:
    if not payloads:
        return 0
    with conn().cursor() as cur:
        cur.executemany(
            "INSERT INTO jobs (topic, payload) VALUES (%s, %s)",
            [(topic, Jsonb(p)) for p in payloads],
        )
    return len(payloads)


def claim(topic: str, limit: int = 1) -> list[dict]:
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
            WHERE topic = %s AND status = 'pending' AND available_at <= now()
            ORDER BY id
            FOR UPDATE SKIP LOCKED
            LIMIT %s
        )
        RETURNING id, payload, attempts
        """,
        (VISIBILITY_TIMEOUT, topic, limit),
    ).fetchall()


def ack(job_ids: list[int]) -> None:
    conn().execute("UPDATE jobs SET status = 'done' WHERE id = ANY(%s)", (job_ids,))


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


def enqueued_today(topic: str) -> int:
    return conn().execute(
        "SELECT count(*) AS n FROM jobs WHERE topic = %s AND created_at > now() - interval '1 day'",
        (topic,),
    ).fetchone()["n"]


# ── Leads ─────────────────────────────────────────────────────────────────────

LEAD_COLUMNS = [
    "lead_id", "company_name", "sector", "company_size", "budget_signal", "contact_email",
    "source", "hubspot_contact_id", "received_at", "score", "tier", "summary",
    "rag_similarity", "rag_context_snippet", "processed_at", "status",
]


def upsert_lead(lead: dict[str, Any]) -> None:
    """
    Overwrites on conflict, like DynamoDB put_item: a redelivered HubSpot lead
    (deterministic `hs-<id>` key) replaces itself instead of duplicating.
    """
    cols = [c for c in LEAD_COLUMNS if c in lead]
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != "lead_id")
    conn().execute(
        f"INSERT INTO leads ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
        f"ON CONFLICT (lead_id) DO UPDATE SET {updates}",
        [lead[c] for c in cols],
    )

