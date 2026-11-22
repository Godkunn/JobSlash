-- JobSlash PostgreSQL 16 + pgvector Schema
-- Idempotent DDL safe to execute repeatedly via asyncpg Simple Query Protocol.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Jobs index
CREATE TABLE IF NOT EXISTS jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    external_id TEXT NOT NULL,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    is_remote BOOLEAN NOT NULL DEFAULT FALSE,
    role_type TEXT NOT NULL DEFAULT 'full_time'
        CHECK (role_type IN ('internship', 'full_time', 'contract')),
    experience_level TEXT NOT NULL DEFAULT 'mid'
        CHECK (experience_level IN ('intern', 'junior', 'mid', 'senior')),
    salary_min_inr INTEGER,
    salary_max_inr INTEGER,
    salary_raw TEXT,
    skills TEXT[] NOT NULL DEFAULT '{}',
    description TEXT NOT NULL DEFAULT '',
    apply_url TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL,
    embedding vector(768),
    search_tsv tsvector,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    posted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expired_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_jobs_source_external_id UNIQUE (source, external_id)
);

CREATE OR REPLACE FUNCTION jobs_search_tsv_trigger()
RETURNS trigger AS $$
BEGIN
    NEW.search_tsv :=
        setweight(to_tsvector('english', COALESCE(NEW.title, '')), 'A') ||
        setweight(
            to_tsvector(
                'english',
                COALESCE(NEW.company, '') || ' ' || COALESCE(array_to_string(NEW.skills, ' '), '')
            ),
            'B'
        ) ||
        setweight(to_tsvector('english', COALESCE(NEW.description, '')), 'C');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_jobs_search_tsv ON jobs;
CREATE TRIGGER trg_jobs_search_tsv
    BEFORE INSERT OR UPDATE ON jobs
    FOR EACH ROW
    EXECUTE FUNCTION jobs_search_tsv_trigger();

CREATE INDEX IF NOT EXISTS idx_jobs_embedding_hnsw
    ON jobs USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS idx_jobs_search_tsv_gin
    ON jobs USING gin (search_tsv);

CREATE INDEX IF NOT EXISTS idx_jobs_skills_gin
    ON jobs USING gin (skills);

CREATE INDEX IF NOT EXISTS idx_jobs_active_composite
    ON jobs (is_active, is_remote, experience_level, posted_at DESC)
    WHERE is_active = TRUE;

CREATE INDEX IF NOT EXISTS idx_jobs_source_active
    ON jobs (source, is_active);

-- 2. Users
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Long-term user memory (prefer_remote is intentionally nullable: NULL = no preference)
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    target_roles TEXT[] NOT NULL DEFAULT '{}',
    skills TEXT[] NOT NULL DEFAULT '{}',
    preferred_locations TEXT[] NOT NULL DEFAULT '{}',
    prefer_remote BOOLEAN,
    min_salary_inr INTEGER CHECK (min_salary_inr IS NULL OR min_salary_inr >= 0),
    experience_level TEXT CHECK (
        experience_level IS NULL OR experience_level IN ('intern', 'junior', 'mid', 'senior')
    ),
    excluded_keywords TEXT[] NOT NULL DEFAULT '{}',
    excluded_companies TEXT[] NOT NULL DEFAULT '{}',
    notes TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. Conversations
CREATE TABLE IF NOT EXISTS conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT 'New Search',
    summary TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conversations_user_updated
    ON conversations (user_id, updated_at DESC);

-- 5. Messages
CREATE TABLE IF NOT EXISTS messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system', 'tool')),
    content TEXT NOT NULL,
    trace_json JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation_created
    ON messages (conversation_id, created_at ASC);

-- 6. User-Job interaction feedback events
CREATE TABLE IF NOT EXISTS interaction_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('view', 'save', 'dismiss', 'apply_click')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_interaction_events_user_action
    ON interaction_events (user_id, action, job_id);

CREATE INDEX IF NOT EXISTS idx_interaction_events_job_id
    ON interaction_events (job_id);

-- 7. Ingestion sync run metrics
CREATE TABLE IF NOT EXISTS sync_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'success', 'completed', 'partial', 'failed')),
    sources_attempted TEXT[] NOT NULL DEFAULT '{}',
    sources_succeeded TEXT[] NOT NULL DEFAULT '{}',
    sources_failed TEXT[] NOT NULL DEFAULT '{}',
    jobs_fetched INTEGER NOT NULL DEFAULT 0,
    jobs_inserted INTEGER NOT NULL DEFAULT 0,
    jobs_updated INTEGER NOT NULL DEFAULT 0,
    jobs_unchanged INTEGER NOT NULL DEFAULT 0,
    jobs_expired INTEGER NOT NULL DEFAULT 0,
    embedding_calls_made INTEGER NOT NULL DEFAULT 0,
    embedding_calls_saved INTEGER NOT NULL DEFAULT 0,
    error_summary TEXT
);

CREATE INDEX IF NOT EXISTS idx_sync_runs_started_at
    ON sync_runs (started_at DESC);
