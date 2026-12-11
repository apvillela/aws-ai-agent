-- Idempotent: runs on first `docker compose up` via docker-entrypoint-initdb.d, and is
-- safe to re-run by hand with `psql -f app/schema.sql` (every change is IF NOT EXISTS).

CREATE EXTENSION IF NOT EXISTS vector;

-- ── Tenants (one per HubSpot portal) ─────────────────────────────────────────
-- Tenant 1 is the API-only demo tenant used by POST /leads.

CREATE TABLE IF NOT EXISTS tenants (
    id                    bigserial PRIMARY KEY,
    hub_id                bigint UNIQUE,                 -- HubSpot portalId
    name                  text NOT NULL,
    status                text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'uninstalled')),
    access_token_enc      text,                          -- Fernet ciphertext, never plaintext
    refresh_token_enc     text,
    token_expires_at      timestamptz,
    icp                   jsonb NOT NULL DEFAULT '{}',
    daily_lead_quota      integer NOT NULL DEFAULT 200,  -- cost fuse
    monthly_lead_quota    integer NOT NULL DEFAULT 1000, -- plan size; +20% tolerance, then stop
    daily_llm_budget_usd  numeric(8, 4) NOT NULL DEFAULT 0.50,
    hot_threshold         integer NOT NULL DEFAULT 70,
    create_hot_tasks      boolean NOT NULL DEFAULT true,
    quota_warned_month    date,
    installed_at          timestamptz NOT NULL DEFAULT now(),
    uninstalled_at        timestamptz
);

INSERT INTO tenants (id, name) VALUES (1, 'demo') ON CONFLICT (id) DO NOTHING;
SELECT setval(pg_get_serial_sequence('tenants', 'id'), GREATEST((SELECT max(id) FROM tenants), 1));

-- ── ICP knowledge base (RAG) ─────────────────────────────────────────────────
-- Text is always there (the lexical retriever needs only that); the embedding is filled
-- when Gemini embeddings are available, for the pgvector retriever.

CREATE TABLE IF NOT EXISTS profiles (
    id          text PRIMARY KEY,
    embedding   vector(1024),            -- gemini-embedding-001 output_dimensionality
    text        text NOT NULL,
    category    text NOT NULL,
    sector      text,
    size_range  text,
    budget      text
);
ALTER TABLE profiles ADD COLUMN IF NOT EXISTS tenant_id bigint NOT NULL DEFAULT 1 REFERENCES tenants(id) ON DELETE CASCADE;
ALTER TABLE profiles ALTER COLUMN embedding DROP NOT NULL;

CREATE INDEX IF NOT EXISTS profiles_embedding_idx
    ON profiles USING hnsw (embedding vector_cosine_ops);

-- ── Leads ────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS leads (
    lead_id             text PRIMARY KEY,
    company_name        text,
    sector              text,
    company_size        integer,
    contact_email       text,
    source              text,
    hubspot_contact_id  text,
    received_at         timestamptz,
    score               numeric(5, 1),
    tier                text,
    summary             text,
    rag_similarity      numeric(6, 4),
    rag_context_snippet text,
    processed_at        timestamptz,
    status              text NOT NULL DEFAULT 'enriched'
);
ALTER TABLE leads ADD COLUMN IF NOT EXISTS tenant_id bigint NOT NULL DEFAULT 1 REFERENCES tenants(id) ON DELETE CASCADE;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS email_domain text;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS cnpj text;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS cnpj_fonte text;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS cnpj_prova text;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS cnpj_evidencias jsonb;  -- [{fonte, pagina, url, trecho}] of public pages
ALTER TABLE leads ADD COLUMN IF NOT EXISTS empresa jsonb;     -- public Receita data, no partners
ALTER TABLE leads ADD COLUMN IF NOT EXISTS fatores jsonb;     -- score breakdown
ALTER TABLE leads ADD COLUMN IF NOT EXISTS owner_id text;
ALTER TABLE leads ADD COLUMN IF NOT EXISTS llm_used boolean NOT NULL DEFAULT false;

CREATE INDEX IF NOT EXISTS leads_tenant_idx ON leads (tenant_id, processed_at);

-- ── Job queue (SQS + DLQ semantics) ──────────────────────────────────────────
--
-- A claimed job is not deleted, its available_at is pushed into the future. That is
-- SQS's visibility timeout: a worker that dies mid-job leaves the row behind and it
-- becomes claimable again. After MAX_ATTEMPTS it parks as 'dead', which is the DLQ.
-- Finished jobs stay as 'done' rather than being deleted: the quotas count them.

CREATE TABLE IF NOT EXISTS jobs (
    id            bigserial PRIMARY KEY,
    topic         text NOT NULL,
    payload       jsonb NOT NULL,
    status        text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'done', 'dead')),
    attempts      integer NOT NULL DEFAULT 0,
    available_at  timestamptz NOT NULL DEFAULT now(),
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_error    text
);
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS tenant_id bigint NOT NULL DEFAULT 1 REFERENCES tenants(id) ON DELETE CASCADE;
-- A key enqueues once, whatever the earlier job's status: a webhook redelivery or a poll
-- can't buy the same enrichment twice, and a dead job stays dead until retried by hand.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS dedup_key text;

CREATE INDEX IF NOT EXISTS jobs_claimable_idx ON jobs (topic, available_at) WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS jobs_dedup_idx ON jobs (topic, dedup_key);
CREATE INDEX IF NOT EXISTS jobs_quota_idx ON jobs (tenant_id, topic, created_at);

-- Wakes idle workers immediately instead of waiting out their poll interval.
CREATE OR REPLACE FUNCTION notify_job() RETURNS trigger AS $$
BEGIN
    PERFORM pg_notify('jobs', NEW.topic);
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE TRIGGER jobs_notify
    AFTER INSERT ON jobs FOR EACH ROW EXECUTE FUNCTION notify_job();

-- ── Outbox ───────────────────────────────────────────────────────────────────
--
-- The CRM write-back job (and, for HOT leads, the seller task) is enqueued by the same
-- transaction that writes the lead, so a scored lead can never be saved without them.
-- The task is deduplicated per contact: a re-score never creates a second task.

CREATE OR REPLACE FUNCTION enqueue_crm_sync() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'enriched' AND NEW.hubspot_contact_id IS NOT NULL THEN
        INSERT INTO jobs (topic, tenant_id, payload) VALUES ('crm_sync', NEW.tenant_id, jsonb_build_object(
            'hubspot_contact_id', NEW.hubspot_contact_id,
            'score',              NEW.score,
            'tier',               NEW.tier,
            'summary',            NEW.summary,
            'cnpj',               NEW.cnpj,
            'cnpj_fonte',         NEW.cnpj_fonte,
            'cnpj_prova',         NEW.cnpj_prova,
            'processed_at',       NEW.processed_at
        ));
        IF NEW.tier = 'HOT' THEN
            INSERT INTO jobs (topic, tenant_id, dedup_key, payload) VALUES (
                'hot_task', NEW.tenant_id, NEW.tenant_id || ':' || NEW.hubspot_contact_id,
                jsonb_build_object(
                    'hubspot_contact_id', NEW.hubspot_contact_id,
                    'owner_id',           NEW.owner_id,
                    'company_name',       NEW.company_name,
                    'score',              NEW.score,
                    'summary',            NEW.summary))
            ON CONFLICT (topic, dedup_key) DO NOTHING;
        END IF;
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE TRIGGER leads_crm_sync
    AFTER INSERT OR UPDATE ON leads FOR EACH ROW EXECUTE FUNCTION enqueue_crm_sync();

-- ── HubSpot webhooks journal (app lifecycle: uninstall) ─────────────────────
-- Where the worker stopped reading the journal. Journal files are kept by HubSpot for 3 days.

CREATE TABLE IF NOT EXISTS journal_state (
    id          integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    last_offset text,
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- ── Caches and cost accounting ───────────────────────────────────────────────

-- Public company data only (Receita record without partners, registro.br, site scan).
CREATE TABLE IF NOT EXISTS cache (
    ns          text NOT NULL,
    key         text NOT NULL,
    value       jsonb NOT NULL,
    fetched_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ns, key)
);

CREATE TABLE IF NOT EXISTS llm_usage (
    tenant_id      bigint NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    day            date NOT NULL,
    calls          integer NOT NULL DEFAULT 0,
    input_tokens   bigint NOT NULL DEFAULT 0,
    output_tokens  bigint NOT NULL DEFAULT 0,
    cost_usd       numeric(10, 6) NOT NULL DEFAULT 0,
    PRIMARY KEY (tenant_id, day)
);

-- ── Analytics ────────────────────────────────────────────────────────────────
-- Looker Studio, Metabase and Grafana all ship a native Postgres connector.

DROP VIEW IF EXISTS lead_analytics;
CREATE VIEW lead_analytics AS
SELECT tenant_id, lead_id, company_name, email_domain, cnpj, cnpj_fonte,
       empresa ->> 'porte' AS porte, empresa ->> 'cnae' AS cnae, empresa ->> 'uf' AS uf,
       empresa ->> 'situacao' AS situacao, source, score, tier, llm_used,
       received_at, processed_at
FROM leads
WHERE status = 'enriched';
