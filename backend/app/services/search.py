"""Hybrid Search, Ranking & Personalisation Engine (PostgreSQL CTE + In-Memory Offline Mirror)."""

from __future__ import annotations

import math
import re
import time
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.in_memory import get_in_memory_store
from app.models.schemas import (
    JobCard,
    ScoreBreakdown,
    SearchQuery,
    SearchResponse,
)
from app.services.llm_client import LLMClient
from scripts.seed_benchmark import format_vector_literal

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\+\#\.\-]*")

_ENGLISH_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "me",
        "more",
        "most",
        "my",
        "myself",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "ourselves",
        "out",
        "over",
        "own",
        "s",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "t",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "you",
        "your",
        "yours",
        "yourself",
        "yourselves",
    }
)

MAX_RRF_RAW = 2.0 / 61.0

HYBRID_SEARCH_CTE_SQL = """
WITH parsed_query AS (
    SELECT
        CASE
            WHEN TRIM(COALESCE(:query_text, '')) = '' THEN NULL::tsquery
            ELSE websearch_to_tsquery('english', :query_text)
        END AS tsq
),
user_saved AS (
    SELECT
        LOWER(j.company) AS company_lower,
        j.skills AS saved_skills
    FROM interaction_events ie
    JOIN jobs j ON j.id = ie.job_id
    WHERE :user_id IS NOT NULL
      AND ie.user_id = CAST(:user_id AS uuid)
      AND ie.action = 'save'
),
filtered_jobs AS (
    SELECT
        j.id,
        j.external_id,
        j.source,
        j.title,
        j.company,
        j.location,
        j.is_remote,
        j.role_type,
        j.experience_level,
        j.salary_min_inr,
        j.salary_max_inr,
        j.salary_raw,
        j.skills,
        j.description,
        j.apply_url,
        j.posted_at,
        j.is_active,
        j.embedding,
        j.search_tsv
    FROM jobs j
    WHERE j.is_active = TRUE
      AND (:is_remote IS NULL OR j.is_remote = :is_remote)
      AND (:experience_level IS NULL OR j.experience_level = :experience_level)
      AND (:role_type IS NULL OR j.role_type = :role_type)
      AND (
          :min_salary_inr IS NULL
          OR COALESCE(j.salary_max_inr, j.salary_min_inr) >= :min_salary_inr
      )
      AND (
          :location IS NULL
          OR LOWER(j.location) LIKE '%' || LOWER(:location) || '%'
          OR (:allow_remote_location_fallback = TRUE AND j.is_remote = TRUE)
      )
      AND (
          CARDINALITY(CAST(:excluded_companies AS text[])) = 0
          OR LOWER(j.company) <> ALL(CAST(:excluded_companies AS text[]))
      )
      AND NOT EXISTS (
          SELECT 1
          FROM unnest(CAST(:excluded_keywords AS text[])) AS kw
          WHERE LOWER(j.title) LIKE '%' || LOWER(kw) || '%'
             OR LOWER(j.description) LIKE '%' || LOWER(kw) || '%'
      )
      AND (
          :user_id IS NULL
          OR NOT EXISTS (
              SELECT 1
              FROM interaction_events ie_dis
              WHERE ie_dis.user_id = CAST(:user_id AS uuid)
                AND ie_dis.job_id = j.id
                AND ie_dis.action = 'dismiss'
          )
      )
),
filtered_count AS (
    SELECT COUNT(*) AS total_filtered FROM filtered_jobs
),
dense_ranked AS (
    SELECT
        fj.id,
        ROW_NUMBER() OVER (
            ORDER BY fj.embedding <=> CAST(:query_embedding AS vector) ASC,
                     fj.posted_at DESC,
                     fj.external_id ASC
        ) AS dense_rank
    FROM filtered_jobs fj
    WHERE fj.embedding IS NOT NULL
    ORDER BY fj.embedding <=> CAST(:query_embedding AS vector) ASC,
             fj.posted_at DESC,
             fj.external_id ASC
    LIMIT :candidate_limit
),
sparse_ranked AS (
    SELECT
        fj.id,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(fj.search_tsv, pq.tsq) DESC,
                     fj.posted_at DESC,
                     fj.external_id ASC
        ) AS sparse_rank
    FROM filtered_jobs fj
    CROSS JOIN parsed_query pq
    WHERE :search_mode = 'hybrid'
      AND pq.tsq IS NOT NULL
      AND numnode(pq.tsq) > 0
      AND fj.search_tsv @@ pq.tsq
    ORDER BY ts_rank_cd(fj.search_tsv, pq.tsq) DESC,
             fj.posted_at DESC,
             fj.external_id ASC
    LIMIT :candidate_limit
),
merged_ranks AS (
    SELECT
        COALESCE(d.id, s.id) AS job_id,
        d.dense_rank,
        s.sparse_rank,
        (
            COALESCE(1.0 / (60.0 + d.dense_rank), 0.0) +
            COALESCE(1.0 / (60.0 + s.sparse_rank), 0.0)
        ) AS rrf_score
    FROM dense_ranked d
    FULL OUTER JOIN sparse_ranked s ON d.id = s.id
),
final_scored AS (
    SELECT
        fj.id,
        fj.external_id,
        fj.source,
        fj.title,
        fj.company,
        fj.location,
        fj.is_remote,
        fj.role_type,
        fj.experience_level,
        fj.salary_min_inr,
        fj.salary_max_inr,
        fj.salary_raw,
        fj.skills,
        fj.description,
        fj.apply_url,
        fj.posted_at,
        fj.is_active,
        mr.dense_rank,
        mr.sparse_rank,
        mr.rrf_score,
        LEAST(mr.rrf_score / (2.0 / 61.0), 1.0) AS rrf_norm,
        (
            1.0 / (
                1.0 + GREATEST(EXTRACT(EPOCH FROM (NOW() - fj.posted_at)) / 86400.0, 0.0) / 14.0
            )
        ) AS recency_boost,
        CASE
            WHEN CARDINALITY(CAST(:user_skills_lower AS text[])) = 0 THEN 0.0
            ELSE (
                SELECT COUNT(*)::float
                FROM unnest(fj.skills) AS js
                WHERE LOWER(js) = ANY(CAST(:user_skills_lower AS text[]))
            ) / CARDINALITY(CAST(:user_skills_lower AS text[]))::float
        END AS skill_overlap_boost,
        CASE
            WHEN EXISTS (
                SELECT 1
                FROM user_saved us
                WHERE us.company_lower = LOWER(fj.company)
                   OR EXISTS (
                       SELECT 1
                       FROM unnest(us.saved_skills) AS ss
                       JOIN unnest(fj.skills) AS js ON LOWER(ss) = LOWER(js)
                   )
            ) THEN 0.15
            ELSE 0.0
        END AS affinity_boost
    FROM merged_ranks mr
    JOIN filtered_jobs fj ON fj.id = mr.job_id
)
SELECT
    fs.*,
    LEAST(
        GREATEST(
            (
                (fs.rrf_norm * 0.65) +
                (fs.recency_boost * 0.20) +
                (fs.skill_overlap_boost * 0.10) +
                (fs.affinity_boost * 0.05)
            ) * 100.0,
            0.0
        ),
        100.0
    ) AS final_score,
    fc.total_filtered
FROM final_scored fs
CROSS JOIN filtered_count fc
ORDER BY final_score DESC, fs.rrf_score DESC, fs.recency_boost DESC, fs.posted_at DESC
LIMIT :limit
"""


def extract_non_stopword_tokens(query_text: str) -> list[str]:
    """Tokenize query and strip standard English stopwords (mirroring PostgreSQL english dictionary)."""
    raw_tokens = _TOKEN_RE.findall((query_text or "").lower())
    return [tok for tok in raw_tokens if tok not in _ENGLISH_STOPWORDS]


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return dot / (na * nb)


def _parse_location_parts(location_filter: str | None) -> list[str]:
    if not location_filter or not location_filter.strip():
        return []
    raw = re.split(r"\s+or\s+|[,/;|]+", location_filter.strip().lower())
    return [part.strip() for part in raw if part.strip()]


def _job_matches_location(
    job_location: str | None,
    job_is_remote: bool,
    location_filter: str | None,
    is_remote_filter: bool | None,
) -> bool:
    parts = _parse_location_parts(location_filter)
    if not parts:
        return True
    loc_low = (job_location or "").lower()
    for part in parts:
        if part in loc_low:
            return True
        if part == "remote" and job_is_remote and is_remote_filter is not False:
            return True
    return False


def _compute_sparse_score(job: dict[str, Any], query_tokens: list[str]) -> float:
    """Compute weighted lexical score across Title (A=1.0), Company+Skills (B=0.6), Description (C=0.3)."""
    if not query_tokens:
        return 0.0

    title_low = (job.get("title") or "").lower()
    company_low = (job.get("company") or "").lower()
    skills_low = " ".join(job.get("skills") or []).lower()
    desc_low = (job.get("description") or "").lower()

    title_toks = set(_TOKEN_RE.findall(title_low))
    b_toks = set(_TOKEN_RE.findall(f"{company_low} {skills_low}"))
    desc_toks = set(_TOKEN_RE.findall(desc_low))

    score = 0.0
    matched_any = False
    for qt in query_tokens:
        tok_hit = False
        if qt in title_toks or qt in title_low:
            score += 1.0
            tok_hit = True
        if qt in b_toks or qt in company_low or qt in skills_low:
            score += 0.6
            tok_hit = True
        if qt in desc_toks or qt in desc_low:
            score += 0.3
            tok_hit = True
        if tok_hit:
            matched_any = True

    return score if matched_any else 0.0


def search_in_memory(
    jobs: list[dict[str, Any]],
    params: SearchQuery,
    query_embedding: list[float],
    saved_jobs: list[dict[str, Any]] | None = None,
    dismissed_job_ids: set[UUID] | None = None,
    now: datetime | None = None,
    elapsed_ms: float = 0.0,
) -> SearchResponse:
    """Execute the exact CTE hybrid ranking pipeline in memory for offline/CI execution."""
    anchor_now = now or datetime.now(timezone.utc)
    dismissed = dismissed_job_ids or set()
    saved = saved_jobs or []

    excluded_co_lower = {c.strip().lower() for c in params.excluded_companies if c and c.strip()}
    excluded_kw_lower = [k.strip().lower() for k in params.excluded_keywords if k and k.strip()]

    user_skills_clean: list[str] = []
    user_skills_lower_set: set[str] = set()
    for sk in params.user_skills:
        s_clean = sk.strip()
        if s_clean and s_clean.lower() not in user_skills_lower_set:
            user_skills_clean.append(s_clean)
            user_skills_lower_set.add(s_clean.lower())

    saved_companies_lower = {(sj.get("company") or "").lower() for sj in saved if sj.get("company")}
    saved_skills_lower: set[str] = set()
    for sj in saved:
        for sk in sj.get("skills") or []:
            saved_skills_lower.add(sk.lower())

    # 1. Hard Pre-Filtering (filtered_jobs CTE)
    filtered_jobs: list[dict[str, Any]] = []
    for job in jobs:
        if not job.get("is_active", True):
            continue
        jid = job.get("id")
        if jid in dismissed:
            continue
        if params.is_remote is not None and bool(job.get("is_remote")) != params.is_remote:
            continue
        if params.experience_level is not None and job.get("experience_level") != params.experience_level:
            continue
        if params.role_type is not None and job.get("role_type") != params.role_type:
            continue
        if params.min_salary_inr is not None:
            sal_max = job.get("salary_max_inr")
            sal_min = job.get("salary_min_inr")
            effective_sal = sal_max if sal_max is not None else sal_min
            if effective_sal is None or effective_sal < params.min_salary_inr:
                continue
        if not _job_matches_location(
            job.get("location"),
            bool(job.get("is_remote")),
            params.location,
            params.is_remote,
        ):
            continue
        company_low = (job.get("company") or "").strip().lower()
        if excluded_co_lower and company_low in excluded_co_lower:
            continue
        if excluded_kw_lower:
            haystack = f"{job.get('title') or ''} {job.get('description') or ''}".lower()
            if any(kw in haystack for kw in excluded_kw_lower):
                continue
        filtered_jobs.append(job)

    total_filtered = len(filtered_jobs)
    if total_filtered == 0:
        return SearchResponse(
            jobs=[],
            total=0,
            latency_ms=round(elapsed_ms, 3),
            search_mode=params.search_mode,
            query=params.query,
        )

    candidate_limit = max(50, params.limit)

    # 2. Dense Vector Ranking (dense_ranked CTE)
    has_query = bool((params.query or "").strip())
    dense_candidates: list[tuple[float, datetime, str, dict[str, Any]]] = []
    for job in filtered_jobs:
        emb = job.get("embedding") or []
        sim = _cosine_similarity(emb, query_embedding) if has_query else 0.0
        posted = job.get("posted_at") or anchor_now
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=timezone.utc)
        dense_candidates.append((sim, posted, str(job.get("external_id", "")), job))

    dense_candidates.sort(key=lambda item: (-item[0], -item[1].timestamp(), item[2]))
    dense_top = dense_candidates[:candidate_limit]
    dense_rank_map: dict[UUID, int] = {
        item[3]["id"]: idx + 1 for idx, item in enumerate(dense_top)
    }

    # 3. Sparse Full-Text Ranking (sparse_ranked CTE with stopword/empty guard)
    query_tokens = extract_non_stopword_tokens(params.query)
    sparse_rank_map: dict[UUID, int] = {}
    if params.search_mode == "hybrid" and query_tokens:
        sparse_candidates: list[tuple[float, datetime, str, dict[str, Any]]] = []
        for job in filtered_jobs:
            sp_score = _compute_sparse_score(job, query_tokens)
            if sp_score > 0.0:
                posted = job.get("posted_at") or anchor_now
                if posted.tzinfo is None:
                    posted = posted.replace(tzinfo=timezone.utc)
                sparse_candidates.append((sp_score, posted, str(job.get("external_id", "")), job))
        sparse_candidates.sort(key=lambda item: (-item[0], -item[1].timestamp(), item[2]))
        for idx, item in enumerate(sparse_candidates[:candidate_limit]):
            sparse_rank_map[item[3]["id"]] = idx + 1

    # 4. FULL OUTER JOIN + Normalized RRF + Recency + Skill Overlap + Affinity
    merged_ids = set(dense_rank_map.keys()) | set(sparse_rank_map.keys())
    job_by_id = {j["id"]: j for j in filtered_jobs}

    scored_cards: list[tuple[float, float, float, float, JobCard]] = []
    for jid in merged_ids:
        job = job_by_id[jid]
        d_rank = dense_rank_map.get(jid)
        s_rank = sparse_rank_map.get(jid)

        rrf_score = (1.0 / (60.0 + d_rank) if d_rank is not None else 0.0) + (
            1.0 / (60.0 + s_rank) if s_rank is not None else 0.0
        )
        rrf_norm = min(rrf_score / MAX_RRF_RAW, 1.0)

        posted = job.get("posted_at") or anchor_now
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=timezone.utc)
        age_days = max((anchor_now - posted).total_seconds() / 86400.0, 0.0)
        recency_boost = 1.0 / (1.0 + (age_days / 14.0))

        job_skills = list(job.get("skills") or [])
        if user_skills_lower_set:
            matched_skills = [sk for sk in job_skills if sk.lower() in user_skills_lower_set]
            matched_unique_lower = {sk.lower() for sk in matched_skills}
            skill_overlap = min(len(matched_unique_lower) / len(user_skills_lower_set), 1.0)
        else:
            q_tok_set = set(query_tokens)
            matched_skills = [sk for sk in job_skills if sk.lower() in q_tok_set]
            skill_overlap = 0.0

        job_co_lower = (job.get("company") or "").lower()
        job_skills_lower = {sk.lower() for sk in job_skills}
        has_affinity = bool(
            (job_co_lower and job_co_lower in saved_companies_lower)
            or (job_skills_lower & saved_skills_lower)
        )
        affinity_boost = 0.15 if has_affinity else 0.0

        final_score = min(
            max(
                (
                    (rrf_norm * 0.65)
                    + (recency_boost * 0.20)
                    + (skill_overlap * 0.10)
                    + (affinity_boost * 0.05)
                )
                * 100.0,
                0.0,
            ),
            100.0,
        )

        breakdown = ScoreBreakdown(
            dense_rank=d_rank,
            sparse_rank=s_rank,
            rrf_score=round(rrf_score, 6),
            rrf_norm=round(rrf_norm, 6),
            recency_boost=round(recency_boost, 6),
            skill_overlap=round(skill_overlap, 6),
            affinity_boost=round(affinity_boost, 6),
            final_score=round(final_score, 2),
            latency_ms=round(elapsed_ms, 3),
        )
        card = JobCard(
            id=job["id"],
            external_id=job["external_id"],
            source=job["source"],
            title=job["title"],
            company=job["company"],
            location=job.get("location"),
            is_remote=bool(job.get("is_remote", False)),
            role_type=job.get("role_type"),
            experience_level=job.get("experience_level"),
            salary_min_inr=job.get("salary_min_inr"),
            salary_max_inr=job.get("salary_max_inr"),
            salary_raw=job.get("salary_raw"),
            skills=job_skills,
            description=job.get("description"),
            apply_url=job.get("apply_url"),
            posted_at=posted,
            is_active=bool(job.get("is_active", True)),
            matched_skills=matched_skills,
            score_breakdown=breakdown,
        )
        scored_cards.append((final_score, rrf_score, recency_boost, posted.timestamp(), card))

    scored_cards.sort(key=lambda item: (-item[0], -item[1], -item[2], -item[3]))
    top_cards = [item[4] for item in scored_cards[: params.limit]]

    return SearchResponse(
        jobs=top_cards,
        total=total_filtered,
        latency_ms=round(elapsed_ms, 3),
        search_mode=params.search_mode,
        query=params.query,
    )


class SearchService:
    """Hybrid dense + sparse search engine executing CTE SQL on Postgres or In-Memory fallback."""

    def __init__(
        self,
        llm_client: LLMClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client or LLMClient(settings=self.settings)

    async def search(
        self,
        session: AsyncSession | None,
        params: SearchQuery,
    ) -> SearchResponse:
        """Run hybrid or vector search against PostgreSQL CTE or the in-memory store fallback."""
        t0 = time.perf_counter()
        query_text = (params.query or "").strip()
        query_embedding = await self.llm_client.embed_query(query_text)

        if session is not None:
            try:
                pg_res = await self._search_postgres(session, params, query_embedding, t0)
                return pg_res
            except Exception:
                pass

        store = get_in_memory_store()
        saved_jobs: list[dict[str, Any]] = []
        dismissed_ids: set[UUID] = set()
        if params.user_id is not None:
            for ev in store.interaction_events:
                if ev["user_id"] == params.user_id:
                    if ev["action"] == "dismiss":
                        dismissed_ids.add(ev["job_id"])
                    elif ev["action"] == "save":
                        sj = store.jobs.get(ev["job_id"])
                        if sj is not None:
                            saved_jobs.append(sj)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        res = search_in_memory(
            jobs=list(store.jobs.values()),
            params=params,
            query_embedding=query_embedding,
            saved_jobs=saved_jobs,
            dismissed_job_ids=dismissed_ids,
            elapsed_ms=elapsed_ms,
        )
        total_elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
        res.latency_ms = total_elapsed
        for job_card in res.jobs:
            if job_card.score_breakdown is not None:
                job_card.score_breakdown.latency_ms = total_elapsed
        return res

    async def _search_postgres(
        self,
        session: AsyncSession,
        params: SearchQuery,
        query_embedding: list[float],
        t0: float,
    ) -> SearchResponse:
        query_tokens = extract_non_stopword_tokens(params.query)
        effective_query_text = " ".join(query_tokens) if query_tokens else ""

        loc_parts = _parse_location_parts(params.location)
        non_remote_parts = [p for p in loc_parts if p != "remote"]
        primary_location = non_remote_parts[0] if non_remote_parts else (loc_parts[0] if loc_parts else None)
        allow_remote_fallback = bool("remote" in loc_parts and params.is_remote is not False)

        user_skills_lower = list(
            dict.fromkeys(sk.strip().lower() for sk in params.user_skills if sk and sk.strip())
        )
        excluded_co_lower = [
            c.strip().lower() for c in params.excluded_companies if c and c.strip()
        ]
        excluded_kw_lower = [
            k.strip().lower() for k in params.excluded_keywords if k and k.strip()
        ]

        sql_params = {
            "query_text": effective_query_text,
            "query_embedding": format_vector_literal(query_embedding),
            "user_id": str(params.user_id) if params.user_id is not None else None,
            "is_remote": params.is_remote,
            "experience_level": params.experience_level,
            "role_type": params.role_type,
            "min_salary_inr": params.min_salary_inr,
            "location": primary_location,
            "allow_remote_location_fallback": allow_remote_fallback,
            "excluded_companies": excluded_co_lower,
            "excluded_keywords": excluded_kw_lower,
            "user_skills_lower": user_skills_lower,
            "search_mode": params.search_mode,
            "candidate_limit": max(50, params.limit),
            "limit": params.limit,
        }

        result = await session.execute(text(HYBRID_SEARCH_CTE_SQL), sql_params)
        rows = result.mappings().all()
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        if not rows:
            return SearchResponse(
                jobs=[],
                total=0,
                latency_ms=elapsed_ms,
                search_mode=params.search_mode,
                query=params.query,
            )

        user_skills_set = set(user_skills_lower)
        query_tok_set = set(query_tokens)
        total_filtered = int(rows[0].get("total_filtered") or len(rows))
        cards: list[JobCard] = []

        for r in rows:
            job_skills = list(r.get("skills") or [])
            if user_skills_set:
                matched_skills = [sk for sk in job_skills if sk.lower() in user_skills_set]
            else:
                matched_skills = [sk for sk in job_skills if sk.lower() in query_tok_set]

            breakdown = ScoreBreakdown(
                dense_rank=int(r["dense_rank"]) if r.get("dense_rank") is not None else None,
                sparse_rank=int(r["sparse_rank"]) if r.get("sparse_rank") is not None else None,
                rrf_score=round(float(r.get("rrf_score") or 0.0), 6),
                rrf_norm=round(float(r.get("rrf_norm") or 0.0), 6),
                recency_boost=round(float(r.get("recency_boost") or 0.0), 6),
                skill_overlap=round(float(r.get("skill_overlap_boost") or 0.0), 6),
                affinity_boost=round(float(r.get("affinity_boost") or 0.0), 6),
                final_score=round(float(r.get("final_score") or 0.0), 2),
                latency_ms=elapsed_ms,
            )
            cards.append(
                JobCard(
                    id=r["id"],
                    external_id=r["external_id"],
                    source=r["source"],
                    title=r["title"],
                    company=r["company"],
                    location=r.get("location"),
                    is_remote=bool(r.get("is_remote", False)),
                    role_type=r.get("role_type"),
                    experience_level=r.get("experience_level"),
                    salary_min_inr=r.get("salary_min_inr"),
                    salary_max_inr=r.get("salary_max_inr"),
                    salary_raw=r.get("salary_raw"),
                    skills=job_skills,
                    description=r.get("description"),
                    apply_url=r.get("apply_url"),
                    posted_at=r.get("posted_at"),
                    is_active=bool(r.get("is_active", True)),
                    matched_skills=matched_skills,
                    score_breakdown=breakdown,
                )
            )

        return SearchResponse(
            jobs=cards,
            total=total_filtered,
            latency_ms=elapsed_ms,
            search_mode=params.search_mode,
            query=params.query,
        )


__all__ = [
    "HYBRID_SEARCH_CTE_SQL",
    "MAX_RRF_RAW",
    "SearchService",
    "extract_non_stopword_tokens",
    "search_in_memory",
]
