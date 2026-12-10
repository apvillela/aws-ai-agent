-- Idempotent: runs on first `docker compose up` via docker-entrypoint-initdb.d, and is
-- safe to re-run by hand with `psql -f app/schema.sql`.

CREATE EXTENSION IF NOT EXISTS vector;

-- ── Knowledge base (replaces S3 Vectors) ─────────────────────────────────────

CREATE TABLE IF NOT EXISTS profiles (
    id          text PRIMARY KEY,
    embedding   vector(1024) NOT NULL,   -- gemini-embedding-001 output_dimensionality
    text        text NOT NULL,
    category    text NOT NULL,
    sector      text,
    size_range  text,
    budget      text
);

CREATE INDEX IF NOT EXISTS profiles_embedding_idx
    ON profiles USING hnsw (embedding vector_cosine_ops);

-- ── Leads (replaces DynamoDB) ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS leads (
    lead_id             text PRIMARY KEY,
    company_name        text,
    sector              text,
    company_size        integer,
    budget_signal       text,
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

-- ── Job queue (replaces SQS + DLQ) ───────────────────────────────────────────
--
-- A claimed job is not deleted, its available_at is pushed into the future. That is
-- SQS's visibility timeout: a worker that dies mid-job leaves the row behind and it
-- becomes claimable again. After MAX_ATTEMPTS it parks as 'dead', which is the DLQ.
-- Finished jobs stay as 'done' rather than being deleted: the API's daily quota counts them.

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

CREATE INDEX IF NOT EXISTS jobs_claimable_idx
    ON jobs (topic, available_at) WHERE status = 'pending';

-- Wakes idle workers immediately instead of waiting out their poll interval.
CREATE OR REPLACE FUNCTION notify_job() RETURNS trigger AS $$
BEGIN
    PERFORM pg_notify('jobs', NEW.topic);
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE TRIGGER jobs_notify
    AFTER INSERT ON jobs FOR EACH ROW EXECUTE FUNCTION notify_job();

-- ── Outbox (replaces DynamoDB Streams) ───────────────────────────────────────
--
-- The CRM write-back job is enqueued by the same transaction that writes the lead, so a
-- scored lead can never be saved without its sync job, or the other way round.

CREATE OR REPLACE FUNCTION enqueue_crm_sync() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'enriched' AND NEW.hubspot_contact_id IS NOT NULL THEN
        INSERT INTO jobs (topic, payload) VALUES ('crm_sync', jsonb_build_object(
            'hubspot_contact_id', NEW.hubspot_contact_id,
            'score',              NEW.score,
            'tier',               NEW.tier,
            'summary',            NEW.summary,
            'processed_at',       NEW.processed_at
        ));
    END IF;
    RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE TRIGGER leads_crm_sync
    AFTER INSERT OR UPDATE ON leads FOR EACH ROW EXECUTE FUNCTION enqueue_crm_sync();

-- ── Analytics (replaces BigQuery) ────────────────────────────────────────────
-- Looker Studio, Metabase and Grafana all ship a native Postgres connector.

CREATE OR REPLACE VIEW lead_analytics AS
SELECT lead_id, company_name, sector, company_size, budget_signal, source,
       score, tier, rag_similarity, received_at, processed_at
FROM leads
WHERE status = 'enriched';
