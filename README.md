# Sentinel: B2B lead scoring for HubSpot Starter, built for Brazil

A new contact lands in HubSpot. Sentinel finds the company's **CNPJ from the e-mail domain, with
proof**, reads the public Receita record (size, CNAE, status, age, capital, MEI), compares it with the
customer's ideal customer profile (RAG), and writes back a **score, a tier and the reason in
Portuguese**. When the lead is HOT it **creates a task in the owner's queue**. An AI agent orchestrates
the tools and explains the result; the number itself is always deterministic.

> **Branch `postgres`: no cloud.** Postgres + pgvector + Docker Compose. The AWS serverless version
> lives on `main`.

```
HubSpot portal (OAuth app, project format 2026.09)
 ├─ webhook contact.creation (one URL, all portals, HMAC v3) ─► api ─┐
 └─ worker poller per portal (missed / deferred contacts) ───────────┤
POST /leads (demo tenant, API key) ─► api ───────────────────────────┤ quota + dedup (per tenant)
                                                                     ▼
                                                     jobs (Postgres, SKIP LOCKED, LISTEN/NOTIFY)
worker: enrich ─► agent (Gemini, native tool calls, pinned model, cost cap)
                   ├─ identificar_empresa: registro.br RDAP · site footer/privacy page · Receita e-mail · form field
                   ├─ comparar_icp: RAG over the tenant's ICP (lexical, or pgvector with embeddings)
                   └─ calcular_score: rules on Receita data ─► score · tier · reason (pt-BR)
        ─► leads ─trigger─► crm_sync (sentinel_* properties) + hot_task (one task per contact)
```

## What was measured

| Check | Result | Reproduce |
|---|---|---|
| CNPJ found from the domain, sample 1: 100 real B2B domains (tech-heavy, tidy sites) | **66/100 written** (high confidence only), **66/66 right** on a hand check; independent check of 30: 30/30 | `python scripts/h1_cnpj.py data/h1/dominios.csv` · `--avaliar data/h1/conferencia.csv` |
| Same, sample 2: 100 lead-like e-mails of Brazilian SMBs (trade-fair catalogs; 13 at free providers, 10 fictitious personal) | **55/100 written** (55/77 with a company domain, 0/23 provider/personal), **55/55 right** (53/55 strict) | `python scripts/h1_cnpj.py data/h1/amostra2.csv --out data/h1/resultado2.csv` · `--avaliar data/h1/conferencia2.csv` |
| Demo for a video, no HubSpot account | `make demo`: fake HubSpot, 30 real leads of sample 2, report in `demo/relatorio.html` | `make demo` · `make demo-down` |
| Backtest CLI on a synthetic CSV (80 leads) | "17 dos 25 negócios ganhos seriam HOT" — demo data, proves the tool, not the model | `python scripts/backtest.py data/backtest/sintetico.csv --icp data/backtest/sintetico_icp.json --cache data/backtest/sintetico_cache.json --offline` |
| Full flow against a fake HubSpot (install → webhook → score → write-back → task → uninstall via journal or refresh) | 63 offline tests | `docker compose run --rm -v "$PWD:/srv" worker python -m pytest -q tests` |

## Score (0–100), deterministic

| Component | Points | From |
|---|---|---|
| ICP fit | 0–40 | main CNAE in the ICP (40), secondary (25), or RAG similarity to an ICP profile (≤30); red-flag match → 0 |
| Size | 0–20 | Receita porte weighted by the ICP (HubSpot `numemployees` range if no CNPJ) |
| Maturity | 0–15 | years since opening vs the ICP minimum |
| Capital | 0–15 | capital social vs the ICP minimum |
| Contact | 0–10 | corporate domain, proven company, lead is a partner (QSA, checked live, never stored) |

Gates force COLD: company not ATIVA (≤5), personal e-mail without CNPJ (≤15), MEI when the ICP
excludes it (≤25), excluded CNAE (≤25), region outside the ICP (≤35). Without a proven CNPJ the lead
can't reach HOT. Tiers: HOT ≥ 70 (per tenant), WARM ≥ 40, COLD below.

## Cost guards

Pinned model (`gemini-2.5-flash-lite`, mismatch logged) · ≤4 agent iterations · daily LLM budget per
tenant and global · circuit breaker after 402/429 · deterministic fallback with the same score ·
dedup per contact across every status (a dead job is never re-bought by the poller) · daily and
monthly lead quota (+20% tolerance, warned, never silent) on every ingest path · 30-day cache of
public company data.

## Quick start

```bash
cp .env.example .env          # GEMINI_API_KEY (optional: USE_LLM=false runs without it), API_KEY
docker compose up -d --build
curl -X POST localhost:8000/leads -H "x-api-key: $API_KEY" -H 'content-type: application/json' \
  -d '{"contact_email":"contato@totvs.com"}'
docker compose exec db psql -U sentinel -c "select email_domain, cnpj, cnpj_fonte, score, tier, summary from leads"
```

HubSpot app: `docs/hubspot-app.md` (runs end to end against `scripts/fake_hubspot.py` with
`docker-compose.fake.yml`, no account needed).

## Layout

```
app/        api.py · worker.py · agent.py · cnpj.py · scoring.py · hubspot.py · db.py · schema.sql
scripts/    h1_cnpj.py · backtest.py · fake_hubspot.py · test_agent.py · seed_vectors.py · test_rag.py
hubspot-app/  HubSpot project (app + webhooks config)
tests/      offline suite (fake HubSpot, cached CNPJ data, scripted Gemini)
data/       h1/ (domains, results, hand check) · backtest/ (synthetic demo)
docs/       hubspot-app.md · hubspot-plataforma-pesquisa.md · lancamento/ (drafts)
```

## License

MIT
