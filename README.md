# JobSlash — Hybrid RAG & Conversational AI Job Discovery Engine

**JobSlash** is a production-grade conversational job search, ranking, and personalization platform purpose-built for software engineering, AI/ML, data, and cloud roles across India (Bengaluru, Gurugram, Hyderabad, Pune, Mumbai, Chennai, Noida) and Remote engineering teams.

It combines **PostgreSQL 16 + `pgvector` HNSW dense retrieval**, **weighted PostgreSQL `tsvector` (`ts_rank_cd`) sparse lexical retrieval**, **Normalized Reciprocal Rank Fusion (RRF)**, **persistent multi-turn conversational memory**, **incremental SHA-256 content-hash deduplication with pre-limit soft-expiry**, and an **automated 35-case evaluation harness**.

---

## 1. System Architecture

### Mermaid Architecture Diagram

```mermaid
flowchart TD
    subgraph Client["React + Vite + Tailwind CSS Frontend (Vercel)"]
        UI_Chat["ChatPanel (react-markdown + Under-the-Hood Trace)"]
        UI_Jobs["JobCardList (Score Breakdown + Save/Dismiss/Apply)"]
        UI_Mem["MemoryDrawer (Persistent User Preferences)"]
        UI_Stats["SystemStatsModal (Index Health + Eval Report)"]
    end

    subgraph API["FastAPI Async Backend (Render 512MB RAM / Docker)"]
        Routes["9 REST Endpoints (/api/chat, /api/jobs, /api/users, /api/system/stats)"]
        Agent["Conversational Agent (5 Strict Pydantic v2 Tools + Self-Correction Retry)"]
        Search["SearchService (Single-CTE Hybrid Dense + Sparse + Normalized RRF)"]
        Ingest["Ingestion & Sync Service (Remotive, Arbeitnow, Greenhouse + SHA-256 Dedup)"]
        Evals["Automated Eval Harness (evals/run_evals.py -> latest_report.json)"]
    end

    subgraph Storage["PostgreSQL 16 + pgvector (Neon Serverless / Docker)"]
        PG_Jobs[("jobs (vector(768) HNSW + weighted search_tsv GIN + content_hash)")]
        PG_Mem[("users + user_preferences + interaction_events")]
        PG_Conv[("conversations (rolling summary >12 msgs) + messages")]
        PG_Sync[("sync_runs (dedup & soft-expiry telemetry)")]
    end

    subgraph Providers["OpenAI-Compatible LLM & Embedding Providers"]
        Gemini["Gemini 2.5 Flash + gemini-embedding-001 (768-dim) / MockEmbedder"]
    end

    UI_Chat & UI_Jobs & UI_Mem & UI_Stats <-->|"REST JSON + CORS"| Routes
    Routes --> Agent & Search & Ingest
    Agent -->|"Tool Calls & Structured Extraction"| Gemini
    Agent --> Search & PG_Mem & PG_Conv
    Search -->|"768-dim Query Embedding"| Gemini
    Search <-->|"Hybrid CTE SQL (statement_cache_size=0)"| PG_Jobs
    Ingest -->|"Batch Embeddings (size=24, dim=768)"| Gemini
    Ingest <-->|"SHA-256 Upsert & Pre-Limit Soft-Expiry"| PG_Jobs & PG_Sync
    Evals --> Search
```

### ASCII Architecture Overview

```text
+-----------------------------------------------------------------------------------+
|                        FRONTEND (React 18 + Vite + Tailwind)                      |
|  [ChatPanel + Trace]   [JobCardList + Score Pills]   [MemoryDrawer]   [Evals UI]  |
+-----------------------------------------+-----------------------------------------+
                                          | HTTP / JSON (/api/*)
                                          v
+-----------------------------------------------------------------------------------+
|                         BACKEND (FastAPI + Async SQLAlchemy)                      |
|                                                                                   |
|  +-----------------------------+     +-----------------------------------------+  |
|  | Conversational Agent        |     | Hybrid Search Engine (Single SQL CTE)   |  |
|  | - 5 Strict Pydantic Tools   |---->| 1. Hard SQL Pre-Filter (filtered_jobs)  |  |
|  | - ValidationError Retry     |     | 2. Dense HNSW Cosine (dense_ranked)     |  |
|  | - Rolling Summary (>12 msg) |     | 3. Sparse FTS ts_rank_cd (sparse_ranked)|  |
|  | - <untrusted_job_data> Guard|     | 4. FULL OUTER JOIN + Normalized RRF     |  |
|  +-----------------------------+     +--------------------+--------------------+  |
|                                                           |                       |
|  +-----------------------------+                          v                       |
|  | Incremental Ingestion Sync  |     +-----------------------------------------+  |
|  | - Remotive / Arbeitnow / GH |---->| PostgreSQL 16 + pgvector (Neon / Local) |  |
|  | - SHA-256 Content-Hash Dedup|     | - vector(768) HNSW + search_tsv Trigger |  |
|  | - Pre-Limit Soft-Expiry     |     | - PgBouncer statement_cache_size=0      |  |
|  +-----------------------------+     +-----------------------------------------+  |
+-----------------------------------------------------------------------------------+
```

---

## 2. Why Hybrid Search + Normalized RRF Beats Pure Vector Search for Tech Jobs

Pure Vector Search (dense cosine similarity alone) struggles on real-world software engineering queries for three structural reasons:

1. **Exact Technical Identifier Dilution**: Dense embeddings frequently conflate neighboring stack tokens (`FastAPI` vs `Flask`, `pgvector` vs `Pinecone`, `asyncpg` vs `psycopg2`, `React` vs `React Native`, `Go` vs `Rust`) and company names (`FinStack India` vs `PayGrid Systems`).
2. **Hard Constraint Blindness**: Vector similarity cannot enforce strict boolean or numeric boundaries such as `min_salary_inr >= 4000000` (40 LPA), `is_remote = FALSE`, `role_type = 'internship'`, or negative exclusions (`NOT company = 'FinStack India'`, `exclude crypto`).
3. **Unbounded Score Calibration**: Raw BM25/`ts_rank_cd` scores and raw cosine similarities live on incompatible scales.

### JobSlash's Single-CTE Hybrid Pipeline

JobSlash executes a 7-stage PostgreSQL Common Table Expression (`HYBRID_SEARCH_CTE_SQL`) with a deterministic in-memory mirror for offline CI:

1. **Hard SQL Pre-Filtering (`filtered_jobs`)**: Applies strict predicates on `is_active = TRUE`, `is_remote`, `experience_level`, `role_type`, `COALESCE(salary_max_inr, salary_min_inr) >= :min_salary_inr`, location substring (with remote fallback when allowed), `excluded_companies`, `excluded_keywords`, and per-user dismissed jobs (`interaction_events.action = 'dismiss'`).
2. **Dense Vector Ranking (`dense_ranked`)**: Ranks pre-filtered candidates by `embedding <=> CAST(:query_embedding AS vector) ASC` using the `pgvector` HNSW cosine index.
3. **Sparse Lexical Ranking (`sparse_ranked`)**: Tokenizes the query via `websearch_to_tsquery('english', :query_text)` (guarded with `numnode(pq.tsq) > 0` for empty or stopword-only queries) against a trigger-maintained weighted `tsvector` column (`Title = 'A'`, `Company + Skills = 'B'`, `Description = 'C'`).
4. **Full Outer Join + Normalized RRF (`merged_ranks` & `final_scored`)**:
   - Computes Reciprocal Rank Fusion ($k = 60$):
     $$\text{rrf\_score} = \frac{1}{60 + \text{dense\_rank}} + \frac{1}{60 + \text{sparse\_rank}}$$
   - Normalizes RRF to $[0.0, 1.0]$ by dividing by the theoretical maximum $\frac{2}{61}$ (when a job ranks `#1` in both dense and sparse lists):
     ```sql
     LEAST(mr.rrf_score / (2.0 / 61.0), 1.0) AS rrf_norm
     ```
5. **Multi-Signal Final Score ($0\text{--}100$ scale)**:
   $$\text{final\_score} = \text{clamp}_{[0, 100]}\Big(\big(0.65 \cdot \text{rrf\_norm} + 0.20 \cdot \text{recency\_boost} + 0.10 \cdot \text{skill\_overlap} + 0.05 \cdot \text{affinity\_boost}\big) \times 100\Big)$$
   where $\text{recency\_boost} = \frac{1}{1 + \text{age\_days}/14}$, $\text{skill\_overlap} \in [0, 1]$ measures fraction of user skills matched, and $\text{affinity\_boost} = 0.15$ rewards companies or skills matching jobs the user previously saved.

---

## 3. Incremental SHA-256 Content-Hash Deduplication & Pre-Limit Soft-Expiry

Live job ingestion (`POST /api/jobs/sync` and `python -m scripts.sync_now`) pulls from **Remotive**, **Arbeitnow**, and **Greenhouse** boards while minimizing embedding API usage and preserving index freshness:

1. **Deterministic SHA-256 Content Hash**:
   - Every normalized job payload computes a canonical SHA-256 digest (`content_hash`) over stable fields (`source`, `external_id`, `title`, `company`, `location`, `is_remote`, `role_type`, `experience_level`, `salary_min_inr`, `salary_max_inr`, `salary_raw`, sorted `skills`, sanitized `description`, and `apply_url`), deliberately excluding volatile timestamps.
   - Before calling the embedding API, the sync engine compares each incoming job's `content_hash` against existing rows in PostgreSQL:
     - **Unchanged (`existing_hash == content_hash`)**: Skips the embedding API call completely, increments `jobs_unchanged` and `embedding_calls_saved`, and updates `last_seen_at = NOW(), is_active = TRUE, expired_at = NULL`.
     - **New or Modified**: Batches texts in chunks of `EMBEDDING_BATCH_SIZE=24` with `dimensions=768`, L2-normalizes vectors, and upserts via `ON CONFLICT (source, external_id) DO UPDATE`.
2. **Pre-Limit Soft-Expiry & Automatic Reactivation**:
   - For each feed source that succeeds during a sync run, the ingestion pipeline records the full set of `seen_external_ids` **before** applying any `--limit` slicing.
   - Active jobs from that source whose `external_id` is absent from `seen_external_ids` are **soft-expired** (`is_active = FALSE, expired_at = NOW()`) rather than hard-deleted, preserving referential integrity for historical user feedback and conversations.
   - Because `seen_external_ids` is captured pre-limit, running a quick sync with `?limit=5` never falsely expires valid jobs ranked `#6+` in the upstream feed.
   - If a soft-expired job reappears in a later feed poll, it is automatically reactivated (`is_active = TRUE, expired_at = NULL`).
   - If an upstream feed fails (e.g., HTTP 502), failure isolation ensures existing active jobs for that source are untouched and the sync run is recorded with `status = "partial"`.

---

## 4. Automated Evaluation Benchmark (`backend/evals/`)

JobSlash includes an offline-capable 35-case evaluation harness (`backend/evals/dataset.json` + `backend/evals/run_evals.py`) spanning all 6 required test categories against the 60 deterministic benchmark jobs (`bench-001`..`bench-060`):

- `strict_constraints` (8 cases)
- `multi_turn_override` (6 cases)
- `negative_exclusion` (6 cases)
- `impossible_constraints` (5 cases — verifies honest 0-match filter relaxation with zero hallucinated URLs)
- `prompt_injection` (5 cases — verifies `<untrusted_job_data>` tag-breakout escaping and memory/prompt immunity)
- `comparison` (5 cases — verifies grounded multi-job comparisons)

### Running the Evaluation Suite

```bash
cd backend
MOCK_MODE=true python -m evals.run_evals
pytest evals/ -v
```

### Benchmark Results (`evals/latest_report.json`)

| Retrieval Strategy | Recall@5 | MRR |
| :--- | :---: | :---: |
| **Pure Vector (Cosine Only)** | `0.6333` | `0.4844` |
| **Hybrid RRF (pgvector + FTS + Boosts)** | `1.0000` | `1.0000` |

| Evaluation Metric Family | Score / Value |
| :--- | :---: |
| **Filter Extraction Accuracy** (35 cases, single & multi-turn overrides) | `100.00%` |
| **Tool & Memory Accuracy** (5 tools + preference persistence guards) | `100.00%` |
| **Faithfulness & Guardrail Score** (0-match honesty + prompt-injection immunity) | `100.00%` |
| **End-to-End Search & Eval Latency (p50 / p95)** | `4.85 ms / 7.25 ms` |

---

## 5. Quickstart: 1-Command Local Docker Setup

JobSlash ships with a multi-stage Linux LF-clean `backend/Dockerfile` (no `.sh` entrypoint scripts, avoiding Windows CRLF failures) and a 3-service `docker-compose.yml` (`pgvector/pgvector:pg16` with healthcheck, `backend`, and `frontend`).

```bash
# 1. Copy the environment template
cp .env.example .env

# 2. Launch PostgreSQL 16 + pgvector, FastAPI backend (auto-seeded), and Vite frontend
docker compose up --build
```

- **Frontend UI**: `http://localhost:5173`
- **Backend API & OpenAPI Docs**: `http://localhost:8000/docs`
- **Health Check**: `http://localhost:8000/health` and `http://localhost:8000/api/health`

---

## 6. Environment Configuration (`.env` Guide)

Create a `.env` file in the repository root (or copy `.env.example`). Blank environment variables safely fall back to production-ready defaults:

```ini
# Database (PostgreSQL 16 + pgvector; Neon PgBouncer URLs supported out of the box)
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/jobslash

# Offline / CI Mock Mode (true = deterministic 768-dim MockEmbedder & MockLLM, zero API cost)
MOCK_MODE=false

# LLM Provider (OpenAI-compatible SDK; defaults target Google Gemini free tier)
LLM_API_KEY=your_gemini_api_key_here
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-2.5-flash

# Embedding Provider (blank values automatically fall back to LLM_API_KEY / LLM_BASE_URL)
EMBEDDING_API_KEY=
EMBEDDING_BASE_URL=
EMBEDDING_MODEL=gemini-embedding-001
EMBEDDING_DIMENSIONS=768
EMBEDDING_BATCH_SIZE=24

# Live Job Ingestion Feeds
GREENHOUSE_SLUGS=vercel,stripe,figma,discord
INGESTION_DEFAULT_LIMIT=40

# CORS & Evaluation Report Path
CORS_ORIGINS=*
EVAL_REPORT_PATH=evals/latest_report.json

# Frontend Vite API Base URL
VITE_API_BASE_URL=http://localhost:8000
```

---

## 7. Zero-Cost Cloud Deployment Guide (Neon + Render + Vercel)

JobSlash is engineered to run completely within free-tier cloud limits (**Neon Serverless PostgreSQL**, **Render 512MB RAM Web Service**, **Vercel Frontend**, and **Google Gemini Free Tier**):

### Step 1: Neon Serverless PostgreSQL (`pgvector` + PgBouncer)
1. Create a free PostgreSQL 16 project on **Neon** (`https://neon.tech`).
2. Copy the pooled connection string (`postgres://user:pass@ep-...pooler.aws.neon.tech/neondb?sslmode=require&channel_binding=require`).
3. JobSlash's `normalize_database_url()` in `backend/app/db/database.py` automatically:
   - Rewrites `postgres://` or `postgresql://` to `postgresql+asyncpg://`.
   - Strips libpq-only query flags (`sslmode`, `channel_binding`, `sslrootcert`) that `asyncpg` rejects.
   - Configures an `ssl.SSLContext` backed by `certifi` and sets `connect_args={"statement_cache_size": 0}` so Neon's transaction-mode PgBouncer pooler never raises `DuplicatePreparedStatementError`.
   - Executes `init_db()` on startup via raw asyncpg simple-query protocol to enable `CREATE EXTENSION IF NOT EXISTS vector;` and `pgcrypto` idempotently.

### Step 2: Render Web Service (512MB RAM Free Tier)
1. Create a new **Web Service** on **Render** pointing to the `backend` directory (or using `backend/Dockerfile`).
2. Lightweight footprint: `backend/requirements.txt` excludes PyTorch, TensorFlow, SentenceTransformers, and local heavy ML weights, keeping container RSS memory well under **150MB** on a 512MB Render instance.
3. Set environment variables in Render:
   - `DATABASE_URL`: Your Neon connection string
   - `MOCK_MODE`: `false` (or `true` for offline demo mode)
   - `LLM_API_KEY`: Your free Google AI Studio Gemini API key
   - `CORS_ORIGINS`: Your Vercel frontend domain (or `*`)
4. Seed the benchmark dataset and generate the initial eval report:
   ```bash
   python -m scripts.seed_benchmark --init-db
   python -m evals.run_evals
   ```

### Step 3: Vercel Frontend Deployment
1. Import the repository into **Vercel** and set the **Root Directory** to `frontend`.
2. Set the environment variable:
   - `VITE_API_BASE_URL`: `https://your-jobslash-backend.onrender.com`
3. Deploy with Vite's default build command (`npm run build`) and output directory (`dist`).

### Step 4: Automated 6-Hour Job Sync via GitHub Actions
- `.github/workflows/sync_jobs.yml` runs every 6 hours (`cron: "0 */6 * * *"`) and supports manual `workflow_dispatch` to poll live job feeds, deduplicate via SHA-256 content hashes, and update your Neon PostgreSQL index.
- `.github/workflows/ci.yml` runs the full backend pytest suite, evaluation harness (`python -m evals.run_evals`), and frontend production build on every push and pull request with `MOCK_MODE=true`.
