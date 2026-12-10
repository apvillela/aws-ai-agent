# Projeto Sentinel: Claude Reference

Event-driven lead enrichment pipeline, cloud-free branch (`postgres`). Portfolio piece, defensible in a
technical interview. `main` holds the AWS serverless version (SAM + Lambda + SQS + DynamoDB); this
branch runs the same pipeline on Postgres + pgvector with Docker Compose. `PRD.md` still describes
the AWS design.

## Stack

| Layer | Technology |
|---|---|
| API | Python 3.12, FastAPI (`POST /leads`, `POST /hubspot/webhook`) |
| Worker | Python 3.12, LangChain ReAct agent + CRM sync + HubSpot poller |
| Queue | Postgres table `jobs`, `FOR UPDATE SKIP LOCKED` + `LISTEN/NOTIFY` |
| Outbox | trigger `leads_crm_sync` (replaces DynamoDB Streams) |
| Vector DB | pgvector, table `profiles`, HNSW cosine |
| Storage | Postgres table `leads` |
| Analytics | view `lead_analytics` (replaces BigQuery) |
| LLM | Gemini 2.5 Flash (`gemini-2.5-flash`) |
| Embeddings | `gemini-embedding-001` (1024 dims) |
| CRM | HubSpot (free tier) |
| Runtime | Docker Compose (`db`, `api`, `worker`) |
| CI | GitHub Actions: smoke test on every push, Gemini tests on manual dispatch |

## Architecture

```
HubSpot (private app)
 ├─ webhook contact.creation ─► api POST /hubspot/webhook (auth = HMAC-SHA256 v3) ─┐
 └─ worker poller (15 min, HUBSPOT_POLL_ENABLED=false by default) ──────────────────┤
                                                                                    ├─► jobs(topic=enrich)
POST /leads (x-api-key, DAILY_LEAD_QUOTA) ─► api ───────────────────────────────────┘
                                                        │ pg_notify('jobs') wakes the worker
worker: claim enrich ─► agent.enrich_lead
         ├─ rag_tool: pgvector `embedding <=> q` over profiles
         ├─ calculator_tool: deterministic scoring
         └─► upsert leads ──trigger (same txn)──► jobs(topic=crm_sync)   [only if hubspot_contact_id]
worker: claim crm_sync (batch 10) ─► HubSpot contact sentinel_* properties
leads ─► view lead_analytics ─► Looker Studio / Metabase (native Postgres connector)
```

## Queue semantics (`app/db.py`)

| SQS concept | Here |
|---|---|
| visibility timeout | `claim()` pushes `available_at` forward `VISIBILITY_TIMEOUT` (300s); no open txn |
| delete on success | `ack()` sets `status='done'` (kept: the daily quota counts them) |
| retry + backoff | `fail()`: `available_at = now() + 30·2^attempts` |
| DLQ | `status='dead'` after `MAX_ATTEMPTS` (3) |

## Environment Variables (`.env`, template in `.env.example`)

| Var | Purpose |
|---|---|
| `GEMINI_API_KEY` | LLM + embeddings (worker, scripts) |
| `API_KEY` | `x-api-key` for `POST /leads`; empty = endpoint rejects everything |
| `DAILY_LEAD_QUOTA` | enrich jobs per 24h before `/leads` returns 429 (default 100) |
| `HUBSPOT_ACCESS_TOKEN` / `HUBSPOT_CLIENT_SECRET` | CRM read/write, webhook HMAC |
| `HUBSPOT_POLL_ENABLED` / `HUBSPOT_POLL_MINUTES` | scheduled reconciliation |
| `WEBHOOK_URL` | only if a proxy changes the URL HubSpot signed |
| `DATABASE_URL` | compose sets it for containers; `.env` value is for host scripts |
| `DB_PORT` / `API_PORT` | host ports (default 5432 / 8000) |

## Key Files

| File | Purpose |
|---|---|
| `app/schema.sql` | tables, queue, outbox trigger, analytics view (idempotent, runs on first `up`) |
| `app/db.py` | connection, `enqueue/claim/ack/fail`, `upsert_lead` |
| `app/api.py` | FastAPI: lead validation, quota, HubSpot webhook |
| `app/worker.py` | enrich, crm_sync, poller, LISTEN loop |
| `app/agent.py` | LangChain ReAct agent (rag_tool + calculator_tool) |
| `app/hubspot.py` | HubSpot auth, contact→lead mapping, write-back |
| `scripts/seed_vectors.py` | seeds 18 profile docs into `profiles` (upsert, re-runnable) |
| `scripts/test_rag.py` | RAG suite pinned to the Pinecone baselines |
| `scripts/setup_hubspot_properties.py` | creates the 4 `sentinel_*` custom properties |

## Common Tasks

| Task | Command |
|---|---|
| Start | `docker compose up -d --build` |
| Seed vectors | `docker compose run --rm worker python scripts/seed_vectors.py` |
| Test RAG | `docker compose run --rm worker python scripts/test_rag.py` |
| Test agent | `docker compose run --rm worker python scripts/test_agent.py` |
| Logs | `docker compose logs -f worker` |
| Inspect queue | `docker compose exec db psql -U sentinel -c "select topic,status,attempts,last_error from jobs"` |
| Retry dead jobs | `update jobs set status='pending', attempts=0, available_at=now() where status='dead'` |
| Scale workers | `docker compose up -d --scale worker=3` |
| Reset DB | `docker compose down -v` (schema.sql reruns on next `up`) |

## Scoring Logic (calculator_tool)
- RAG similarity ×40 | size ×20 (capped) | sector ×25 | budget ×15
- If `top_category == "red_flag"`: `sector_score = 0` (prevents false positives)
- VIP threshold: ≥75 | HOT: 50–74 | COLD: <50

## Traps: read before changing these

- **pgvector `<=>` returns cosine _distance_, not similarity.** `agent.py:_to_similarity` converts with
  `1 - distance`. Drop it and every lead ranks backwards while still producing well-formed floats.
  `scripts/test_rag.py` pins the Pinecone baselines to catch this (pgvector drift ≤ 0.0008).
- **CRM feedback loop.** crm_sync writes `sentinel_*` onto the contact. Subscribing the webhook to
  `contact.propertyChange` would re-trigger enrichment forever. Subscribe to **`contact.creation` only**.
  The poller is immune: it filters on `sentinel_score NOT_HAS_PROPERTY`.
- **Don't delete finished jobs.** `DAILY_LEAD_QUOTA` counts `jobs` rows from the last 24h; deleting on
  ack silently disables the quota.
- **Don't hold a transaction across Gemini.** `claim()` leases by timestamp and returns immediately;
  wrapping enrich in a txn would pin a connection idle-in-transaction for the whole agent run.
- **`schema.sql` runs only on an empty volume.** Changes to it need `psql -f app/schema.sql` (it is
  idempotent) or `docker compose down -v`.
- **Webhook must never 502.** HubSpot retries failures for 24h. Signature checking fails closed to
  401; contact-resolution failures return an explicit 500. Behind a proxy, set `WEBHOOK_URL` or the
  HMAC won't match (uvicorn runs with `--proxy-headers`, which covers scheme/host forwarding).
- **Poller runs on one worker only**, the one holding `pg_try_advisory_lock(hashtext('sentinel-hubspot-poll'))`.
