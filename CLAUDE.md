# Projeto Sentinel: Claude Reference

B2B lead scoring app for HubSpot Starter in Brazil, cloud-free branch line (`postgres` →
`foco-original/app-hubspot`). Finds the CNPJ from the e-mail domain with proof, scores on public
Receita data vs the tenant's ICP, writes score/tier/reason (pt-BR) back, creates a task for HOT
leads. `main` holds the old AWS serverless version; `PRD.md` describes that original design.
Roadmap and market research: `~/ALLPROJECTS/_analises/sentinel.md`.

## Stack

| Layer | Technology |
|---|---|
| API | Python 3.12, FastAPI (`/leads`, `/hubspot/install`, `/hubspot/oauth/callback`, `/hubspot/webhook`, `/hubspot/disconnect`, `/tenants/{hub}/usage`) |
| Worker | jobs `install`, `enrich`, `crm_sync`, `hot_task` + per-tenant HubSpot poller + uninstall journal reader (60 s) |
| Agent | google-genai native function calling, `gemini-2.5-flash-lite` pinned, ≤4 iterations |
| CNPJ | registro.br RDAP, site scrape, BrasilAPI → ReceitaWS, CNPJá open (e-mails) |
| RAG | lexical TF-IDF (default, offline) or pgvector (`RAG_BACKEND=pgvector`, needs embeddings) |
| Queue | Postgres `jobs`, `FOR UPDATE SKIP LOCKED` + `LISTEN/NOTIFY`, unique `(topic, dedup_key)` |
| Tenancy | `tenants` (hub_id, Fernet-encrypted tokens, ICP jsonb, quotas, LLM budget), `tenant_id` everywhere |
| HubSpot | OAuth app, project format `2026.09` (`hubspot-app/`), date-versioned REST `/2026-09/` |
| Runtime | Docker Compose (`db`, `api`, `worker`; `docker-compose.fake.yml` adds `fake-hubspot`) |

## Flow

```
webhook (portalId) / poller / POST /leads ─► db.enqueue_leads (dedup + daily/monthly quota) ─► jobs(enrich)
worker enrich ─► agent.enrich_lead
   identificar_empresa → cnpj.find → Receita record (no QSA stored)
   comparar_icp        → scoring.lexical_search | agent.pgvector_search
   calcular_score      → scoring.score (deterministic; LLM only writes the explanation)
 ─► upsert leads ─trigger─► jobs(crm_sync) [+ jobs(hot_task) if HOT, dedup per contact]
crm_sync ─► sentinel_score, _tier, _motivo, _cnpj, _cnpj_fonte, _scored_at
```

## Environment (`.env`, template `.env.example`)

| Var | Purpose |
|---|---|
| `GEMINI_API_KEY`, `GEMINI_CHAT_MODEL`, `USE_LLM`, `LLM_DAILY_BUDGET_USD` | agent; without key/credit the deterministic reason is used |
| `RAG_BACKEND` | `lexical` (default) or `pgvector` |
| `API_KEY` | `/leads`, `/hubspot/disconnect`, `/tenants/*`; empty = reject all |
| `HUBSPOT_CLIENT_ID` / `_SECRET` / `_REDIRECT_URI` | OAuth + webhook HMAC (secret) |
| `TOKEN_ENCRYPTION_KEY` | Fernet key for tokens at rest; missing = fail closed |
| `HUBSPOT_API_BASE`, `HUBSPOT_AUTHORIZE_URL` | point at the fake server in tests |
| `HUBSPOT_POLL_ENABLED` (default true) / `_MINUTES`, `WEBHOOK_URL` | poller (also scores quota-deferred leads), proxy URL for HMAC |
| `CNPJ_OFFLINE=1` | cache only, no network (tests, backtest `--offline`) |

## Common tasks

| Task | Command |
|---|---|
| Start | `docker compose up -d --build` |
| Offline tests | `docker compose run --rm -v "$PWD:/srv" worker python -m pytest -q tests` |
| Live agent check | `docker compose run --rm worker python scripts/test_agent.py [--llm]` |
| H1 (CNPJ on domains) | `python scripts/h1_cnpj.py data/h1/dominios.csv` ; `--avaliar data/h1/conferencia.csv` |
| Backtest | `python scripts/backtest.py leads.csv --icp icp.json [--offline] [--llm]` |
| Demo for the video | `make demo` (fake HubSpot, 30 real leads, `demo/relatorio.html`); `make demo-down` |
| Fake HubSpot stack | `docker compose -f docker-compose.yml -f docker-compose.fake.yml up -d` (see `docs/hubspot-app.md`) |
| Queue | `docker compose exec db psql -U sentinel -c "select topic,tenant_id,status,attempts,last_error from jobs"` |
| Retry dead | `update jobs set status='pending', attempts=0, available_at=now() where status='dead'` |
| Migrate existing volume | `docker compose exec -T db psql -U sentinel < app/schema.sql` (idempotent) |

## Traps: read before changing these

- **pgvector `<=>` is cosine _distance_.** `agent._to_similarity` converts; `scripts/test_rag.py` pins baselines.
- **CRM feedback loop.** Subscribe webhooks to `contact.creation` only; the poller filters `sentinel_score NOT_HAS_PROPERTY`.
- **Dedup is forever per (topic, key).** Enrich key = `tenant:contact`. A dead job is never re-enqueued by webhook or poller; retry by hand. Re-scoring a contact needs a new key or a manual reset.
- **Don't delete finished jobs.** Quotas count `jobs` rows (`enrich`, per tenant, day and month).
- **Quota lives only in `db.enqueue_leads`.** Every ingest path must call it (or `hubspot.publish`), never `db.enqueue("enrich", ...)` directly.
- **The LLM never produces the number.** Tools take no arguments; score/tier come from `scoring.score`; LLM text is prefixed with the real tier/score and suffixed with the deterministic proof.
- **LGPD.** QSA read live only for the partner check, never cached; Receita e-mails reduced to domains; contact name and full e-mail never sent to Gemini. Uninstall (`db.uninstall_tenant`) deletes leads, pending jobs, ICP docs and tokens; finished jobs keep an empty payload and `llm_usage` stays, so a reinstall can't reset quotas or budget.
- **CNPJ written only at `confianca == "alta"`.** Don't loosen rules by looking at `data/h1` results (it is the test set); use a fresh domain list.
- **Don't hold a transaction across Gemini or HTTP.** `claim()` leases by timestamp.
- **`schema.sql` runs only on an empty volume**; changes must be idempotent (`IF NOT EXISTS`).
- **Uninstall has three signals**: journal event (primary, `worker.read_lifecycle_journal`), `invalid_grant` on refresh, our disconnect. A journal event older than the tenant's `installed_at` is ignored (reinstall).
- **Webhook must never 502.** Bad signature → 401, resolution failure → explicit 500, quota → 200 with `over_quota` (poller retries later).
- **Containers write files as root** when the repo is mounted (`-v "$PWD:/srv"`); chown afterwards.
