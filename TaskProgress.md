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

### Remaining — OBSOLETE (2026-12-10)
Legacy private apps can no longer be created (sunset Sep/Oct 2026). Replaced by the OAuth app in
project format, Step 12. The items below are kept only as history.
- [ ] ~~Create the private app; scopes `crm.objects.contacts.read` + `.write`~~
- [ ] (obsolete) `aws ssm put-parameter --name /sentinel/hubspot_access_token --value <token> --type SecureString --overwrite`
- [ ] (obsolete) `aws ssm put-parameter --name /sentinel/hubspot_client_secret --value <secret> --type SecureString --overwrite`
      (currently holds a random placeholder, so the webhook fails closed)
- [ ] (obsolete) `python scripts/setup_hubspot_properties.py`
- [ ] (obsolete) Point the private app's webhook at `POST /prod/hubspot/webhook`, subscribing to
      **`contact.creation` only** — see the feedback-loop trap in `CLAUDE.md`
- [ ] (obsolete) `sam deploy --parameter-overrides HubSpotPollState=ENABLED`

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
- [ ] Real HubSpot round-trip → moved to Step 12 (needs a developer account)
- [ ] Deploy target (VPS); runs locally only

---

## Step 12: Produto para HubSpot Starter no Brasil (branch `foco-original/app-hubspot`) ✅ (sem conta HubSpot)

Roteiro: `~/ALLPROJECTS/_analises/sentinel.md`. Trabalho autônomo da noite de 2026-12-09/10.

### Baseline antes de mudar
- [x] WIP da `postgres` commitado em 4 commits e pushado
- [x] Smoke do CI: 403 sem chave, 202 com chave, 1 job ✅
- [x] `test_rag.py` / `test_agent.py`: **não rodam** — `GEMINI_API_KEY` responde 402 (créditos pré-pagos esgotados), inclusive embeddings

### 1. Bombas de custo e bugs ✅
- [x] Dedup no enqueue: `jobs.dedup_key` único por tópico, vale para qualquer status
- [x] Quota em `db.enqueue_leads` (único caminho: API, webhook, poller): diária + mensal com +20% e aviso
- [x] Poller nunca reenfileira job `dead` (mesma chave `tenant:contato`)
- [x] `numemployees` lido como faixa ("25-50" → 25, "1000+" → 1000)
- [x] `hs_lead_status` fora do papel de orçamento (orçamento saiu do score)
- [x] Modelo fixado `gemini-2.5-flash-lite` (+ aviso se a API servir outro), teto de 4 iterações
- [x] Teto de custo diário por tenant e global (`llm_usage`), disjuntor de 10 min após 402/429
- [x] LangChain removido: chamadas de ferramenta nativas do google-genai
- [x] Robustez: conexão Postgres por thread na API, refresh de token serializado entre processos, lead não é regravado após desinstalação, guarda de SSRF no scraper, e-mail/nome do contato removidos dos jobs concluídos (expurgo após 40 dias)

### 2. Cascata de CNPJ com prova ✅ (`app/cnpj.py`, `scripts/h1_cnpj.py`)
- [x] Fontes: registro.br RDAP (titular do domínio .br), site (home/rodapé, privacidade, termos, contato, sobre, JSON-LD, respeita robots.txt), e-mail declarado na Receita (CNPJá aberto → ReceitaWS), campo do formulário
- [x] Dígitos verificadores, contexto de terceiro ("desenvolvido por", gateways), blocklist verificada de 12 gateways, CNAE típico de agência/pagamento exige corroboração
- [x] Grava só com confiança alta e guarda a evidência (URL + trecho); QSA nunca armazenado; e-mails da Receita reduzidos ao domínio
- [x] **H1 medido em 100 domínios reais** (lista montada por agente a partir de fontes públicas, às cegas quanto ao CNPJ): **66/100 gravados, 66/66 certos** na conferência à mão (`data/h1/conferencia.csv`). Sem os 4 domínios que coincidiram com o conjunto de desenvolvimento: 62/96. Fontes: rodapé 27, registro.br 26, privacidade 10, e-mail Receita 3. Mediana 1,6 s/domínio.
- [x] Rodada de controle do zero (cache novo, depois do guarda de SSRF): 63/100, mesmos CNPJs; as 3 perdas eram respostas do registro.br sem o id do titular (sob carga) gravadas como negativas no cache. Corrigido (não cacheia) → os 3 voltam: 66/100 idênticos
- [ ] Conferência independente por outro agente (caiu por limite de uso; refazer)
- [ ] H1b (% de e-mail pessoal em leads reais) precisa de leads reais

### 3. Score novo ✅ (`app/scoring.py`)
- [x] Regras sobre dados da Receita (porte, CNAE, situação, idade, capital, MEI) + RAG contra o ICP do tenant (TF-IDF offline; pgvector opcional)
- [x] Tier HOT/WARM/COLD e motivo em pt-BR com a prova do CNPJ; travas (baixada, pessoal, MEI, CNAE excluído, UF)
- [x] Contato identificado pelo domínio do e-mail; campo `company` não é mais obrigatório

### 4. Backtest offline ✅ (`scripts/backtest.py`)
- [x] CSV (e-mail + ganho/perdido) → ranking + "X dos Y negócios ganhos seriam HOT", taxa por tier, concordância par a par
- [x] CSV sintético realista (80 leads, empresas fictícias): 17/25 ganhos seriam HOT, concordância 76% — **demonstração, não valida a H2**
- [x] Teste: embaralhar a coluna de resultado não muda nenhuma nota

### 5. Tarefa HOT + propriedades ✅
- [x] `sentinel_score`, `_tier`, `_motivo`, `_cnpj`, `_cnpj_fonte`, `_scored_at` (grupo `sentinel`, criados na instalação)
- [x] Tarefa via API de tarefas (assoc. 204, dono do contato, prioridade alta), no máximo uma por contato

### 6. App formato projetos + multi-tenant ✅ (sem conta)
- [x] `hubspot-app/` (plataforma 2026.09, OAuth, webhooks `contact.creation` + `contact.privacyDeletion`)
- [x] OAuth com state assinado, `/oauth/2026-09/token`, refresh, tokens Fernet; desinstalação por `invalid_grant` e `DELETE external-install`; dados do portal apagados
- [x] `tenants` + `tenant_id` em leads/jobs/profiles/llm_usage, ICP e cotas por cliente
- [x] `scripts/fake_hubspot.py` + `docker-compose.fake.yml`; ponta a ponta com stack real e domínios reais: instalação → 6 propriedades → webhook → score → write-back → 3 tarefas HOT → poller pegou contato sem webhook
- [x] 55 testes offline (`tests/`), rodando no CI
- [ ] BLOQUEIO: conta de desenvolvedor HubSpot → `hs project upload`, portal de teste, instalação real (`docs/hubspot-app.md`)
- [ ] Journal de webhooks para desinstalação (opcional; hoje `invalid_grant` em ≤15 min)

### Revisão cética (agente Sonnet) → corrigido ✅
- [x] crm_sync e poller isolados por tenant (um portal revogado não apaga nem trava os outros); lote com contato ruim cai para envio um a um
- [x] DNS fixado no IP verificado (anti DNS rebinding), NAT64 bloqueado, prazo de 15 s por página, robots.txt com teto, falha de site não vai para cache
- [x] XSS no callback OAuth, `compare_digest` com bytes, entradas inválidas → 400, Retry-After limitado a 10 s
- [x] CNPJ digitado no formulário só vale com registro.br ou site; empate entre empresas fortes de marcas diferentes = ambíguo (mesmo grupo segue); H1 offline reproduz 66/100 idêntico
- [x] Desinstalar não zera cota, dedup nem orçamento de LLM (jobs ficam sem payload); privacidade apaga/limpa jobs do contato; CPF removido da razão social de MEI e nome do MEI não vai para a IA; URLs/trechos de site não vão para a IA
- [x] Disjuntor do LLM pelo código HTTP; job que derruba o worker vira `dead` após 3 tentativas; poller ligado por padrão (pontua os adiados pela cota); Postgres só em 127.0.0.1
- [x] Ponta a ponta refeito com imagens novas: 1 chamada Gemini (402) e pausa; jobs concluídos sem e-mail

### 7. Rascunhos ✅ (`docs/lancamento/`, nada enviado)
- [x] Oferta 1 página, 20 convites (5 agências, 15 gestores) + follow-ups, roteiro do vídeo de 2 min, termos, privacidade, DPA (rascunhos para advogado)

### Bloqueios (só o Alexandre)
- [ ] Crédito no Gemini (402) — sem isso o agente não escreve o motivo; a nota sai igual
- [ ] Conta de desenvolvedor HubSpot (SMS/CAPTCHA) e portal de teste
- [ ] Domínio + VPS com HTTPS para o `targetUrl` do webhook e o redirect OAuth
- [ ] ME + contador, termos revisados por advogado

---

## Step 13: Segunda rodada (2026-12-10) ✅

### 1. H1 sem o viés da lista ✅
- [x] Amostra 2 (`data/h1/amostra2.csv`): 100 e-mails de contato tirados de catálogos de feiras e diretórios industriais (Febratex, Higiexpo, FIEMG, Fimma, Intermach, AgroBrasília, SIMEC-CE): 50 PMEs com site próprio, 15 médias, 12 com e-mail em domínio diferente do site, 13 em provedor gratuito, 10 pessoais fictícios; 12 UFs (SC/SP/RS somam 57 de 90); montada às cegas quanto ao CNPJ
- [x] **55/100 gravados** (71% dos 77 com domínio próprio; 0/23 provedor/pessoal, esperado), **55/55 certos** na conferência à mão (`conferencia2.csv`); 2 ambíguos (o e-mail é de outra empresa do mesmo grupo/cidade que a marca do catálogo) → 53/55 = 96% na leitura estrita
- [x] Conferência independente (agente Sonnet) de 30 da amostra 1: **30/30 certos** (`conferencia_independente.csv`); achou o aurum.com.br exibindo CNPJ baixado → regra nova
- [ ] H1b: a fração de e-mail pessoal em leads reais continua sem medida (na amostra é por construção). Na amostra 2, 13 de 90 empresas publicam e-mail de provedor: o campo CNPJ no formulário importa

### 2. Desinstalação pelo formato atual ✅
- [x] Journal de webhooks: token `client_credentials`, assinatura `APP_LIFECYCLE_EVENT` 4-1916193 por portal na instalação (re-tentada a cada hora), leitura a cada 60 s com offset em `journal_state`, reinício se o offset expirar, evento antigo não derruba reinstalação; renovação de token (`invalid_grant`) segue como reserva
- [x] Servidor falso com journal + 4 testes

### 3. Motivo sem IA ✅
- [x] Frases em pt-BR: quem é a empresa (porte, idade, capital), encaixe no ICP com CNAE, prova do CNPJ ("pelo registro.br e pelo rodapé do site") e próxima ação ("Ligue hoje", "Peça o CNPJ...")
- [x] Casos: provedor gratuito, CNPJ não confirmado, baixada (descarte) x inapta/suspensa (regularizar), CNPJ baixado em domínio ativo ("confirme antes de descartar")
- [x] 20 exemplos reais em `docs/lancamento/exemplos-de-motivo.md`

### 4. Demonstração sem conta ✅
- [x] `make demo`: Compose + HubSpot falso, instala o portal 4242, 30 leads reais da amostra 2 pelo webhook assinado, relatório `demo/relatorio.html` (ficha estilo comprovante da Receita, carimbo por tier); rodado: 30 leads em ~150 s, 12 quentes, 15 CNPJs com prova, 12 tarefas
- [x] Conferido em 375px; prints em `~/ALLPROJECTS/_prints/sentinel/`

### 5. Revisão cética ✅
- [x] 9 grupos de achados corrigidos: `occurredAt` robusto, worker reconstruído no demo, re-assinatura, motivo sem "médio/grande porte" nem "descarte" para inapta, demo que falha cedo e conta só CNPJ achado pelo domínio, chave da demo preguiçosa, teto de tempo do journal, migração automática no start do worker, links só http(s)
- [x] 63 testes offline
