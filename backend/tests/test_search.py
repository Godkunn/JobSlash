"""Unit and integration tests for Hybrid Search SQL CTE, RRF normalization, and personalisation."""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.config import Settings
from app.db.in_memory import reset_in_memory_store
from app.models.schemas import SearchQuery
from app.services.llm_client import LLMClient
from app.services.search import (
    HYBRID_SEARCH_CTE_SQL,
    MAX_RRF_RAW,
    SearchService,
    extract_non_stopword_tokens,
)


def test_hybrid_search_cte_sql_contract() -> None:
    """Verify HYBRID_SEARCH_CTE_SQL contains all required CTEs, guards, and normalized RRF math."""
    sql_low = HYBRID_SEARCH_CTE_SQL.lower()
    for cte_name in ("filtered_jobs", "dense_ranked", "sparse_ranked", "final_scored"):
        assert cte_name in sql_low, f"Missing CTE '{cte_name}' in HYBRID_SEARCH_CTE_SQL"

    assert "full outer join" in sql_low
    assert "websearch_to_tsquery" in sql_low
    assert "numnode" in sql_low
    assert "2.0 / 61.0" in sql_low
    assert "0.65" in sql_low and "0.20" in sql_low and "0.10" in sql_low and "0.05" in sql_low


@pytest.mark.asyncio
async def test_hybrid_rrf_normalization_and_score_bounds() -> None:
    """Verify rrf_norm = min(rrf_score / (2/61), 1.0) and final_score matches weighted sum."""
    reset_in_memory_store()
    settings = Settings(MOCK_MODE=True, _env_file=None)
    service = SearchService(llm_client=LLMClient(settings=settings), settings=settings)

    res = await service.search(
        None,
        SearchQuery(
            query="Python FastAPI PostgreSQL backend",
            user_skills=["Python", "FastAPI", "PostgreSQL"],
            limit=15,
        ),
    )
    assert len(res.jobs) > 0
    scores = [j.score_breakdown.final_score for j in res.jobs]
    assert scores == sorted(scores, reverse=True)

    for job in res.jobs:
        sb = job.score_breakdown
        assert sb is not None
        expected_rrf = (1.0 / (60.0 + sb.dense_rank) if sb.dense_rank else 0.0) + (
            1.0 / (60.0 + sb.sparse_rank) if sb.sparse_rank else 0.0
        )
        assert math.isclose(sb.rrf_score, expected_rrf, rel_tol=1e-4, abs_tol=1e-4)
        expected_norm = min(sb.rrf_score / MAX_RRF_RAW, 1.0)
        assert math.isclose(sb.rrf_norm, expected_norm, rel_tol=1e-4, abs_tol=1e-4)

        expected_final = min(
            max(
                (
                    sb.rrf_norm * 0.65
                    + sb.recency_boost * 0.20
                    + sb.skill_overlap * 0.10
                    + sb.affinity_boost * 0.05
                )
                * 100.0,
                0.0,
            ),
            100.0,
        )
        assert math.isclose(sb.final_score, expected_final, rel_tol=1e-3, abs_tol=0.1)


@pytest.mark.asyncio
async def test_stopword_and_empty_query_guards() -> None:
    """Empty and stopword-only queries return sparse_rank=None without failing."""
    reset_in_memory_store()
    settings = Settings(MOCK_MODE=True, _env_file=None)
    service = SearchService(llm_client=LLMClient(settings=settings), settings=settings)

    assert extract_non_stopword_tokens("the and of or in to") == []

    for q in ("", "   ", "the and of or in to"):
        res = await service.search(None, SearchQuery(query=q, limit=10))
        assert len(res.jobs) == 10
        assert res.total >= 60
        assert all(j.score_breakdown.sparse_rank is None for j in res.jobs)


@pytest.mark.asyncio
async def test_hard_filters_and_negative_exclusions() -> None:
    """Verify hard filters (remote, role_type, experience_level, salary, exclusions) work strictly."""
    reset_in_memory_store()
    settings = Settings(MOCK_MODE=True, _env_file=None)
    service = SearchService(llm_client=LLMClient(settings=settings), settings=settings)

    res = await service.search(
        None,
        SearchQuery(
            query="Python",
            is_remote=True,
            experience_level="senior",
            min_salary_inr=4_000_000,
            excluded_keywords=["web3", "crypto"],
            excluded_companies=["FinStack India"],
            limit=20,
        ),
    )
    assert len(res.jobs) > 0
    for j in res.jobs:
        assert j.is_remote is True
        assert j.experience_level == "senior"
        effective_sal = j.salary_max_inr if j.salary_max_inr is not None else j.salary_min_inr
        assert effective_sal is not None and effective_sal >= 4_000_000
        assert j.company.lower() != "finstack india"
        text_low = f"{j.title} {j.description or ''}".lower()
        assert "web3" not in text_low and "crypto" not in text_low


@pytest.mark.asyncio
async def test_dismiss_exclusion_and_save_affinity_boost() -> None:
    """Dismissed jobs are excluded per user and saved jobs trigger +0.15 affinity boost."""
    store = reset_in_memory_store()
    settings = Settings(MOCK_MODE=True, _env_file=None)
    service = SearchService(llm_client=LLMClient(settings=settings), settings=settings)

    uid = uuid.uuid4()
    initial = await service.search(None, SearchQuery(query="Python FastAPI", user_id=uid, limit=10))
    assert len(initial.jobs) >= 2
    saved_job = initial.jobs[0]
    dismissed_job = initial.jobs[1]

    now = datetime.now(timezone.utc)
    store.interaction_events.append(
        {"id": uuid.uuid4(), "user_id": uid, "job_id": saved_job.id, "action": "save", "created_at": now}
    )
    store.interaction_events.append(
        {
            "id": uuid.uuid4(),
            "user_id": uid,
            "job_id": dismissed_job.id,
            "action": "dismiss",
            "created_at": now - timedelta(seconds=1),
        }
    )

    after = await service.search(None, SearchQuery(query="Python FastAPI", user_id=uid, limit=20))
    returned_ids = {j.id for j in after.jobs}
    assert dismissed_job.id not in returned_ids
    assert saved_job.id in returned_ids
    assert any(math.isclose(j.score_breakdown.affinity_boost, 0.15, abs_tol=1e-4) for j in after.jobs)
