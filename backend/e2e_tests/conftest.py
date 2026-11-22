"""Shared fixtures, dual-mode configuration, and opaque-box test harnesses for JobSlash E2E tests."""

from __future__ import annotations

import contextlib
import importlib
import math
import os
import sys
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import pytest
import pytest_asyncio

E2E_DIR = Path(__file__).resolve().parent
BACKEND_DIR = E2E_DIR.parent
REPO_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = REPO_ROOT / "frontend"

_REAL_HTTPX_ASYNC_CLIENT = httpx.AsyncClient

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def pytest_configure(config: pytest.Config) -> None:
    """Register E2E tier and environment markers without requiring a nested pytest.ini."""
    markers = [
        "tier1: Tier 1 feature coverage opaque-box E2E tests",
        "tier2: Tier 2 boundary, validation, security, and frontend/OpenAPI E2E tests",
        "tier3: Tier 3 pairwise cross-feature combinatorial E2E tests",
        "tier4: Tier 4 full multi-step real-world user journey E2E tests",
        "harness: Pre-M4/M6 E2E harness integrity and AST verification tests",
        "pg_only: Tests requiring a live PostgreSQL 16 + pgvector database via TEST_DATABASE_URL",
    ]
    for marker in markers:
        config.addinivalue_line("markers", marker)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Auto-skip only @pytest.mark.pg_only tests when TEST_DATABASE_URL is not configured."""
    del config
    if os.environ.get("TEST_DATABASE_URL", "").strip():
        return
    skip_pg = pytest.mark.skip(
        reason="TEST_DATABASE_URL not set; skipping pg_only live PostgreSQL DDL/trigger check"
    )
    for item in items:
        if "pg_only" in item.keywords:
            item.add_marker(skip_pg)


def require_module(module_name: str) -> Any:
    """Lazily import a public backend module or fail explicitly via pytest.fail (never silent skip)."""
    try:
        return importlib.import_module(module_name)
    except (ModuleNotFoundError, ImportError) as exc:
        pytest.fail(
            f"Required module '{module_name}' is not available yet (expected once M1-M6 are implemented): {exc}"
        )


def clear_settings_cache() -> None:
    """Clear app.config.get_settings LRU cache if app.config is available."""
    try:
        app_config = importlib.import_module("app.config")
    except (ModuleNotFoundError, ImportError):
        return
    get_settings = getattr(app_config, "get_settings", None)
    if get_settings is not None and hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def backend_dir() -> Path:
    return BACKEND_DIR


@pytest.fixture(scope="session")
def frontend_dir() -> Path:
    return FRONTEND_DIR


@pytest.fixture(scope="session")
def e2e_env() -> dict[str, Any]:
    """Configure dual-mode E2E environment before any app.main import."""
    test_db_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if test_db_url:
        os.environ["DATABASE_URL"] = test_db_url
    else:
        os.environ["DATABASE_URL"] = (
            "postgresql+asyncpg://postgres:postgres@localhost:5432/jobslash"
        )

    live_llm = os.environ.get("E2E_LIVE_LLM", "").strip() == "1"
    os.environ["MOCK_MODE"] = "false" if live_llm else "true"
    clear_settings_cache()

    return {
        "mock_mode": os.environ["MOCK_MODE"],
        "is_live_pg": bool(test_db_url),
        "test_database_url": test_db_url,
    }


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def live_pg_seeded(e2e_env: dict[str, Any]) -> None:
    """Ensure schema and 60 benchmark jobs are initialized when TEST_DATABASE_URL is set."""
    if not e2e_env["is_live_pg"]:
        return
    init_db_mod = require_module("app.db.init_db")
    seed_mod = require_module("scripts.seed_benchmark")
    await init_db_mod.init_db()
    await seed_mod.seed_benchmark()


@pytest.fixture(scope="session")
def e2e_app(e2e_env: dict[str, Any]) -> Any:
    """Lazily import the FastAPI app after e2e_env configures MOCK_MODE and DATABASE_URL."""
    del e2e_env
    clear_settings_cache()
    main_mod = require_module("app.main")
    app = getattr(main_mod, "app", None)
    if app is None:
        pytest.fail("app.main does not expose a FastAPI 'app' instance")
    return app


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def async_client(
    e2e_app: Any,
    live_pg_seeded: None,
) -> AsyncIterator[httpx.AsyncClient]:
    """Session-scoped ASGI HTTP client entering FastAPI lifespan cleanly."""
    del live_pg_seeded
    lifespan = getattr(e2e_app.router, "lifespan_context", None)
    ctx = lifespan(e2e_app) if lifespan is not None else contextlib.nullcontext()
    async with ctx:
        transport = httpx.ASGITransport(app=e2e_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client


@pytest.fixture
def fresh_user_id() -> uuid.UUID:
    """Provide a unique UUID per test for isolated user preferences, chat, and feedback."""
    return uuid.uuid4()


@dataclass
class FeedController:
    """Configurable wire-level mock feed payloads & failure injection for outbound sync HTTP calls."""

    remotive_payload: dict[str, Any] = field(default_factory=lambda: {"jobs": []})
    arbeitnow_payload: dict[str, Any] = field(default_factory=lambda: {"data": []})
    greenhouse_payloads: dict[str, dict[str, Any]] = field(default_factory=dict)
    status_overrides: dict[str, int] = field(default_factory=dict)
    call_counts: dict[str, int] = field(default_factory=dict)

    def reset_counts(self) -> None:
        self.call_counts.clear()


@pytest.fixture
def mock_job_feeds(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Intercept outbound httpx.AsyncClient calls (transport is None) via httpx.MockTransport.

    Subclasses httpx.AsyncClient so isinstance(..., httpx.AsyncClient) remains True,
    patches app.services.ingestion.AsyncClient if already imported, and preserves ASGITransport.
    """
    controller = FeedController()
    orig_async_client = _REAL_HTTPX_ASYNC_CLIENT

    def handler(request: httpx.Request) -> httpx.Response:
        parsed = urlparse(str(request.url))
        host = (parsed.hostname or "").lower()

        if "remotive.com" in host:
            controller.call_counts["remotive"] = controller.call_counts.get("remotive", 0) + 1
            if "remotive" in controller.status_overrides:
                return httpx.Response(
                    controller.status_overrides["remotive"],
                    json={"error": "simulated remotive failure"},
                )
            return httpx.Response(200, json=controller.remotive_payload)

        if "arbeitnow.com" in host:
            controller.call_counts["arbeitnow"] = controller.call_counts.get("arbeitnow", 0) + 1
            if "arbeitnow" in controller.status_overrides:
                return httpx.Response(
                    controller.status_overrides["arbeitnow"],
                    json={"error": "simulated arbeitnow failure"},
                )
            return httpx.Response(200, json=controller.arbeitnow_payload)

        if "greenhouse.io" in host:
            parts = [p for p in parsed.path.split("/") if p]
            slug = "unknown"
            if "boards" in parts:
                idx = parts.index("boards")
                if idx + 1 < len(parts):
                    slug = parts[idx + 1].lower()
            source_key = f"greenhouse:{slug}"
            controller.call_counts[source_key] = controller.call_counts.get(source_key, 0) + 1
            if source_key in controller.status_overrides:
                return httpx.Response(
                    controller.status_overrides[source_key],
                    json={"error": f"simulated {source_key} failure"},
                )
            if "greenhouse" in controller.status_overrides:
                return httpx.Response(
                    controller.status_overrides["greenhouse"],
                    json={"error": "simulated greenhouse failure"},
                )
            payload = controller.greenhouse_payloads.get(slug, {"jobs": []})
            return httpx.Response(200, json=payload)

        return httpx.Response(404, json={"error": f"Unmocked host: {host}"})

    mock_transport = httpx.MockTransport(handler)

    class WrappedAsyncClient(orig_async_client):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            if kwargs.get("transport") is None:
                kwargs["transport"] = mock_transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", WrappedAsyncClient)
    ingestion_mod = sys.modules.get("app.services.ingestion")
    if ingestion_mod is not None and hasattr(ingestion_mod, "AsyncClient"):
        monkeypatch.setattr(ingestion_mod, "AsyncClient", WrappedAsyncClient)

    try:
        yield controller
    finally:
        ingestion_after = sys.modules.get("app.services.ingestion")
        if (
            ingestion_after is not None
            and getattr(ingestion_after, "AsyncClient", None) is WrappedAsyncClient
        ):
            setattr(ingestion_after, "AsyncClient", orig_async_client)


def make_openai_mock_patch(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[httpx.Request], httpx.Response],
) -> None:
    """Patch openai.AsyncOpenAI (and imported service bindings) using public http_client kwarg."""
    import openai

    orig_async_openai = openai.AsyncOpenAI

    class WrappedAsyncOpenAI(orig_async_openai):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            if kwargs.get("http_client") is None:
                kwargs["http_client"] = httpx.AsyncClient(
                    transport=httpx.MockTransport(handler)
                )
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(openai, "AsyncOpenAI", WrappedAsyncOpenAI)
    for mod_name in ("app.services.llm_client", "app.services.agent"):
        mod = sys.modules.get(mod_name)
        if mod is not None and hasattr(mod, "AsyncOpenAI"):
            monkeypatch.setattr(mod, "AsyncOpenAI", WrappedAsyncOpenAI)


@contextlib.asynccontextmanager
async def fresh_mock_openai_client(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[httpx.Request], httpx.Response],
) -> AsyncIterator[httpx.AsyncClient]:
    """Mount a fresh FastAPI app under MOCK_MODE=false with patched AsyncOpenAI, then restore state."""
    reload_targets = (
        "app.services.llm_client",
        "app.services.agent",
        "app.api.chat",
        "app.main",
    )
    saved_modules: dict[str, Any] = {}
    for name in reload_targets:
        if name in sys.modules:
            saved_modules[name] = sys.modules.pop(name)

    monkeypatch.setenv("MOCK_MODE", "false")
    monkeypatch.setenv("LLM_API_KEY", "dummy-e2e-key")
    clear_settings_cache()
    make_openai_mock_patch(monkeypatch, handler)

    try:
        fresh_main = require_module("app.main")
        fresh_app = getattr(fresh_main, "app", None)
        if fresh_app is None:
            pytest.fail("app.main does not expose a FastAPI 'app' instance")
        lifespan = getattr(fresh_app.router, "lifespan_context", None)
        ctx = lifespan(fresh_app) if lifespan is not None else contextlib.nullcontext()
        async with ctx:
            transport = httpx.ASGITransport(app=fresh_app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                yield client
    finally:
        for name in reload_targets:
            sys.modules.pop(name, None)
        for name, mod in saved_modules.items():
            sys.modules[name] = mod
        monkeypatch.setenv("MOCK_MODE", "true")
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        clear_settings_cache()


def _flatten_numeric_leaves(obj: Any, prefix: str = "") -> list[tuple[str, float]]:
    leaves: list[tuple[str, float]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k).lower()
            path = f"{prefix}.{key_str}" if prefix else key_str
            leaves.extend(_flatten_numeric_leaves(v, path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            leaves.extend(_flatten_numeric_leaves(item, f"{prefix}[{idx}]"))
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool) and math.isfinite(obj):
        leaves.append((prefix, float(obj)))
    return leaves


def assert_valid_eval_report(
    report: dict[str, Any],
    expected_mode: str | None = None,
    require_non_degenerate_hybrid: bool = True,
) -> None:
    """Validate evals/latest_report.json mode and all 5 metric families without rigid key coupling."""
    assert isinstance(report, dict), "eval report must be a JSON object"
    mode = report.get("mode")
    assert mode in ("mock", "live"), f"Unexpected eval report mode: {mode!r}"
    if expected_mode is not None:
        assert mode == expected_mode, f"Expected mode={expected_mode!r}, got {mode!r}"

    leaves = _flatten_numeric_leaves(report)
    assert leaves, "eval report contains no finite numeric metrics"

    filter_vals = [
        val
        for path, val in leaves
        if "filter" in path
        and any(tok in path for tok in ("accur", "extract", "score", "pct"))
    ]
    assert filter_vals and all(v >= 0.0 for v in filter_vals), (
        f"Missing finite filter extraction metric in eval report paths: {[p for p, _ in leaves]}"
    )

    tool_mem_vals = [
        val
        for path, val in leaves
        if ("tool" in path or "memory" in path)
        and "latency" not in path
        and any(tok in path for tok in ("accur", "score", "pct", "tool"))
    ]
    assert tool_mem_vals and all(v >= 0.0 for v in tool_mem_vals), (
        f"Missing finite tool/memory accuracy metric in eval report paths: {[p for p, _ in leaves]}"
    )

    faithfulness_vals = [val for path, val in leaves if "faithful" in path]
    assert faithfulness_vals and all(v >= 0.0 for v in faithfulness_vals), (
        f"Missing finite faithfulness metric in eval report paths: {[p for p, _ in leaves]}"
    )

    p50_vals = [val for path, val in leaves if "p50" in path]
    p95_vals = [val for path, val in leaves if "p95" in path]
    assert p50_vals and all(v >= 0.0 for v in p50_vals), (
        f"Missing finite p50 latency metric in eval report paths: {[p for p, _ in leaves]}"
    )
    assert p95_vals and all(v >= 0.0 for v in p95_vals), (
        f"Missing finite p95 latency metric in eval report paths: {[p for p, _ in leaves]}"
    )

    def _is_pure_vector(path: str) -> bool:
        return any(
            tok in path for tok in ("pure_vector", "purevector", "vector_only", "pure vector", ".vector.")
        ) or path.startswith("vector")

    def _is_hybrid(path: str) -> bool:
        return "hybrid" in path or "rrf" in path

    pv_recall = [val for path, val in leaves if _is_pure_vector(path) and "recall" in path]
    pv_mrr = [val for path, val in leaves if _is_pure_vector(path) and "mrr" in path]
    hyb_recall = [val for path, val in leaves if _is_hybrid(path) and "recall" in path]
    hyb_mrr = [val for path, val in leaves if _is_hybrid(path) and "mrr" in path]

    assert pv_recall and all(0.0 <= v <= 1.0 for v in pv_recall), (
        f"Missing/invalid pure_vector recall@5 in eval report paths: {[p for p, _ in leaves]}"
    )
    assert pv_mrr and all(0.0 <= v <= 1.0 for v in pv_mrr), (
        f"Missing/invalid pure_vector MRR in eval report paths: {[p for p, _ in leaves]}"
    )
    assert hyb_recall and all(0.0 <= v <= 1.0 for v in hyb_recall), (
        f"Missing/invalid hybrid_rrf recall@5 in eval report paths: {[p for p, _ in leaves]}"
    )
    assert hyb_mrr and all(0.0 <= v <= 1.0 for v in hyb_mrr), (
        f"Missing/invalid hybrid_rrf MRR in eval report paths: {[p for p, _ in leaves]}"
    )

    if require_non_degenerate_hybrid:
        assert any(v > 0.0 for v in hyb_recall), (
            f"hybrid_rrf recall@5 must be > 0.0 on benchmark seed, got {hyb_recall}"
        )
        assert any(v > 0.0 for v in hyb_mrr), (
            f"hybrid_rrf MRR must be > 0.0 on benchmark seed, got {hyb_mrr}"
        )
