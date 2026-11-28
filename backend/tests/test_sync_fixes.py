"""Unit tests for sync workflow pre-check, CLI DB fallback, extended ATS normalizers, and internship inference."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import pytest
import yaml

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_DIR.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.config import Settings  # noqa: E402
from app.db.in_memory import get_in_memory_store, reset_in_memory_store  # noqa: E402
from app.models.schemas import SyncRunSummary  # noqa: E402
from app.services.ingestion import (  # noqa: E402
    IngestionService,
    infer_experience_level,
    infer_role_type,
)
from app.services.llm_client import LLMClient  # noqa: E402
from scripts import sync_now as sync_now_mod  # noqa: E402


def _make_extended_mock_feeds(
    monkeypatch: pytest.MonkeyPatch,
    *,
    remotive_jobs: list[dict[str, Any]] | None = None,
    arbeitnow_jobs: list[dict[str, Any]] | None = None,
    greenhouse_boards: dict[str, list[dict[str, Any]]] | None = None,
    lever_boards: dict[str, list[dict[str, Any]]] | None = None,
    ashby_boards: dict[str, list[dict[str, Any]]] | None = None,
    status_overrides: dict[str, int] | None = None,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "remotive": list(remotive_jobs or []),
        "arbeitnow": list(arbeitnow_jobs or []),
        "greenhouse": {k.lower(): list(v) for k, v in (greenhouse_boards or {}).items()},
        "lever": {k.lower(): list(v) for k, v in (lever_boards or {}).items()},
        "ashby": {k.lower(): list(v) for k, v in (ashby_boards or {}).items()},
        "status_overrides": dict(status_overrides or {}),
        "calls": {},
        "urls": [],
    }
    orig_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        state["urls"].append(url_str)
        parsed = urlparse(url_str)
        host = (parsed.hostname or "").lower()

        if "remotive.com" in host:
            state["calls"]["remotive"] = state["calls"].get("remotive", 0) + 1
            if "remotive" in state["status_overrides"]:
                return httpx.Response(state["status_overrides"]["remotive"], json={"error": "fail"})
            return httpx.Response(200, json={"jobs": state["remotive"]})

        if "arbeitnow.com" in host:
            state["calls"]["arbeitnow"] = state["calls"].get("arbeitnow", 0) + 1
            if "arbeitnow" in state["status_overrides"]:
                return httpx.Response(state["status_overrides"]["arbeitnow"], json={"error": "fail"})
            return httpx.Response(200, json={"data": state["arbeitnow"]})

        if "greenhouse.io" in host:
            parts = [p for p in parsed.path.split("/") if p]
            slug = parts[parts.index("boards") + 1].lower() if "boards" in parts else "unknown"
            key = f"greenhouse:{slug}"
            state["calls"][key] = state["calls"].get(key, 0) + 1
            if key in state["status_overrides"]:
                return httpx.Response(state["status_overrides"][key], json={"error": "fail"})
            return httpx.Response(200, json={"jobs": state["greenhouse"].get(slug, [])})

        if "api.lever.co" in host:
            parts = [p for p in parsed.path.split("/") if p]
            slug = parts[parts.index("postings") + 1].lower() if "postings" in parts else "unknown"
            key = f"lever:{slug}"
            state["calls"][key] = state["calls"].get(key, 0) + 1
            if key in state["status_overrides"]:
                return httpx.Response(state["status_overrides"][key], json={"error": "fail"})
            return httpx.Response(200, json=state["lever"].get(slug, []))

        if "api.ashbyhq.com" in host:
            parts = [p for p in parsed.path.split("/") if p]
            slug = parts[parts.index("job-board") + 1].lower() if "job-board" in parts else "unknown"
            key = f"ashby:{slug}"
            state["calls"][key] = state["calls"].get(key, 0) + 1
            if key in state["status_overrides"]:
                return httpx.Response(state["status_overrides"][key], json={"error": "fail"})
            return httpx.Response(200, json={"jobs": state["ashby"].get(slug, [])})

        return httpx.Response(404, json={"error": "unmocked host"})

    transport = httpx.MockTransport(handler)

    class PatchedAsyncClient(orig_client):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            if kwargs.get("transport") is None:
                kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", PatchedAsyncClient)
    monkeypatch.setattr("app.services.ingestion.AsyncClient", PatchedAsyncClient)
    return state


def test_sync_jobs_workflow_precheck_and_env_contract() -> None:
    wf_path = _REPO_ROOT / ".github" / "workflows" / "sync_jobs.yml"
    raw = wf_path.read_text(encoding="utf-8")
    wf = yaml.safe_load(raw)

    on_block = wf.get("on") or wf.get(True) or {}
    assert "schedule" in on_block
    assert any(item.get("cron") == "0 */6 * * *" for item in on_block["schedule"])
    assert "workflow_dispatch" in on_block

    # Wrong legacy env var names must be absent; canonical Settings names must be present
    assert "LLM_CHAT_MODEL" not in raw
    assert "LLM_EMBEDDING_MODEL" not in raw

    job = wf["jobs"]["sync-job-feeds"]
    job_env = job.get("env", {})
    assert job_env.get("LLM_MODEL") == "${{ secrets.LLM_MODEL }}"
    assert job_env.get("EMBEDDING_MODEL") == "${{ secrets.EMBEDDING_MODEL }}"
    assert job_env.get("DATABASE_URL") == "${{ secrets.DATABASE_URL }}"

    steps = job["steps"]
    check_steps = [s for s in steps if s.get("id") == "check"]
    assert len(check_steps) == 1
    check_run = check_steps[0]["run"]
    assert "DATABASE_URL" in check_run
    assert "configured=false" in check_run
    assert "configured=true" in check_run
    assert "exit 0" in check_run
    assert "LLM_API_KEY" in check_run
    assert "MOCK_MODE=true" in check_run

    sync_steps = [s for s in steps if "sync_now" in str(s.get("run", ""))]
    assert len(sync_steps) == 1
    assert sync_steps[0].get("if") == "steps.check.outputs.configured == 'true'"


def test_internship_role_type_and_experience_level_inference() -> None:
    intern_titles = [
        "Software Engineering Summer Intern",
        "SDE Intern - Backend Systems",
        "SWE Intern (Remote)",
        "Software Developer Co-op",
        "Backend Engineering Coop",
        "2025 Intern - Platform Engineering",
        "2026 Intern - Full Stack",
        "2027 Intern - AI Systems",
        "Python Developer (Paid Stipend)",
    ]
    for title in intern_titles:
        role_type = infer_role_type(title)
        exp = infer_experience_level(title, role_type=role_type)
        assert role_type == "internship", f"Expected internship for {title!r}, got {role_type}"
        assert exp == "intern", f"Expected intern for {title!r}, got {exp}"

    # Description-level stipend/co-op signals should classify non-senior roles as interns
    desc_role = infer_role_type(
        "Backend Developer",
        description="6-month co-op role with a monthly stipend of ₹30,000.",
    )
    desc_exp = infer_experience_level(
        "Backend Developer",
        role_type=desc_role,
        description="6-month co-op role with a monthly stipend of ₹30,000.",
    )
    assert desc_role == "internship"
    assert desc_exp == "intern"

    # Perk stipends on senior roles and substring traps like 'Internal' must NOT become internships
    assert infer_role_type("Senior Python Engineer", "full_time", description="Includes $1500 home office stipend.") == "full_time"
    assert infer_experience_level("Senior Python Engineer", "full_time", description="Includes $1500 home office stipend.") == "senior"
    assert infer_role_type("Internal Tools Engineer", "full_time") == "full_time"
    assert infer_experience_level("Internal Tools Engineer", "full_time") == "mid"


def test_normalize_lever_and_ashby_items() -> None:
    settings = Settings(MOCK_MODE=True, _env_file=None)
    service = IngestionService(settings=settings, llm_client=LLMClient(settings=settings))

    lever_raw = {
        "id": "lev-9001",
        "text": "2026 SWE Intern - Platform",
        "hostedUrl": "https://jobs.lever.co/plaid/lev-9001",
        "workplaceType": "remote",
        "categories": {
            "commitment": "Internship",
            "department": "Engineering",
            "team": "Core Infra",
            "location": "Bengaluru / Remote",
        },
        "descriptionPlain": "Build Python and FastAPI microservices.",
        "lists": [{"text": "Requirements", "content": "<li>PostgreSQL &amp; Docker</li>"}],
        "additionalPlain": "Monthly stipend included.",
        "salaryRange": {"min": 40000, "max": 50000, "currency": "INR", "interval": "per-month"},
        "createdAt": 1730000000000,
    }
    lev_job = service.normalize_lever_item(lever_raw, "Plaid")
    assert lev_job is not None
    assert lev_job["source"] == "lever:plaid"
    assert lev_job["external_id"] == "lev-9001"
    assert lev_job["role_type"] == "internship"
    assert lev_job["experience_level"] == "intern"
    assert lev_job["is_remote"] is True
    assert lev_job["posted_at"].tzinfo == timezone.utc
    assert lev_job["posted_at"].year == 2024
    assert lev_job["salary_min_inr"] == 480_000
    assert lev_job["salary_max_inr"] == 600_000
    assert {"Python", "FastAPI", "PostgreSQL", "Docker"}.issubset(set(lev_job["skills"]))
    assert len(lev_job["content_hash"]) == 64

    ashby_raw = {
        "id": "ash-501",
        "title": "SDE Intern (Summer 2026)",
        "location": "Remote",
        "isRemote": True,
        "department": "Engineering",
        "team": "Sync Engine",
        "employmentType": "Intern",
        "descriptionHtml": "<p>TypeScript, React, and Rust.<script>evil()</script></p>",
        "compensation": {"compensationTierSummary": "$100k - $120k"},
        "applyUrl": "https://jobs.ashbyhq.com/linear/ash-501/application",
        "publishedAt": "2026-11-18T12:00:00.000Z",
        "isListed": True,
    }
    ash_job = service.normalize_ashby_item(ashby_raw, "Linear")
    assert ash_job is not None
    assert ash_job["source"] == "ashby:linear"
    assert ash_job["external_id"] == "ash-501"
    assert ash_job["role_type"] == "internship"
    assert ash_job["experience_level"] == "intern"
    assert ash_job["is_remote"] is True
    assert "<script>" not in ash_job["description"]
    assert "evil()" not in ash_job["description"]
    assert {"TypeScript", "React", "Rust"}.issubset(set(ash_job["skills"]))
    assert ash_job["salary_min_inr"] == 100_000 * 84
    assert len(ash_job["content_hash"]) == 64

    assert service.normalize_ashby_item({**ashby_raw, "isListed": False}, "linear") is None


@pytest.mark.asyncio
async def test_extended_feeds_and_sync_all_sources_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_in_memory_store()
    settings = Settings(MOCK_MODE=True, GREENHOUSE_SLUGS="vercel", _env_file=None)
    service = IngestionService(settings=settings, llm_client=LLMClient(settings=settings))

    state = _make_extended_mock_feeds(
        monkeypatch,
        remotive_jobs=[
            {
                "id": 11,
                "title": "Marketing Intern",
                "company_name": "NonTechCo",
                "category": "Marketing",
                "tags": ["SEO"],
                "job_type": "internship",
                "description": "<p>Social media campaigns.</p>",
                "url": "https://remotive.com/jobs/11",
            },
            {
                "id": 12,
                "title": "2026 Software Engineering Intern",
                "company_name": "RemoteTech",
                "category": "Software Development",
                "tags": ["Python", "FastAPI"],
                "job_type": "internship",
                "description": "<p>Python FastAPI APIs.</p>",
                "url": "https://remotive.com/jobs/12",
            },
        ],
        arbeitnow_jobs=[
            {
                "slug": "arb-intern-1",
                "title": "Backend Co-op Engineer",
                "company_name": "ArbCo",
                "tags": ["Go", "Docker"],
                "job_types": ["internship"],
                "description": "<p>Go microservices.</p>",
                "remote": True,
                "url": "https://www.arbeitnow.com/jobs/arb-intern-1",
                "created_at": 1795000000,
            }
        ],
        greenhouse_boards={
            "vercel": [
                {
                    "id": 100,
                    "title": "Platform Software Engineer",
                    "location": {"name": "Remote"},
                    "absolute_url": "https://boards.greenhouse.io/vercel/jobs/100",
                    "content": "<p>Next.js and TypeScript.</p>",
                }
            ],
            "datadog": [
                {
                    "id": 200,
                    "title": "Summer Intern - Distributed Systems",
                    "location": {"name": "Remote"},
                    "absolute_url": "https://boards.greenhouse.io/datadog/jobs/200",
                    "content": "<p>Rust and Kubernetes.</p>",
                }
            ],
        },
        lever_boards={
            "plaid": [
                {
                    "id": "lev-1",
                    "text": "SWE Intern (Summer 2026)",
                    "hostedUrl": "https://jobs.lever.co/plaid/lev-1",
                    "categories": {"commitment": "Intern", "department": "Engineering", "location": "Remote"},
                    "descriptionPlain": "Python backend engineering.",
                    "createdAt": 1730000000000,
                }
            ]
        },
        ashby_boards={
            "linear": [
                {
                    "id": "ash-1",
                    "title": "Product Engineering Intern",
                    "location": "Remote",
                    "isRemote": True,
                    "department": "Engineering",
                    "employmentType": "Intern",
                    "descriptionPlain": "TypeScript and React.",
                    "applyUrl": "https://jobs.ashbyhq.com/linear/ash-1",
                    "publishedAt": "2026-11-18T10:00:00Z",
                }
            ]
        },
        status_overrides={"lever:palantir": 404},
    )

    # Critical contract: sync_all_sources() MUST only call remotive, arbeitnow, and configured GREENHOUSE_SLUGS
    base_summary = await service.sync_all_sources(session=None, limit=10)
    assert base_summary.status == "success"
    assert set(base_summary.sources_attempted) == {"remotive", "arbeitnow", "greenhouse:vercel"}
    assert not any("lever" in k or "ashby" in k or "datadog" in k for k in state["calls"])

    # Extended live feed fetcher hits Lever, Ashby, extended Greenhouse, Remotive, and Arbeitnow
    live_jobs = await service.fetch_extended_live_feeds(limit=10, include_internships=True)
    sources_seen = {j["source"] for j in live_jobs}
    assert {"remotive", "arbeitnow", "greenhouse:vercel", "greenhouse:datadog", "lever:plaid", "ashby:linear"}.issubset(
        sources_seen
    )
    assert not any("Marketing Intern" in j["title"] for j in live_jobs)

    # include_internships=False filters out internships
    non_intern_jobs = await service.fetch_extended_live_feeds(limit=10, include_internships=False)
    assert all(j["role_type"] != "internship" and j["experience_level"] != "intern" for j in non_intern_jobs)
    assert any(j["title"] == "Platform Software Engineer" for j in non_intern_jobs)

    # sync_extended_sources persists into store and isolates failing 404 board cleanly
    ext_summary = await service.sync_extended_sources(session=None, limit=10)
    assert ext_summary.status == "partial"
    assert "lever:palantir" in ext_summary.sources_failed
    assert "lever:plaid" in ext_summary.sources_succeeded
    assert "ashby:linear" in ext_summary.sources_succeeded
    store = get_in_memory_store()
    assert ("lever:plaid", "lev-1") in store.jobs_by_source_ext
    assert ("ashby:linear", "ash-1") in store.jobs_by_source_ext


@pytest.mark.asyncio
async def test_sync_now_cli_handles_unreachable_db_and_strict_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    help_proc = subprocess.run(
        [sys.executable, "-m", "scripts.sync_now", "--help"],
        cwd=str(_BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0, help_proc.stderr
    assert "--strict-db" in help_proc.stdout
    assert "--limit" in help_proc.stdout
    assert "--init-db" in help_proc.stdout

    # Unit-level check for _cli_main with unreachable DB
    async def _unreachable_probe(_timeout: float = 2.5) -> tuple[bool, str | None]:
        return False, "ConnectionRefusedError: localhost:59999 refused"

    async def _fake_sync_jobs(**_kwargs: Any) -> SyncRunSummary:
        return SyncRunSummary(
            status="success",
            sources_attempted=["remotive"],
            sources_succeeded=["remotive"],
            jobs_fetched=1,
            jobs_inserted=1,
        )

    monkeypatch.setattr(sync_now_mod, "_probe_db", _unreachable_probe)
    monkeypatch.setattr(sync_now_mod, "sync_jobs", _fake_sync_jobs)

    res = await sync_now_mod._cli_main(limit=5, run_init_db=True, strict_db=False)
    assert res["status"] == "success"
    assert res["jobs_inserted"] == 1

    with pytest.raises(RuntimeError, match="unreachable"):
        await sync_now_mod._cli_main(limit=5, run_init_db=False, strict_db=True)

    # Real subprocess checks against an unreachable localhost port
    env = dict(os.environ)
    env["DATABASE_URL"] = "postgresql+asyncpg://postgres:postgres@127.0.0.1:59999/nonexistent"
    env["MOCK_MODE"] = "true"

    strict_proc = subprocess.run(
        [sys.executable, "-m", "scripts.sync_now", "--limit", "1", "--strict-db"],
        cwd=str(_BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert strict_proc.returncode != 0
    assert "unreachable" in strict_proc.stderr.lower()

    # Non-strict CLI subprocess with unreachable localhost DB and offline HTTP mock
    code = "\n".join(
        [
            "import sys, httpx",
            "orig = httpx.AsyncClient",
            "t = httpx.MockTransport(lambda req: httpx.Response(200, json={'jobs': [], 'data': []}))",
            "class C(orig):",
            "    def __init__(self, *a, **kw):",
            "        kw.setdefault('transport', t)",
            "        super().__init__(*a, **kw)",
            "httpx.AsyncClient = C",
            "from scripts import sync_now",
            "sys.argv = ['sync_now', '--limit', '2', '--init-db']",
            "sync_now.main()",
        ]
    )
    graceful_proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(_BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert graceful_proc.returncode == 0, graceful_proc.stderr
    payload = json.loads(graceful_proc.stdout.strip().splitlines()[-1])
    assert payload["status"] == "success"


def test_sync_fix_owned_files_have_lf_line_endings() -> None:
    owned_files = [
        _REPO_ROOT / ".github" / "workflows" / "sync_jobs.yml",
        _BACKEND_DIR / "scripts" / "sync_now.py",
        _BACKEND_DIR / "app" / "services" / "ingestion.py",
        _BACKEND_DIR / "tests" / "test_sync_fixes.py",
    ]
    for path in owned_files:
        raw = path.read_bytes()
        assert b"\r\n" not in raw, f"CRLF line ending found in {path}"
