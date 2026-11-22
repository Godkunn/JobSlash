"""Phase 1 verification suite (offline contract tests + optional live Postgres tests)."""

from __future__ import annotations

import asyncio
import compileall
import math
import os
import re
import ssl
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def test_compileall_and_imports() -> None:
    assert compileall.compile_dir(str(_BACKEND_DIR / "app"), quiet=1)
    assert compileall.compile_dir(str(_BACKEND_DIR / "scripts"), quiet=1)
    assert compileall.compile_dir(str(_BACKEND_DIR / "tests"), quiet=1)

    from app.config import Settings, get_settings
    from app.db.database import (
        dispose_engine,
        get_db,
        get_engine,
        get_session_factory,
        normalize_database_url,
    )
    from app.db.init_db import init_db
    from app.models.schemas import (
        EvalMode,
        ExperienceLevel,
        FeedbackAction,
        JobBase,
        JobCard,
        JobListResponse,
        RoleType,
        ScoreBreakdown,
        SearchMode,
        SearchQuery,
        SearchResponse,
        SyncRunSummary,
    )
    from scripts.seed_benchmark import (
        embed_text_deterministic,
        get_benchmark_jobs,
        seed_benchmark,
    )

    assert all(
        obj is not None
        for obj in (
            Settings,
            get_settings,
            dispose_engine,
            get_db,
            get_engine,
            get_session_factory,
            normalize_database_url,
            init_db,
            EvalMode,
            ExperienceLevel,
            FeedbackAction,
            JobBase,
            JobCard,
            JobListResponse,
            RoleType,
            ScoreBreakdown,
            SearchMode,
            SearchQuery,
            SearchResponse,
            SyncRunSummary,
            embed_text_deterministic,
            get_benchmark_jobs,
            seed_benchmark,
        )
    )


def test_settings_defaults_and_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import Settings, get_settings

    for key in (
        "MOCK_MODE",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "EMBEDDING_API_KEY",
        "EMBEDDING_BASE_URL",
        "EMBEDDING_MODEL",
        "EMBEDDING_DIMENSIONS",
        "EMBEDDING_BATCH_SIZE",
        "GREENHOUSE_SLUGS",
        "INGESTION_DEFAULT_LIMIT",
        "CORS_ORIGINS",
        "EVAL_REPORT_PATH",
    ):
        monkeypatch.delenv(key, raising=False)

    get_settings.cache_clear()
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2

    assert s1.LLM_MODEL == "gemini-2.5-flash"
    assert s1.EMBEDDING_MODEL == "gemini-embedding-001"
    assert s1.EMBEDDING_DIMENSIONS == 768
    assert 20 <= s1.EMBEDDING_BATCH_SIZE <= 32
    assert s1.INGESTION_DEFAULT_LIMIT == 40
    assert s1.greenhouse_slug_list == ["vercel", "stripe", "figma", "discord"]
    assert s1.cors_origin_list == ["*"]
    assert s1.EVAL_REPORT_PATH == "evals/latest_report.json"
    assert s1.eval_report_abs_path == _BACKEND_DIR / "evals/latest_report.json"

    monkeypatch.setenv("LLM_API_KEY", "llm-secret")
    monkeypatch.setenv("EMBEDDING_API_KEY", "")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "")
    monkeypatch.setenv("MOCK_MODE", "")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", " ")

    s3 = get_settings()
    assert s3.MOCK_MODE is False
    assert s3.EMBEDDING_DIMENSIONS == 768
    assert s3.effective_embedding_api_key == "llm-secret"
    assert s3.effective_embedding_base_url == s3.LLM_BASE_URL

    monkeypatch.setenv("MOCK_MODE", "true")
    monkeypatch.setenv("EMBEDDING_API_KEY", "emb-secret")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://emb.example/v1")
    s4 = get_settings()
    assert s4.MOCK_MODE is True
    assert s4.effective_embedding_api_key == "emb-secret"
    assert s4.effective_embedding_base_url == "https://emb.example/v1"
    assert isinstance(Settings(), Settings)


def test_settings_blank_string_fallback_for_non_empty_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import Settings, get_settings

    for key in (
        "DATABASE_URL",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "EMBEDDING_MODEL",
        "GREENHOUSE_SLUGS",
        "CORS_ORIGINS",
        "EVAL_REPORT_PATH",
        "LLM_API_KEY",
        "EMBEDDING_API_KEY",
        "EMBEDDING_BASE_URL",
    ):
        monkeypatch.setenv(key, "   " if key in ("DATABASE_URL", "EVAL_REPORT_PATH") else "")

    get_settings.cache_clear()
    s = get_settings()
    assert s.DATABASE_URL == Settings.model_fields["DATABASE_URL"].default
    assert s.LLM_BASE_URL == Settings.model_fields["LLM_BASE_URL"].default
    assert s.LLM_MODEL == "gemini-2.5-flash"
    assert s.EMBEDDING_MODEL == "gemini-embedding-001"
    assert s.GREENHOUSE_SLUGS == "vercel,stripe,figma,discord"
    assert s.CORS_ORIGINS == "*"
    assert s.EVAL_REPORT_PATH == "evals/latest_report.json"
    # API key and optional embedding base URL remain allowed to be empty
    assert s.LLM_API_KEY == ""
    assert s.EMBEDDING_API_KEY == ""
    assert s.EMBEDDING_BASE_URL == ""


def test_normalize_database_url_neon_and_pgbouncer() -> None:
    import asyncpg.connect_utils as cu

    from app.db.database import normalize_database_url

    neon_url = (
        "postgres://neondb_owner:p%40ssword@ep-cool-leaf.ap-southeast-1.aws.neon.tech"
        "/neondb?sslmode=require&channel_binding=require&timeout=10"
    )
    norm_url, connect_args = normalize_database_url(neon_url)
    assert norm_url == (
        "postgresql+asyncpg://neondb_owner:p%40ssword@ep-cool-leaf.ap-southeast-1.aws.neon.tech"
        "/neondb?timeout=10"
    )
    assert connect_args["statement_cache_size"] == 0
    assert isinstance(connect_args["ssl"], ssl.SSLContext)
    assert connect_args["ssl"].verify_mode == ssl.CERT_NONE
    assert connect_args["ssl"].check_hostname is False

    vf_url, vf_args = normalize_database_url(
        "postgresql://u:p@ep.neon.tech/db?sslmode=verify-full"
    )
    assert vf_url == "postgresql+asyncpg://u:p@ep.neon.tech/db"
    assert vf_args["statement_cache_size"] == 0
    assert isinstance(vf_args["ssl"], ssl.SSLContext)
    assert vf_args["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert vf_args["ssl"].check_hostname is True
    # Confirm asyncpg accepts our SSLContext even without ~/.postgresql/root.crt
    parsed = cu._parse_connect_arguments(
        dsn=vf_url.replace("postgresql+asyncpg://", "postgresql://"),
        host=None,
        port=None,
        user=None,
        password=None,
        passfile=None,
        database=None,
        command_timeout=None,
        statement_cache_size=vf_args["statement_cache_size"],
        max_cached_statement_lifetime=300,
        max_cacheable_statement_size=15360,
        ssl=vf_args["ssl"],
        direct_tls=False,
        server_settings=None,
        target_session_attrs=None,
        krbsrvname=None,
        gsslib=None,
        service=None,
        servicefile=None,
    )
    assert parsed is not None

    dis_url, dis_args = normalize_database_url(
        "postgresql://postgres:postgres@localhost:5432/jobslash?sslmode=disable"
    )
    assert dis_url == "postgresql+asyncpg://postgres:postgres@localhost:5432/jobslash"
    assert dis_args["statement_cache_size"] == 0
    assert dis_args["ssl"] is False


def test_normalize_database_url_postgres_asyncpg_and_standalone_sslrootcert() -> None:
    import certifi

    from app.db.database import normalize_database_url

    norm_url, connect_args = normalize_database_url(
        "postgres+asyncpg://u:p@ep.neon.tech:5432/db?sslmode=require&channel_binding=require"
    )
    assert norm_url == "postgresql+asyncpg://u:p@ep.neon.tech:5432/db"
    assert connect_args["statement_cache_size"] == 0
    assert isinstance(connect_args["ssl"], ssl.SSLContext)
    assert connect_args["ssl"].verify_mode == ssl.CERT_NONE
    assert connect_args["ssl"].check_hostname is False

    ca_path = certifi.where()
    root_url, root_args = normalize_database_url(
        f"postgresql://u:p@ep.neon.tech:5432/db?sslrootcert={ca_path}"
    )
    assert root_url == "postgresql+asyncpg://u:p@ep.neon.tech:5432/db"
    assert root_args["statement_cache_size"] == 0
    assert isinstance(root_args["ssl"], ssl.SSLContext)
    assert root_args["ssl"].verify_mode == ssl.CERT_REQUIRED
    assert root_args["ssl"].check_hostname is False

    with pytest.raises(FileNotFoundError):
        normalize_database_url(
            "postgresql://u:p@ep.neon.tech:5432/db?sslrootcert=/nonexistent/ca.pem"
        )


def test_get_engine_recreates_on_loop_and_url_change() -> None:
    from app.db.database import dispose_engine, get_engine

    async def _create_and_return_engine(url: str):
        return get_engine(url)

    e1 = asyncio.run(
        _create_and_return_engine(
            "postgresql://postgres:postgres@localhost:5432/jobslash_a?sslmode=disable"
        )
    )
    e2 = asyncio.run(
        _create_and_return_engine(
            "postgresql://postgres:postgres@localhost:5432/jobslash_a?sslmode=disable"
        )
    )
    assert e2 is not e1

    async def _same_loop_test():
        a = get_engine("postgresql://postgres:postgres@localhost:5432/jobslash_a?sslmode=disable")
        b = get_engine("postgresql://postgres:postgres@localhost:5432/jobslash_a?sslmode=disable")
        c = get_engine("postgresql://postgres:postgres@localhost:5432/jobslash_b?sslmode=disable")
        assert a is b
        assert c is not a
        await dispose_engine()

    asyncio.run(_same_loop_test())


def _extract_bound_connect_args(engine) -> dict:
    for cell in engine.sync_engine.pool._creator.__closure__ or ():
        if isinstance(cell.cell_contents, dict) and "statement_cache_size" in cell.cell_contents:
            return cell.cell_contents
    raise AssertionError("Could not locate bound connect_args in engine pool creator closure")


def test_get_engine_recreates_on_sslmode_and_sslrootcert_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import certifi

    from app.db.database import dispose_engine, get_engine, get_session_factory

    ca_path = certifi.where()

    async def _ssl_switch_test() -> None:
        await dispose_engine()
        try:
            e_req = get_engine("postgresql://u:p@host:5432/db?sslmode=require")
            e_dis = get_engine("postgresql://u:p@host:5432/db?sslmode=disable")
            assert e_req is not e_dis

            args_req = _extract_bound_connect_args(e_req)
            args_dis = _extract_bound_connect_args(e_dis)
            assert isinstance(args_req["ssl"], ssl.SSLContext)
            assert args_req["ssl"].verify_mode == ssl.CERT_NONE
            assert args_dis["ssl"] is False

            # Same config returns cached engine; changing verify-ca <-> verify-full or sslrootcert recreates
            assert get_engine("postgresql://u:p@host:5432/db?sslmode=disable") is e_dis

            e_ca = get_engine(f"postgresql://u:p@host:5432/db?sslmode=verify-ca&sslrootcert={ca_path}")
            assert e_ca is not e_dis
            args_ca = _extract_bound_connect_args(e_ca)
            assert isinstance(args_ca["ssl"], ssl.SSLContext)
            assert args_ca["ssl"].verify_mode == ssl.CERT_REQUIRED
            assert args_ca["ssl"].check_hostname is False

            e_full = get_engine(
                f"postgresql://u:p@host:5432/db?sslmode=verify-full&sslrootcert={ca_path}"
            )
            assert e_full is not e_ca
            args_full = _extract_bound_connect_args(e_full)
            assert args_full["ssl"].verify_mode == ssl.CERT_REQUIRED
            assert args_full["ssl"].check_hostname is True

            # Also verify env-var-driven get_engine() / get_session_factory() invalidation
            monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@host:5432/db?sslmode=require")
            sf1 = get_session_factory()
            e_env1 = get_engine()
            assert sf1.kw["bind"] is e_env1
            assert isinstance(_extract_bound_connect_args(e_env1)["ssl"], ssl.SSLContext)

            monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@host:5432/db?sslmode=disable")
            sf2 = get_session_factory()
            e_env2 = get_engine()
            assert e_env2 is not e_env1
            assert sf2.kw["bind"] is e_env2
            assert _extract_bound_connect_args(e_env2)["ssl"] is False
        finally:
            await dispose_engine()

    asyncio.run(_ssl_switch_test())


@pytest.mark.asyncio
async def test_get_engine_whitespace_database_url_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.config import get_settings
    from app.db.database import dispose_engine, get_engine, normalize_database_url

    await dispose_engine()
    try:
        get_settings.cache_clear()
        monkeypatch.setenv("DATABASE_URL", "   ")
        expected_url, _ = normalize_database_url(get_settings().DATABASE_URL)

        e_env_ws = get_engine()
        assert e_env_ws.url.render_as_string(hide_password=False) == expected_url
        assert _extract_bound_connect_args(e_env_ws)["statement_cache_size"] == 0

        e_arg_ws = get_engine("   \t\n  ")
        assert e_arg_ws is e_env_ws
        assert e_arg_ws.url.render_as_string(hide_password=False) == expected_url

        # Whitespace explicit argument still falls back to valid env DATABASE_URL when present
        monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@host:5432/ws_fallback?sslmode=disable")
        e_env_valid = get_engine("   ")
        assert e_env_valid is not e_env_ws
        assert e_env_valid.url.render_as_string(hide_password=False) == (
            "postgresql+asyncpg://u:p@host:5432/ws_fallback"
        )
        assert _extract_bound_connect_args(e_env_valid)["ssl"] is False
    finally:
        await dispose_engine()


@pytest.mark.asyncio
async def test_dispose_engine_clears_globals_before_await_race(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.ext.asyncio import AsyncEngine

    from app.db import database as db_mod

    await db_mod.dispose_engine()
    try:
        sf1 = db_mod.get_session_factory("postgresql://u:p@host:5432/db1?sslmode=disable")
        e_initial = db_mod.get_engine("postgresql://u:p@host:5432/db1?sslmode=disable")
        assert sf1.kw["bind"] is e_initial

        dispose_started = asyncio.Event()
        allow_dispose_finish = asyncio.Event()
        globals_cleared_before_await: dict[str, bool] = {}
        dispose_close_args: list[bool] = []
        original_dispose = AsyncEngine.dispose

        async def _slow_dispose(self: AsyncEngine, close: bool = True) -> None:
            if self is e_initial:
                dispose_close_args.append(close)
                globals_cleared_before_await["engine"] = db_mod._engine is None
                globals_cleared_before_await["connect_key"] = db_mod._engine_connect_key is None
                globals_cleared_before_await["loop"] = db_mod._engine_loop is None
                globals_cleared_before_await["session_factory"] = db_mod._session_factory is None
                globals_cleared_before_await["session_factory_engine"] = (
                    db_mod._session_factory_engine is None
                )
                dispose_started.set()
                await allow_dispose_finish.wait()
            await original_dispose(self, close=close)

        monkeypatch.setattr(AsyncEngine, "dispose", _slow_dispose)

        async def _concurrent_get_engine():
            await dispose_started.wait()
            e_new = db_mod.get_engine("postgresql://u:p@host:5432/db2?sslmode=require")
            allow_dispose_finish.set()
            return e_new

        _, e_during_dispose = await asyncio.gather(
            db_mod.dispose_engine(),
            _concurrent_get_engine(),
        )

        assert dispose_close_args == [True]
        assert globals_cleared_before_await == {
            "engine": True,
            "connect_key": True,
            "loop": True,
            "session_factory": True,
            "session_factory_engine": True,
        }
        assert e_during_dispose is not None
        assert e_during_dispose is not e_initial
        assert db_mod._engine is e_during_dispose
        assert db_mod._engine_connect_key is not None
        assert db_mod.get_engine("postgresql://u:p@host:5432/db2?sslmode=require") is e_during_dispose
    finally:
        await db_mod.dispose_engine()


@pytest.mark.asyncio
async def test_init_db_executes_simple_query_protocol(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import init_db as init_db_mod

    driver_conn = SimpleNamespace(execute=AsyncMock())
    raw_conn = SimpleNamespace(driver_connection=driver_conn, close=lambda: None)
    fake_engine = SimpleNamespace(raw_connection=AsyncMock(return_value=raw_conn))

    monkeypatch.setattr(init_db_mod, "get_engine", lambda _url=None: fake_engine)
    await init_db_mod.init_db()

    fake_engine.raw_connection.assert_awaited_once()
    driver_conn.execute.assert_awaited_once()
    call_args = driver_conn.execute.await_args
    assert len(call_args.args) == 1
    assert "CREATE EXTENSION IF NOT EXISTS vector;" in call_args.args[0]


def test_schema_sql_invariants() -> None:
    schema_path = _BACKEND_DIR / "app" / "db" / "schema.sql"
    sql = schema_path.read_text(encoding="utf-8")

    assert "CREATE EXTENSION IF NOT EXISTS vector;" in sql
    assert "CREATE EXTENSION IF NOT EXISTS pgcrypto;" in sql
    assert re.search(r"GENERATED\s+ALWAYS.*array_to_string", sql, re.IGNORECASE | re.DOTALL) is None

    assert "jobs_search_tsv_trigger" in sql
    assert "BEFORE INSERT OR UPDATE ON jobs" in sql
    assert "'A'" in sql and "'B'" in sql and "'C'" in sql

    for table in (
        "jobs",
        "users",
        "user_preferences",
        "conversations",
        "messages",
        "interaction_events",
        "sync_runs",
    ):
        assert re.search(rf"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+{table}\b", sql)

    # Nullable prefer_remote BOOLEAN (must not have NOT NULL)
    prefer_remote_line = next(
        line
        for line in sql.splitlines()
        if "prefer_remote" in line and not line.lstrip().startswith("--")
    )
    assert "BOOLEAN" in prefer_remote_line
    assert "NOT NULL" not in prefer_remote_line

    # Required action & status columns
    assert "action TEXT NOT NULL CHECK (action IN ('view', 'save', 'dismiss', 'apply_click'))" in sql
    assert "USING hnsw (embedding vector_cosine_ops)" in sql
    assert "USING gin (search_tsv)" in sql
    assert "USING gin (skills)" in sql
    assert (
        "(is_active, is_remote, experience_level, posted_at DESC)\n    WHERE is_active = TRUE"
        in sql
        or "(is_active, is_remote, experience_level, posted_at DESC) WHERE is_active = TRUE"
        in sql
    )


def test_pydantic_schemas_v2() -> None:
    from app.models.schemas import (
        JobCard,
        JobListResponse,
        ScoreBreakdown,
        SearchQuery,
        SearchResponse,
        SyncRunSummary,
    )

    breakdown = ScoreBreakdown(
        dense_rank=1,
        sparse_rank=2,
        rrf_score=0.032,
        rrf_norm=0.97,
        recency_boost=0.9,
        skill_overlap=0.75,
        affinity_boost=0.15,
        final_score=91.2,
        latency_ms=12.4,
    )
    job_id = uuid4()
    card = JobCard(
        id=job_id,
        external_id="bench-001",
        source="benchmark_seed",
        title="Senior Backend Engineer",
        company="FinStack India",
        location="Bengaluru",
        is_remote=False,
        role_type="full_time",
        experience_level="senior",
        salary_min_inr=4200000,
        salary_max_inr=5600000,
        skills=["Python", "FastAPI"],
        matched_skills=["Python"],
        score_breakdown=breakdown,
    )
    assert card.id == job_id

    orm_row = SimpleNamespace(
        id=job_id,
        external_id="bench-001",
        source="benchmark_seed",
        title="Senior Backend Engineer",
        company="FinStack India",
        location="Bengaluru",
        is_remote=False,
        role_type="full_time",
        experience_level="senior",
        salary_min_inr=4200000,
        salary_max_inr=5600000,
        salary_raw="₹42–₹56 LPA",
        skills=["Python", "FastAPI"],
        description="Test description",
        apply_url="https://jobs.jobslash.dev/apply/bench-001",
        posted_at=datetime.now(timezone.utc),
        is_active=True,
        matched_skills=["Python"],
        score_breakdown=breakdown,
    )
    card_from_orm = JobCard.model_validate(orm_row)
    assert card_from_orm.title == "Senior Backend Engineer"

    with pytest.raises(ValidationError):
        JobCard(
            id=uuid4(),
            external_id="bad",
            source="benchmark_seed",
            title="Bad",
            company="Co",
            role_type="part_time",  # type: ignore[arg-type]
        )

    sq = SearchQuery()
    assert sq.limit == 10
    assert sq.search_mode == "hybrid"

    with pytest.raises(ValidationError):
        SearchQuery(limit=0)
    with pytest.raises(ValidationError):
        SearchQuery(search_mode="vector_only")  # type: ignore[arg-type]

    sr = SearchResponse(jobs=[card], total=1, latency_ms=5.0, query="python")
    jlr = JobListResponse(jobs=[card], total=1, latency_ms=4.0)
    sync_sum = SyncRunSummary(status="success", jobs_inserted=10)
    assert sr.total == 1 and jlr.total == 1 and sync_sum.jobs_inserted == 10


def test_job_base_salary_bounds_and_sync_run_status_validation() -> None:
    from app.models.schemas import JobBase, SyncRunSummary

    with pytest.raises(ValidationError, match="salary_max_inr must be >= salary_min_inr"):
        JobBase(
            external_id="bad-sal",
            source="benchmark_seed",
            title="Engineer",
            company="Co",
            salary_min_inr=5_000_000,
            salary_max_inr=1_000_000,
        )

    equal_bounds = JobBase(
        external_id="eq-sal",
        source="benchmark_seed",
        title="Engineer",
        company="Co",
        salary_min_inr=1_500_000,
        salary_max_inr=1_500_000,
    )
    assert equal_bounds.salary_min_inr == 1_500_000
    assert equal_bounds.salary_max_inr == 1_500_000

    for valid_status in ("running", "success", "completed", "partial", "failed"):
        summary = SyncRunSummary(status=valid_status)  # type: ignore[arg-type]
        assert summary.status == valid_status

    with pytest.raises(ValidationError):
        SyncRunSummary(status="bogus")  # type: ignore[arg-type]


def test_embed_text_deterministic() -> None:
    from scripts.seed_benchmark import embed_text_deterministic

    v_empty = embed_text_deterministic("")
    v_punct = embed_text_deterministic("   !@#   ")
    assert len(v_empty) == 768
    assert math.isclose(math.sqrt(sum(x * x for x in v_empty)), 1.0, rel_tol=1e-6)
    assert math.isclose(math.sqrt(sum(x * x for x in v_punct)), 1.0, rel_tol=1e-6)

    q = embed_text_deterministic("python fastapi backend engineer bengaluru")
    match = embed_text_deterministic("Senior Backend Engineer Python FastAPI PostgreSQL Bengaluru")
    other = embed_text_deterministic("Frontend React TypeScript UI Developer Mumbai")
    assert q == embed_text_deterministic("python fastapi backend engineer bengaluru")
    assert len(q) == 768
    assert math.isclose(math.sqrt(sum(x * x for x in q)), 1.0, rel_tol=1e-6)
    assert _cosine(q, match) > _cosine(q, other)


def test_get_benchmark_jobs_diversity_and_schema() -> None:
    from app.models.schemas import JobCard
    from scripts.seed_benchmark import get_benchmark_jobs

    ref = datetime(2026, 11, 21, 9, 0, 0, tzinfo=timezone.utc)
    jobs = get_benchmark_jobs(reference_time=ref)
    assert jobs == get_benchmark_jobs(reference_time=ref)
    assert len(jobs) == 60

    ext_ids = [j["external_id"] for j in jobs]
    assert ext_ids == [f"bench-{i:03d}" for i in range(1, 61)]
    assert all(j["source"] == "benchmark_seed" for j in jobs)

    for j in jobs:
        card = JobCard(id=uuid4(), **j)
        assert card.is_active is True
        assert len(j["embedding"]) == 768
        assert math.isclose(
            math.sqrt(sum(x * x for x in j["embedding"])), 1.0, rel_tol=1e-6
        )
        assert re.fullmatch(r"[0-9a-f]{64}", j["content_hash"]) is not None
        if j["salary_min_inr"] is not None and j["salary_max_inr"] is not None:
            assert j["salary_min_inr"] <= j["salary_max_inr"]
        age_days = (ref - j["posted_at"]).total_seconds() / 86400.0
        assert 0.0 <= age_days <= 45.0

    expected_locations = {
        "Bengaluru",
        "Gurugram",
        "Hyderabad",
        "Pune",
        "Mumbai",
        "Chennai",
        "Noida",
        "Remote (India)",
        "Remote (Worldwide)",
    }
    assert {j["location"] for j in jobs} == expected_locations
    assert {j["experience_level"] for j in jobs} == {"intern", "junior", "mid", "senior"}
    assert {j["role_type"] for j in jobs} == {"internship", "full_time", "contract"}
    assert {j["is_remote"] for j in jobs} == {True, False}

    # Undisclosed salary edge case
    undisclosed = [j for j in jobs if j["salary_min_inr"] is None and j["salary_max_inr"] is None]
    assert len(undisclosed) >= 2

    # Negative-filter cohorts
    web3_jobs = [
        j
        for j in jobs
        if any(k in (j["title"] + " " + j["description"]).lower() for k in ("web3", "crypto", "blockchain"))
    ]
    consulting_jobs = [
        j
        for j in jobs
        if "consulting" in (j["company"] + " " + j["description"]).lower()
    ]
    assert len(web3_jobs) >= 3
    assert len(consulting_jobs) >= 3

    # Impossible-constraint invariants
    assert not any(
        j["role_type"] == "internship"
        and j["salary_max_inr"] is not None
        and j["salary_max_inr"] >= 1_000_000
        for j in jobs
    )
    assert not any(
        j["location"] == "Chennai"
        and j["salary_min_inr"] is not None
        and j["salary_min_inr"] >= 8_000_000
        for j in jobs
    )


class _FakeResult:
    def __init__(self, rows: list[tuple[str, str]] | None = None) -> None:
        self._rows = rows or []

    def fetchall(self) -> list[tuple[str, str]]:
        return list(self._rows)


class _FakeAsyncSession:
    def __init__(self, existing_rows: list[tuple[str, str]] | None = None) -> None:
        self.existing_rows = existing_rows or []
        self.executed: list[tuple[str, dict | None]] = []

    async def execute(self, statement, params=None):
        sql_text = str(statement)
        self.executed.append((sql_text, params))
        if "SELECT external_id, content_hash FROM jobs" in sql_text:
            return _FakeResult(self.existing_rows)
        return _FakeResult()


@pytest.mark.asyncio
async def test_seed_benchmark_idempotent_with_mock_session() -> None:
    from scripts.seed_benchmark import get_benchmark_jobs, seed_benchmark

    session1 = _FakeAsyncSession(existing_rows=[])
    summary1 = await seed_benchmark(session=session1)
    assert summary1 == {"total": 60, "inserted": 60, "updated": 0, "unchanged": 0}

    upsert_calls = [
        (sql, params)
        for sql, params in session1.executed
        if "ON CONFLICT (source, external_id) DO UPDATE" in sql
    ]
    assert len(upsert_calls) == 60
    for sql, params in upsert_calls:
        assert "CAST(:embedding AS vector)" in sql
        assert params is not None
        assert params["embedding"].startswith("[") and params["embedding"].endswith("]")

    existing = [(j["external_id"], j["content_hash"]) for j in get_benchmark_jobs()]
    session2 = _FakeAsyncSession(existing_rows=existing)
    summary2 = await seed_benchmark(session=session2)
    assert summary2 == {"total": 60, "inserted": 0, "updated": 0, "unchanged": 60}

    assert not any(
        "ON CONFLICT (source, external_id) DO UPDATE" in sql
        for sql, _ in session2.executed
    )
    assert any("UPDATE jobs" in sql and "last_seen_at = NOW()" in sql for sql, _ in session2.executed)


def test_repo_files_have_lf_line_endings() -> None:
    targets = [
        _REPO_ROOT / ".gitattributes",
        _REPO_ROOT / ".dockerignore",
        _REPO_ROOT / ".env.example",
        _BACKEND_DIR / "requirements.txt",
        _BACKEND_DIR / "pytest.ini",
    ]
    targets.extend(sorted(_BACKEND_DIR.rglob("*.py")))
    targets.extend(sorted(_BACKEND_DIR.rglob("*.sql")))

    for path in targets:
        if "__pycache__" in path.parts:
            continue
        raw = path.read_bytes()
        assert b"\r\n" not in raw, f"CRLF found in {path}"


def test_requirements_txt_lightweight_and_no_pgvector_pkg() -> None:
    req_path = _BACKEND_DIR / "requirements.txt"
    lines = req_path.read_text(encoding="utf-8").splitlines()
    active_lines = [
        line.split("#", 1)[0].strip()
        for line in lines
        if line.split("#", 1)[0].strip()
    ]
    assert active_lines, "requirements.txt must declare active dependencies"

    pkg_names = [
        re.split(r"[<>=!~;\[\s@]", line, maxsplit=1)[0].strip().lower().replace("_", "-")
        for line in active_lines
    ]

    assert not any(
        "pgvector" in name or "pgvector" in line.lower()
        for name, line in zip(pkg_names, active_lines)
    ), (
        "backend/requirements.txt must not declare the pgvector Python package; "
        "SQL queries use explicit CAST(:vec AS vector)"
    )

    forbidden_ml = ("torch", "tensorflow", "sentence-transformers", "cuda")
    found_ml = [
        line
        for name, line in zip(pkg_names, active_lines)
        if any(bad in name or bad in line.lower() for bad in forbidden_ml)
    ]
    assert not found_ml, f"Heavy ML runtime packages are forbidden in requirements.txt: {found_ml}"


@pytest.mark.skipif(
    os.getenv("RUN_PG_TESTS") != "1",
    reason="Set RUN_PG_TESTS=1 with a running PostgreSQL+pgvector instance",
)
@pytest.mark.asyncio
async def test_live_postgres_init_and_seed() -> None:
    from sqlalchemy import text

    from app.db.database import dispose_engine, get_session_factory
    from app.db.init_db import init_db
    from scripts.seed_benchmark import seed_benchmark

    try:
        await init_db()
        await init_db()

        res1 = await seed_benchmark()
        res2 = await seed_benchmark()
        assert res1["total"] == 60
        assert res2["unchanged"] == 60

        async with get_session_factory()() as session:
            count = (
                await session.execute(
                    text("SELECT COUNT(*) FROM jobs WHERE source = 'benchmark_seed' AND search_tsv IS NOT NULL")
                )
            ).scalar_one()
            assert count == 60
    finally:
        await dispose_engine()
