# Projeto Sentinel — Claude Reference

Multi-cloud serverless lead enrichment pipeline. Portfolio piece, defensible in a technical interview.

## Stack

| Layer | Technology |
|---|---|
| Ingest Lambda | TypeScript (Node.js 22, esbuild) |
| AI Lambda | Python 3.11 (LangChain ReAct) |
| CRM Lambdas | Python 3.11 (HubSpot webhook / poll / sync) |
| Queue | AWS SQS |
| LLM | Gemini 2.5 Flash (`gemini-2.5-flash`) |
| Embeddings | `gemini-embedding-001` (1024 dims) |
| Vector DB | Amazon S3 Vectors — bucket/index `sentinel-profiles` |
| Storage | DynamoDB |
| Streaming | DynamoDB Streams → BigQuery |
| CRM | HubSpot (free tier) |
| Dashboard | Looker Studio |
| IaC | AWS SAM (`template.yaml`) |
| CI/CD | GitHub Actions + OIDC (no static AWS keys) |

## Architecture

```
HubSpot (private app)
 ├─ webhook contact.creation ─► POST /hubspot/webhook (auth = HMAC-SHA256 v3)
 │                                └─► sentinel-hubspot-webhook → SQS
 └─ EventBridge Scheduler (15 min, DISABLED by default)
                                  └─► sentinel-hubspot-poll → SQS

POST /leads (API key) ─► sentinel-ingest (TS) ─► SQS

SQS ─► sentinel-ai-enrichment (Python, LangChain ReAct)   [CRM-agnostic]
        ├─ rag_tool: S3 Vectors similarity search
        ├─ calculator_tool: deterministic scoring
        ├─ if top_category == "red_flag": sector_score = 0
        └─► DynamoDB

DynamoDB Streams (2 consumers)
 ├─► sentinel-stream-processor ─► BigQuery (keyless via WIF) ─► Looker Studio
 └─► sentinel-crm-sync ─────────► HubSpot contact sentinel_* properties
```

## No static credentials

- **AWS → GCP**: Workload Identity Federation. `src/pipeline/wif-credentials.json` holds only
  pool/provider/service-account references — no secret, so it is committed. The Lambda signs an
  `sts:GetCallerIdentity` request with its own execution role and Google trades it for a short-lived
  token. Bootstrap once: `./infra/gcp-wif/setup.sh`.
- **GitHub → AWS**: OIDC role `sentinel-github-actions-deploy`.
- The WIF attribute condition pins the exact assumed-role ARN, which is why
  `sentinel-stream-processor-role` is declared with an explicit `RoleName` (and why
  `samconfig.toml` needs `CAPABILITY_NAMED_IAM`).

## Environment Variables (SSM, us-east-1)

| Parameter | Type | Value |
|---|---|---|
| `/sentinel/gemini_api_key` | SecureString | Gemini key |
| `/sentinel/gcp_project_id` | String | `sentinel-pipeline-152541` |
| `/sentinel/hubspot_access_token` | SecureString | HubSpot private app token |
| `/sentinel/hubspot_client_secret` | SecureString | HubSpot client secret (webhook HMAC) |

Local overrides in `env.local.json`.

## Key Files

| File | Purpose |
|---|---|
| `src/ingest/handler.ts` | TypeScript Lambda — receives leads, queues enrichment |
| `src/ai/agent.py` | LangChain ReAct agent (rag_tool + calculator_tool) |
| `src/ai/lambda_handler.py` | SQS consumer → agent → DynamoDB |
| `src/pipeline/stream_handler.py` | DynamoDB Stream → BigQuery (keyless) |
| `src/hubspot/hubspot_client.py` | Shared: auth, contact→lead mapping, SQS, write-back |
| `src/hubspot/webhook_handler.py` | HMAC v3 validation → batch read → SQS |
| `src/hubspot/poll_handler.py` | Scheduled reconciliation of unscored contacts |
| `src/hubspot/sync_handler.py` | Stream consumer → HubSpot batch update |
| `template.yaml` | SAM template — all AWS resources |
| `infra/gcp-wif/setup.sh` | One-time WIF bootstrap |
| `scripts/seed_vectors.py` | Seeds 18 profile docs into S3 Vectors |
| `scripts/setup_hubspot_properties.py` | Creates the 4 `sentinel_*` custom properties |

## Common Tasks

| Task | Command |
|---|---|
| Build | `sam build` |
| Deploy | `sam deploy` |
| Lint template | `cfn-lint template.yaml` |
| Seed vectors | `python scripts/seed_vectors.py` |
| Test RAG | `python scripts/test_rag.py` |
| Test agent | `python scripts/test_agent.py` |
| Enable CRM poll | `sam deploy --parameter-overrides HubSpotPollState=ENABLED` |

## Scoring Logic (calculator_tool)
- RAG similarity ×40 | size ×20 (capped) | sector ×25 | budget ×15
- If `top_category == "red_flag"`: `sector_score = 0` (prevents false positives)
- VIP threshold: ≥75 | HOT: 50–74 | COLD: ≤40

## Traps — read before changing these

- **S3 Vectors returns cosine _distance_, not similarity.** `agent.py:_to_similarity` converts with
  `1 - distance`. Drop it and every lead ranks backwards while still producing well-formed floats;
  no type error, no exception. `scripts/test_rag.py` pins the pre-migration Pinecone baselines
  precisely to catch this.
- **CRM feedback loop.** `sentinel-crm-sync` writes `sentinel_*` onto the contact. Subscribing the
  webhook to `contact.propertyChange` would make that write re-trigger enrichment forever. Subscribe
  to **`contact.creation` only**. The poller is immune by construction — it filters on
  `sentinel_score NOT_HAS_PROPERTY`.
- **Setting `Role:` makes SAM ignore `Policies:`.** `StreamProcessorRole` carries hand-written
  equivalents of the policy templates the function used to get for free.
- **`Ref` on S3Vectors resources returns the ARN, not the name.** Use `VectorBucketArn`, and pass the
  literal name where the SDK wants a name.
- **cfn-lint bundled with the SAM CLI lags.** Its stale runtime lifecycle data reported python3.11 as
  expiring 2026-08-31; AWS has since moved that to 2027-06-30. CI runs standalone `cfn-lint>=1.55`.
- **Webhook must never 502.** HubSpot retries failures for 24h. Signature checking fails closed to
  401; contact-resolution failures return an explicit 500.

## Status

Vector store, keyless GCP auth and the HubSpot integration are deployed. Remaining manual steps are
in `TaskProgress.md` (Step 10) — they need a HubSpot account and cannot be automated.

**`sentinel-ingest` is intentionally disabled** (reserved concurrency = 0) so the public demo endpoint
costs nothing. Re-enable with `aws lambda delete-function-concurrency --function-name sentinel-ingest`.
The account-wide Lambda concurrency limit is 10.
