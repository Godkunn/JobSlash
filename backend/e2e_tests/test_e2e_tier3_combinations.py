"""Tier 3 Opaque-Box Pairwise Cross-Feature Combinatorial E2E Tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from conftest import assert_valid_eval_report, require_module


def _remotive_item(
    job_id: int,
    title: str,
    company: str = "PairwiseLabs",
    salary: str = "$140k - $160k",
    description: str = "<p>Build distributed Python FastAPI services.</p>",
    tags: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": job_id,
        "url": f"https://remotive.com/remote-jobs/software-dev/{job_id}",
        "title": title,
        "company_name": company,
        "category": "Software Development",
        "tags": tags or ["Python", "FastAPI"],
        "job_type": "full_time",
        "publication_date": "2026-11-18T10:00:00",
        "candidate_required_location": "Worldwide",
        "salary": salary,
        "description": description,
    }


def _arbeitnow_item(
    slug: str,
    title: str,
    company: str = "PairwiseEuro",
    description: str = "&lt;p&gt;Go Kubernetes infrastructure&lt;/p&gt;",
) -> dict[str, Any]:
    return {
        "slug": slug,
        "company_name": company,
        "title": title,
        "description": description,
        "remote": True,
        "url": f"https://www.arbeitnow.com/jobs/{slug}",
        "tags": ["Go", "Kubernetes"],
        "job_types": ["full-time"],
        "location": "Remote",
        "created_at": 1795000000,
    }


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_01_ingestion_dedup_into_hybrid_search(
    async_client: httpx.AsyncClient,
    mock_job_feeds: Any,
) -> None:
    """Sync -> SHA-256 dedup -> Hybrid search finds newly ingested niche job with score_breakdown."""
    tag = uuid.uuid4().hex[:8]
    mock_job_feeds.remotive_payload = {
        "jobs": [
            _remotive_item(
                950001,
                title=f"ZigSystems-{tag} Compiler Engineer",
                description="<p>Build low-latency Zig and Rust compilers.</p>",
                tags=["Rust", "Linux"],
            )
        ]
    }
    r1 = await async_client.post("/api/jobs/sync?limit=10")
    assert r1.status_code == 200

    r2 = await async_client.post("/api/jobs/sync?limit=10")
    assert r2.status_code == 200
    assert r2.json()["jobs_inserted"] == 0
    assert r2.json()["embedding_calls_saved"] >= 1

    search = await async_client.get(f"/api/jobs?q=ZigSystems-{tag}&limit=10")
    assert search.status_code == 200
    hits = [j for j in search.json()["jobs"] if f"ZigSystems-{tag}" in j["title"]]
    assert len(hits) == 1
    assert hits[0]["score_breakdown"]["final_score"] > 0


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_02_content_update_reembed_and_rank_shift(
    async_client: httpx.AsyncClient,
    mock_job_feeds: Any,
) -> None:
    """Modifying a job's skills/description triggers re-embedding and shifts search match."""
    tag = uuid.uuid4().hex[:8]
    mock_job_feeds.remotive_payload = {
        "jobs": [
            _remotive_item(
                950011,
                title=f"RankShiftA-{tag} Backend Engineer",
                description="<p>General backend services in Java.</p>",
                tags=["Java"],
            ),
            _remotive_item(
                950012,
                title=f"RankShiftB-{tag} Backend Engineer",
                description="<p>General backend services in Ruby.</p>",
                tags=["Ruby"],
            ),
        ]
    }
    assert (await async_client.post("/api/jobs/sync?limit=10")).status_code == 200

    # Update job A with unique skill token & re-sync
    mock_job_feeds.remotive_payload["jobs"][0]["description"] = (
        f"<p>Specialized QuantumToken-{tag} Rust pgvector search systems.</p>"
    )
    r_upd = await async_client.post("/api/jobs/sync?limit=10")
    assert r_upd.status_code == 200
    assert r_upd.json()["jobs_updated"] == 1
    assert r_upd.json()["embedding_calls_saved"] >= 1

    search = await async_client.get(f"/api/jobs?q=QuantumToken-{tag}&limit=10")
    hits = search.json()["jobs"]
    assert hits and f"RankShiftA-{tag}" in hits[0]["title"]


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_03_soft_expiry_invisibility_and_reactivation(
    async_client: httpx.AsyncClient,
    mock_job_feeds: Any,
) -> None:
    """Soft-expired job vanishes from GET /api/jobs and returns upon feed reappearance."""
    tag = uuid.uuid4().hex[:8]
    keep = _remotive_item(950021, title=f"SoftKeep-{tag} Engineer")
    toggle = _remotive_item(950022, title=f"SoftToggle-{tag} Engineer")

    mock_job_feeds.remotive_payload = {"jobs": [keep, toggle]}
    await async_client.post("/api/jobs/sync?limit=10")
    assert any(
        f"SoftToggle-{tag}" in j["title"]
        for j in (await async_client.get(f"/api/jobs?q=SoftToggle-{tag}&limit=10")).json()["jobs"]
    )

    mock_job_feeds.remotive_payload = {"jobs": [keep]}
    r_exp = await async_client.post("/api/jobs/sync?limit=10")
    assert r_exp.json()["jobs_expired"] >= 1
    assert not any(
        f"SoftToggle-{tag}" in j["title"]
        for j in (await async_client.get(f"/api/jobs?q=SoftToggle-{tag}&limit=10")).json()["jobs"]
    )

    mock_job_feeds.remotive_payload = {"jobs": [keep, toggle]}
    await async_client.post("/api/jobs/sync?limit=10")
    assert any(
        f"SoftToggle-{tag}" in j["title"]
        for j in (await async_client.get(f"/api/jobs?q=SoftToggle-{tag}&limit=10")).json()["jobs"]
    )


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_04_feedback_dismiss_user_isolation_and_save_affinity(
    async_client: httpx.AsyncClient,
) -> None:
    """Dismissal hides job only for acting user_id; saving grants +0.15 affinity to matching jobs."""
    u1, u2 = str(uuid.uuid4()), str(uuid.uuid4())
    jobs = (await async_client.get("/api/jobs?q=Python&limit=10")).json()["jobs"]
    assert len(jobs) >= 2
    j_save, j_dismiss = jobs[0], jobs[1]

    await async_client.post(f"/api/jobs/{j_dismiss['id']}/feedback", json={"user_id": u1, "action": "dismiss"})
    await async_client.post(f"/api/jobs/{j_save['id']}/feedback", json={"user_id": u1, "action": "save"})

    u1_jobs = (await async_client.get(f"/api/jobs?user_id={u1}&q=Python&limit=20")).json()["jobs"]
    u2_jobs = (await async_client.get(f"/api/jobs?user_id={u2}&q=Python&limit=20")).json()["jobs"]

    assert j_dismiss["id"] not in {j["id"] for j in u1_jobs}
    assert j_dismiss["id"] in {j["id"] for j in u2_jobs}
    assert any(abs(j["score_breakdown"]["affinity_boost"] - 0.15) < 1e-4 for j in u1_jobs)


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_05_auto_upsert_preferences_lifecycle_and_system_stats(
    async_client: httpx.AsyncClient,
    fresh_user_id: uuid.UUID,
) -> None:
    """Auto-upserted user increments total_users_count and survives DELETE preferences."""
    uid = str(fresh_user_id)
    stats_before = (await async_client.get("/api/system/stats")).json()

    r_put = await async_client.put(
        f"/api/users/{uid}/preferences",
        json={"skills": ["Python", "Docker"], "prefer_remote": True},
    )
    assert r_put.status_code == 200

    stats_mid = (await async_client.get("/api/system/stats")).json()
    assert stats_mid["total_users_count"] >= stats_before["total_users_count"] + 1

    r_del = await async_client.delete(f"/api/users/{uid}/preferences")
    assert r_del.status_code == 200
    assert r_del.json()["skills"] == []

    stats_after = (await async_client.get("/api/system/stats")).json()
    assert stats_after["total_users_count"] >= stats_mid["total_users_count"]


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_06_benchmark_hybrid_vs_vector_with_negative_exclusions(
    e2e_env: dict[str, Any],
    live_pg_seeded: None,
) -> None:
    """Both hybrid and vector SearchService modes strictly honor negative company/keyword filters."""
    del live_pg_seeded
    search_mod = require_module("app.services.search")
    schemas = require_module("app.models.schemas")
    seed_mod = require_module("scripts.seed_benchmark")

    excluded_co = seed_mod.get_benchmark_jobs()[0]["company"]
    service = search_mod.SearchService()

    for mode in ("hybrid", "vector"):
        params = schemas.SearchQuery(
            query="Python FastAPI backend",
            excluded_companies=[excluded_co],
            excluded_keywords=["crypto", "web3"],
            search_mode=mode,
            limit=20,
        )
        if e2e_env["is_live_pg"]:
            db_mod = require_module("app.db.database")
            async with db_mod.get_session_factory(e2e_env["test_database_url"])() as session:
                res = await service.search(session, params)
        else:
            res = await service.search(None, params)
        assert len(res.jobs) > 0
        for job in res.jobs:
            assert job.company.lower() != excluded_co.lower()
            text = f"{job.title} {job.description or ''}".lower()
            assert "crypto" not in text and "web3" not in text


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_07_partial_source_failure_isolation_and_stats_observability(
    async_client: httpx.AsyncClient,
    mock_job_feeds: Any,
) -> None:
    """Partial sync failure preserves failing source's active jobs and updates /api/system/stats."""
    tag = uuid.uuid4().hex[:8]
    mock_job_feeds.remotive_payload = {
        "jobs": [_remotive_item(950031, title=f"IsolRem-{tag} Engineer")]
    }
    mock_job_feeds.arbeitnow_payload = {
        "data": [_arbeitnow_item(slug=f"isol-arb-{tag}", title=f"IsolArb-{tag} Engineer")]
    }
    assert (await async_client.post("/api/jobs/sync?limit=10")).status_code == 200

    mock_job_feeds.status_overrides["remotive"] = 502
    r_part = await async_client.post("/api/jobs/sync?limit=10")
    assert r_part.status_code == 200
    assert r_part.json()["status"] == "partial"
    assert "remotive" in r_part.json()["sources_failed"]

    stats = (await async_client.get("/api/system/stats")).json()
    assert stats["last_sync"] is not None
    assert stats["last_sync"]["status"] == "partial"
    rem_search = await async_client.get(f"/api/jobs?q=IsolRem-{tag}&limit=10")
    assert any(f"IsolRem-{tag}" in j["title"] for j in rem_search.json()["jobs"])


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_08_saved_preferences_plus_turn_override_in_chat(
    async_client: httpx.AsyncClient,
    fresh_user_id: uuid.UUID,
) -> None:
    """Saved remote + high-salary prefs can be overridden in-turn to Bengaluru onsite without salary lock."""
    uid = str(fresh_user_id)
    await async_client.put(
        f"/api/users/{uid}/preferences",
        json={"prefer_remote": True, "min_salary_inr": 4_000_000, "skills": ["Python"]},
    )

    r = await async_client.post(
        "/api/chat",
        json={
            "user_id": uid,
            "message": "Actually show me onsite Bengaluru Python jobs and ignore salary",
        },
    )
    assert r.status_code == 200
    body = r.json()
    filters = body["trace"]["extracted_filters"]
    assert filters.get("is_remote") is False
    assert "bengaluru" in str(filters.get("location", "")).lower()
    assert not filters.get("min_salary_inr")
    assert len(body["jobs_returned"]) > 0
    assert all(j["is_remote"] is False for j in body["jobs_returned"])


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_09_dismiss_exclusion_and_save_affinity_on_distinct_jobs(
    async_client: httpx.AsyncClient,
    fresh_user_id: uuid.UUID,
) -> None:
    """Dismiss excludes one job for user_id while saving a distinct job grants +0.15 affinity."""
    uid = str(fresh_user_id)
    hits = (await async_client.get(f"/api/jobs?user_id={uid}&q=Python&limit=10")).json()["jobs"]
    assert len(hits) >= 2
    j_dismiss, j_save = hits[0], hits[1]

    r_dis = await async_client.post(
        f"/api/jobs/{j_dismiss['id']}/feedback",
        json={"user_id": uid, "action": "dismiss"},
    )
    assert r_dis.status_code == 200
    mid = (await async_client.get(f"/api/jobs?user_id={uid}&q=Python&limit=60")).json()["jobs"]
    assert j_dismiss["id"] not in {j["id"] for j in mid}

    r_save = await async_client.post(
        f"/api/jobs/{j_save['id']}/feedback",
        json={"user_id": uid, "action": "save"},
    )
    assert r_save.status_code == 200
    after = (await async_client.get(f"/api/jobs?user_id={uid}&q=Python&limit=60")).json()["jobs"]
    after_ids = {j["id"] for j in after}
    assert j_dismiss["id"] not in after_ids
    assert j_save["id"] in after_ids
    assert any(abs(j["score_breakdown"]["affinity_boost"] - 0.15) < 1e-4 for j in after)


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_10_put_delete_preferences_reflected_in_chat_memory_snapshot(
    async_client: httpx.AsyncClient,
    fresh_user_id: uuid.UUID,
) -> None:
    """PUT and DELETE preferences immediately reflect in ChatResponse.memory_snapshot."""
    uid = str(fresh_user_id)
    await async_client.put(
        f"/api/users/{uid}/preferences",
        json={"excluded_companies": ["EvilCo"], "skills": ["Python"]},
    )
    r1 = await async_client.post(
        "/api/chat",
        json={"user_id": uid, "message": "Find backend jobs"},
    )
    assert r1.status_code == 200
    assert "EvilCo" in r1.json()["memory_snapshot"]["excluded_companies"]

    await async_client.delete(f"/api/users/{uid}/preferences")
    r2 = await async_client.post(
        "/api/chat",
        json={"user_id": uid, "message": "Find backend jobs"},
    )
    assert r2.status_code == 200
    assert r2.json()["memory_snapshot"]["excluded_companies"] == []


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_11_evals_run_report_persistence_to_system_stats(
    async_client: httpx.AsyncClient,
    backend_dir: Path,
) -> None:
    """evals.run_evals output persists to latest_report.json and is served verbatim by /api/system/stats."""
    proc = subprocess.run(
        [sys.executable, "-m", "evals.run_evals"],
        cwd=str(backend_dir),
        env={**os.environ, "MOCK_MODE": "true"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    disk_report = json.loads((backend_dir / "evals" / "latest_report.json").read_text(encoding="utf-8"))
    stats = (await async_client.get("/api/system/stats")).json()
    assert stats["eval_report"] == disk_report
    assert_valid_eval_report(
        stats["eval_report"], expected_mode="mock", require_non_degenerate_hybrid=True
    )


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_12_negative_exclusion_persistence_across_chat_turns(
    async_client: httpx.AsyncClient,
    fresh_user_id: uuid.UUID,
) -> None:
    """Negative exclusions expressed in chat persist to user_preferences and filter later turns."""
    uid = str(fresh_user_id)
    r1 = await async_client.post(
        "/api/chat",
        json={"user_id": uid, "message": "Exclude crypto jobs and exclude company FooBar"},
    )
    assert r1.status_code == 200
    cid = r1.json()["conversation_id"]
    snap = r1.json()["memory_snapshot"]
    assert "crypto" in [k.lower() for k in snap["excluded_keywords"]]
    assert "foobar" in [c.lower() for c in snap["excluded_companies"]]

    r2 = await async_client.post(
        "/api/chat",
        json={"user_id": uid, "conversation_id": cid, "message": "Find remote Python jobs"},
    )
    assert r2.status_code == 200
    for job in r2.json()["jobs_returned"]:
        assert job["company"].lower() != "foobar"
        assert "crypto" not in f"{job['title']} {job.get('description', '')}".lower()


@pytest.mark.tier3
@pytest.mark.asyncio(loop_scope="session")
async def test_t3_13_chat_search_to_feedback_to_next_turn_search_exclusion(
    async_client: httpx.AsyncClient,
    fresh_user_id: uuid.UUID,
) -> None:
    """Dismissing a job returned by chat excludes it from subsequent chat search results."""
    uid = str(fresh_user_id)
    r1 = await async_client.post(
        "/api/chat",
        json={"user_id": uid, "message": "Find Python FastAPI jobs"},
    )
    assert r1.status_code == 200
    jobs1 = r1.json()["jobs_returned"]
    assert len(jobs1) >= 2
    dismissed_id = jobs1[0]["id"]

    fb = await async_client.post(
        f"/api/jobs/{dismissed_id}/feedback",
        json={"user_id": uid, "action": "dismiss"},
    )
    assert fb.status_code == 200

    r2 = await async_client.post(
        "/api/chat",
        json={
            "user_id": uid,
            "conversation_id": r1.json()["conversation_id"],
            "message": "Search again for Python FastAPI jobs",
        },
    )
    assert r2.status_code == 200
    assert dismissed_id not in {j["id"] for j in r2.json()["jobs_returned"]}
