# Sentinel: AI Lead Enrichment Pipeline

Event-driven pipeline that scores and classifies sales leads using a LangChain ReAct agent with RAG
(Retrieval-Augmented Generation), wired straight into HubSpot.

> **Branch `postgres`: no cloud.** The whole pipeline runs on Postgres + pgvector with Docker Compose.
> The AWS serverless version (SAM, Lambda, SQS, DynamoDB, S3 Vectors) lives on `main`.

```
HubSpot (free CRM)
 ├─ webhook contact.creation ─► api (HMAC v3) ─────┐
 └─ worker poller (reconciliation) ────────────────┤
                                                   ├─► jobs queue (Postgres)
POST /leads (API key) ─► api ──────────────────────┘        │  LISTEN/NOTIFY
                                                            ▼
                       worker (Python/LangChain ReAct)
                        ├─ RAG via pgvector + Gemini embeddings
                        ├─ Deterministic scoring
                        └─► leads ─┬─ outbox trigger ─► crm_sync job ─► HubSpot contact properties
                                   └─ lead_analytics view ─► Looker Studio / Metabase
```

## Stack

| Layer | Tech |
|---|---|
| API | Python 3.12, FastAPI |
| AI Agent | Python 3.12, LangChain ReAct |
| LLM | Gemini 2.5 Flash |
| Embeddings | `gemini-embedding-001` (1024 dims) |
| Vector DB | pgvector (HNSW, cosine) |
| Queue + DLQ | Postgres (`FOR UPDATE SKIP LOCKED`, `LISTEN/NOTIFY`) |
| Storage | Postgres |
| CRM | HubSpot (free tier) |
| Analytics | Postgres view + any BI tool with a Postgres connector |
| Runtime | Docker Compose |
| CI | GitHub Actions |

## How it works

1. **Ingest:** a lead arrives from one of three paths: a HubSpot webhook, the scheduled HubSpot
   reconciliation, or a direct `POST /leads`. All three insert into the same `jobs` queue, and both CRM
   paths share one mapping function so a lead scores identically regardless of how it got in.
2. **Wake-up:** inserting a job fires `pg_notify`; idle workers are blocked on `LISTEN` and pick it up
   at once. Workers claim with `FOR UPDATE SKIP LOCKED`, so you can scale them horizontally without
   double-processing.
3. **AI Enrichment:** the worker runs a LangChain ReAct agent that:
   - uses `rag_tool` to search pgvector for semantically similar ideal customer profiles
   - uses `calculator_tool` to compute a deterministic score (0–100) and tier (VIP/HOT/COLD)
   - the LLM never invents the score; if its final answer disagrees with the calculator, the
     calculator wins
   - red-flag profiles are penalised: sector score drops to 0
4. **Storage + outbox:** the result is upserted into `leads`. A trigger enqueues the HubSpot
   write-back **in the same transaction**, so a scored lead can never exist without its sync job.
5. **Failure handling:** a claimed job is leased, not locked. A crashed worker's job reappears after
   the visibility timeout; failures retry with exponential backoff and park as `dead` (the DLQ) after
   3 attempts.

## Scoring breakdown

| Component | Points | Source |
|---|---|---|
| RAG similarity | 0–40 | cosine similarity × 40 |
| Company size | 0–20 | employees / 10, capped at 200 |
| Sector match | 0–25 | similarity × 25 (0 if red_flag) |
| Budget signal | 0–15 | high=15, medium=10, low=5, unknown=0 |

**Tiers:** VIP ≥ 75 | HOT 50–74 | COLD < 50

## Quick start

Prerequisites: Docker with Compose, and a Google AI Studio API key (Gemini).

```bash
git clone https://github.com/apvillela/aws-ai-agent.git && cd aws-ai-agent
git checkout postgres
cp .env.example .env        # fill in GEMINI_API_KEY and API_KEY

docker compose up -d --build
docker compose run --rm worker python scripts/seed_vectors.py   # 18 profiles into pgvector
docker compose run --rm worker python scripts/test_rag.py       # regression baselines

curl -X POST localhost:8000/leads \
  -H "Content-Type: application/json" -H "x-api-key: $API_KEY" \
  -d '{"company_name":"FinCore","sector":"fintech","company_size":200,"budget_signal":"high","contact_email":"cto@fincore.io"}'

docker compose logs -f worker
docker compose exec db psql -U sentinel -c "select company_name, score, tier from leads"
```

Ports 5432/8000 taken? `DB_PORT=55432 API_PORT=18000 docker compose up -d`.

### HubSpot (optional)

```bash
export HUBSPOT_ACCESS_TOKEN=pat-na1-...
python scripts/setup_hubspot_properties.py     # 4 of the free tier's 10 custom slots
```

Set `HUBSPOT_ACCESS_TOKEN`, `HUBSPOT_CLIENT_SECRET` and `HUBSPOT_POLL_ENABLED=true` in `.env`, run
`docker compose up -d`, then point the private app's webhook at `https://<your-host>/hubspot/webhook`.

> **Subscribe to `contact.creation` only.** The sync job writes `sentinel_*` back onto the contact;
> subscribing to `contact.propertyChange` would make that write re-trigger enrichment in a loop.

## Project structure

```
├── app/
│   ├── schema.sql      # tables, queue, outbox trigger, analytics view
│   ├── db.py           # connection + enqueue/claim/ack/fail
│   ├── api.py          # FastAPI: /leads, /hubspot/webhook, /health
│   ├── worker.py       # enrich, crm_sync, HubSpot poller
│   ├── agent.py        # ReAct agent (rag_tool + calculator_tool)
│   └── hubspot.py      # HubSpot auth, mapping, write-back
├── scripts/
│   ├── seed_vectors.py
│   ├── test_rag.py     # RAG suite with pinned baselines
│   ├── test_agent.py
│   └── setup_hubspot_properties.py
├── Dockerfile
└── docker-compose.yml
```

## License

MIT
