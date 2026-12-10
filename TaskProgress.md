# Projeto Sentinel — Task Progress

Tracks implementation progress across all steps defined in the PRD.
Mark items `[x]` as each feature/step is completed.

---

## Step 1 — AWS Base Infrastructure ✅

- [x] AWS CLI 2.33.30 installed at `/usr/local/bin/aws`
- [x] SAM CLI 1.154.0 installed via pip (pyenv 3.12.7)
- [x] Python 3.11.9 installed via pyenv, symlinked to `/usr/local/bin/python3.11`
- [x] esbuild added to `src/ingest/package.json` devDependencies
- [x] `src/ai/requirements.txt` — dependency conflict fixed
- [x] `src/ai/agent.py` — updated to new `google.genai` SDK
- [x] SSM parameters created in AWS us-east-1:
  - `/sentinel/pinecone_api_key` — SecureString ✅
  - `/sentinel/gemini_api_key` — SecureString ✅
  - `/sentinel/gcp_project_id` — String — `sentinel-pipeline-152541` ✅
  - `/sentinel/gcp_service_account_key` — SecureString — GCP JSON key ✅
- [x] `sam build && sam deploy` — **Deployed successfully**

**API Endpoint:** `https://wxw46s0pi2.execute-api.us-east-1.amazonaws.com/prod`

**Acceptance verified:**
- `POST /leads` returns 200 + lead_id ✅
- Invalid payload returns 400 ✅
- SQS message visible and consumed ✅

---

## Step 2 — Pinecone Index Setup ✅

- [x] Pinecone index `sentinel-profiles` — 1024 dimensions, cosine metric ✅
- [x] 18 profile documents seeded (5 positive, 5 sector, 4 red-flag, 4 nuanced)
- [x] `scripts/seed_pinecone.py` — updated to `google.genai` SDK + `gemini-embedding-001` (dim=1024)
- [x] `scripts/test_rag.py` — all 4 RAG tests PASSED

**Embedding model:** `gemini-embedding-001` with `output_dimensionality=1024`

**RAG test results:**
- VIP fintech lead → similarity 0.7478 ✅ (≥0.70)
- HOT healthtech lead → similarity 0.7875 ✅ (≥0.65)
- COLD red-flag lead → similarity 0.7264 ✅ (≥0.50, red_flag category)
- Mid-tier retailtech → similarity 0.7823 ✅ (≥0.65)

---

## Step 3 — AI Agent (local development) ✅

- [x] `src/ai/agent.py` — LangChain ReAct agent, `gemini-2.5-flash` chat model
- [x] `rag_tool` — uses `gemini-embedding-001` with 1024-dim output
- [x] `calculator_tool` — deterministic scoring with red_flag category penalty
  - If `top_category == "red_flag"`: `sector_score = 0` (prevents false high scores)
- [x] `scripts/test_agent.py` — all 3 tests PASSED

**Agent test results:**
- VIP (FinCore, fintech, 200 employees, high budget): score 84.7 ✅ (≥75)
- HOT (MedFlow, healthtech, 60 employees, medium budget): score 65.3 ✅ (50–74)
- COLD (Sunrise General Shop, unknown, 5 employees, unknown budget): score 28.2 ✅ (≤40)

---

## Step 4 — AI Lambda + SQS Integration ✅

- [x] `src/ai/lambda_handler.py` — Lambda wrapper (SQS → agent → DynamoDB)
- [x] SAM deployed — AI Lambda active with SQS trigger

**Acceptance verified:**
- Posted lead → DynamoDB record with `status: "enriched"` within 90s ✅
- `tier: "VIP"`, `score: "84.1"`, non-null `summary`, `rag_similarity` ✅

---

## Step 5 — GCP Data Pipeline ✅

- [x] GCP project: `sentinel-pipeline-152541` ✅
- [x] BigQuery API enabled ✅
- [x] BigQuery dataset `sentinel`, table `leads` created with correct schema ✅
- [x] GCP service account `sentinel-bq-writer` with BigQuery Data Editor + Job User roles ✅
- [x] GCP service account JSON key → AWS SSM `/sentinel/gcp_service_account_key` ✅
- [x] `src/pipeline/stream_handler.py` — fixed: uses `load_table_from_json` (batch load, free tier compatible) instead of streaming inserts ✅
- [x] SAM deployed with real GCP project ID ✅

**BigQuery table contents (9 rows):**
```
CloudHR          | hrtech     | 85.9 | VIP
LegalAI Corp     | legaltech  | 65.0 | HOT
Mom Shop         | unknown    | 28.2 | COLD
MedTech Pro      | healthtech | 70.0 | HOT
FinBank AI       | fintech    | 79.7 | VIP
Corner Bakery    | unknown    | 45.1 | COLD
DataCore Systems | saas       | 77.7 | VIP
HealthStream AI  | healthtech | 77.9 | VIP
TechVentures     | fintech    | 84.1 | VIP
```

**Acceptance:** DynamoDB insert → BigQuery row within 120s ✅

---

## Step 6 — Looker Studio Dashboard ⏳ (manual)

**Data is ready in BigQuery.** Connect Looker Studio manually:

1. Go to https://lookerstudio.google.com
2. Sign in with `alexokivillela@gmail.com`
3. Click **Create → Report**
4. **Add data → BigQuery → My Projects → sentinel-pipeline-152541 → sentinel → leads**
5. Click "Add to report"

Create 3 charts:

**Chart 1 — Pie chart (lead distribution by tier)**
- Insert → Pie chart
- Dimension: `tier`
- Metric: `Record Count`

**Chart 2 — Bar chart (average score by sector)**
- Insert → Bar chart
- Dimension: `sector`
- Metric: `AVG(score)`

**Chart 3 — Line chart (lead volume over time)**
- Insert → Time series chart
- Dimension: `processed_at` (set granularity to "Day")
- Metric: `Record Count`

**Acceptance:** All 3 charts render with real data.

---

## Testing Checklist (Final)

- [x] `POST /leads` returns 200 and a `lead_id`
- [x] Invalid payload returns 400 with error message
- [x] SQS message appears within 5s of posting a lead
- [x] DynamoDB record appears within 60s with `status: "enriched"`
- [x] DynamoDB record contains non-null `score`, `tier`, `summary`
- [x] RAG results are semantically relevant (not random)
- [x] VIP lead (fintech, 200 employees, high budget) scores ≥ 75
- [x] COLD lead (unknown sector, 5 employees, unknown budget) scores ≤ 40
- [x] BigQuery row appears within 120s of DynamoDB write
- [ ] Looker Studio charts render with real data (manual step)
- [x] Agent trace shows both tools called in correct order

---

## Step 7 — CI/CD (GitHub Actions) ⏳

- [x] `.github/workflows/deploy.yml` — push to `main` → `sam build` → `sam validate` → `sam deploy`
- [x] OIDC auth (no long-lived AWS keys) — role `sentinel-github-actions-deploy`, scoped to Sentinel resources only
- [x] `infra/github-oidc/setup.sh` — one-time IAM provider/role bootstrap script
- [x] esbuild installed globally in CI (SAM's esbuild builder needs it on PATH)
- [ ] Pipeline passing end-to-end (in progress — validating current run)
- [x] Upgrade Lambda runtime `nodejs20.x` → `nodejs22.x`
- [x] Re-enable template linting — as a standalone `cfn-lint>=1.55` step, not `sam validate --lint`.
      The cfn-lint bundled with the SAM CLI carried stale runtime lifecycle data claiming python3.11
      expired 2026-08-31; AWS has since moved that to 2027-06-30, so no Python bump was needed.
- [ ] Add `GEMINI_API_KEY` as a GitHub repo secret to enable the optional `workflow_dispatch` integration test run

---

## Step 8 — Pinecone → Amazon S3 Vectors ✅

Closes the "vector store lives outside IaC" gap: a `sam deploy` now provisions the whole data plane.

- [x] `AWS::S3Vectors::VectorBucket` + `AWS::S3Vectors::Index` in `template.yaml` (1024 dims, cosine)
- [x] `rag_tool` queries via boto3 `s3vectors`; Pinecone SDK and its API key removed entirely
- [x] `_to_similarity()` converts cosine **distance → similarity** (S3 Vectors returns distance,
      Pinecone returned similarity — skipping it inverts every score silently)
- [x] `scripts/seed_pinecone.py` → `scripts/seed_vectors.py`
- [x] `scripts/test_rag.py` pins the pre-migration Pinecone baselines as regression assertions
- [x] Verified: 4/4 RAG tests, identical top matches, max drift **0.0012** vs baseline
- [x] Verified: 3/3 agent tests; deployed Lambda scores VIP 78.1 using its scoped IAM policy

## Step 9 — Keyless GCP auth (Workload Identity Federation) ✅

- [x] `infra/gcp-wif/setup.sh` — pool, AWS provider, SA binding, cred-config generation
- [x] Attribute condition pins the exact assumed-role ARN (not `aws_account`, which would let any
      Lambda in the account impersonate the service account)
- [x] `StreamProcessorRole` declared with an explicit `RoleName` so that ARN is stable
      → required `CAPABILITY_NAMED_IAM` in `samconfig.toml`
- [x] The 3 SAM policy templates rewritten as inline policies (SAM ignores `Policies` when `Role` is set)
- [x] `stream_handler.py` uses `google.auth.load_credentials_from_file`; SSM lookup deleted
- [x] Enabled `iamcredentials.googleapis.com` + `sts.googleapis.com` (the token exchange succeeded and
      only impersonation failed, which reads as a permissions error rather than a disabled API)
- [x] **Static key destroyed**: SSM parameter deleted, GCP user-managed key revoked, local
      `sentinel-bq-key.json` removed
- [x] Verified: role has zero SSM permissions and still writes to BigQuery

### Fixed along the way
- [x] BigQuery table `sentinel.leads` had never been created — every stream write was failing with
      "No schema specified on job or table". `setup-gcp-infrastructure.sh` had only run partway.

## Step 10 — HubSpot CRM integration ⏳

Free tier shapes the design: 1 000 contacts, **10 custom properties**, 100 req/10s.
Webhooks get a 5 s timeout, batch up to 100 events, and retry for 24 h.

- [x] `src/hubspot/hubspot_client.py` — one contact→lead mapping shared by all three Lambdas, so a
      lead scores identically whichever path ingested it
- [x] `sentinel-hubspot-webhook` — HMAC-SHA256 v3 validation, 5-min replay window, constant-time
      compare, one `batch/read` for up to 100 contacts, then SQS
- [x] `sentinel-hubspot-poll` — `ScheduleV2` every 15 min, filters `sentinel_score NOT_HAS_PROPERTY`
- [x] `sentinel-crm-sync` — 2nd DynamoDB Stream consumer → `batch/update`
- [x] Idempotency without a GSI: `lead_id = hs-<contactId>`, so redelivery overwrites
- [x] `scripts/setup_hubspot_properties.py` — 4 of the 10 custom property slots
- [x] Poller ships **DISABLED** (`HubSpotPollState`) so a deploy never starts burning API quota
- [x] Verified: forged/absent signature → clean 401; correctly computed HMAC → accepted
      (failed only at the placeholder token, proving the signature path)

### Remaining — needs a HubSpot account, cannot be automated
- [ ] Create the private app; scopes `crm.objects.contacts.read` + `.write`
- [ ] `aws ssm put-parameter --name /sentinel/hubspot_access_token --value <token> --type SecureString --overwrite`
- [ ] `aws ssm put-parameter --name /sentinel/hubspot_client_secret --value <secret> --type SecureString --overwrite`
      (currently holds a random placeholder, so the webhook fails closed)
- [ ] `python scripts/setup_hubspot_properties.py`
- [ ] Point the private app's webhook at `POST /prod/hubspot/webhook`, subscribing to
      **`contact.creation` only** — see the feedback-loop trap in `CLAUDE.md`
- [ ] `sam deploy --parameter-overrides HubSpotPollState=ENABLED`

### Known, deliberate
- `sentinel-ingest` is disabled (reserved concurrency = 0) to keep the public demo from costing
  anything. The account-wide Lambda concurrency limit is 10.
- BigQuery uses `WRITE_APPEND`, so re-scoring a lead appends a second row rather than replacing it.

---

## Step 11: Cloud-free branch (`postgres`) ✅

AWS removed entirely; same event-driven pipeline on Postgres + pgvector + Docker Compose.

- [x] `app/schema.sql`: `profiles` (pgvector HNSW), `leads`, `jobs` queue, `pg_notify` trigger, outbox trigger, `lead_analytics` view
- [x] `app/db.py`: SKIP LOCKED claim with lease-based visibility timeout, backoff, `dead` = DLQ
- [x] `app/api.py`: FastAPI port of the TS ingest (validation, API key, daily quota) + HubSpot webhook (HMAC v3)
- [x] `app/worker.py`: enrich + crm_sync + poller (advisory-lock singleton), LISTEN loop
- [x] `agent.py` rag_tool → pgvector; `hubspot.py` SSM → env vars, SQS → `jobs`
- [x] Scripts ported; CI = compose smoke test (+ Gemini suite on dispatch)
- [x] Removed: SAM template, Lambdas, TS ingest, WIF/OIDC infra, BigQuery pipeline

### Verified locally
- [x] `test_rag.py` passes against the Pinecone baselines (max drift 0.0008)
- [x] `POST /leads`: 403 without key, 400 on invalid payload, 202 → worker → `leads` row (FinCore VIP 84.4)
- [x] Quota: 3rd lead with `DAILY_LEAD_QUOTA=3` → 429
- [x] Outbox: HubSpot-sourced lead enqueues `crm_sync`; manual leads don't
- [x] Retry + DLQ: crm_sync without token → backoff → `dead` after 3 attempts
- [x] Webhook: valid HMAC → reaches contact resolution; wrong secret → 401

### Not done
- [ ] Real HubSpot round-trip (needs an account, same as Step 10)
- [ ] Deploy target (VPS/Pulumi); runs locally only
