"""Safe multi-platform job hunter, deep-link builder, and application tracker service."""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus, urlencode
from uuid import UUID

import httpx
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.in_memory import InMemoryStore, get_in_memory_store
from app.models.schemas import (
    ApplicationStatus,
    AutoPrepareRequest,
    AutoPrepareResponse,
    ExperienceLevel,
    HunterScanRequest,
    HunterScanResponse,
    HuntPlatformLink,
    JobCard,
    RoleType,
    SearchQuery,
    TrackerCreateRequest,
    TrackerDeleteResponse,
    TrackerItem,
    TrackerListResponse,
    TrackerUpdateRequest,
)
from app.services.ingestion import _UPSERT_SOURCE_JOB_SQL, IngestionService
from app.services.llm_client import LLMClient
from app.services.memory import MemoryService
from app.services.resume_refiner import refine_latex_for_job, strip_pii_from_latex
from app.services.search import SearchService
from scripts.seed_benchmark import build_embedding_text, compute_job_content_hash, format_vector_literal

SAFE_HUNT_NOTICE = (
    "Zero passwords or cookies stored; zero headless LinkedIn login bots. "
    "Live feeds use public zero-auth ATS APIs, and platform hunt links open safely "
    "in your own browser session so your accounts stay protected."
)

_ALL_STATUSES: tuple[ApplicationStatus, ...] = (
    "saved",
    "tailored",
    "applied",
    "interviewing",
    "offer",
)


def _get_tracker_bucket(store: InMemoryStore) -> dict[UUID, dict[str, Any]]:
    """Return process-scoped tracker dictionary attached to the singleton InMemoryStore."""
    bucket = getattr(store, "application_tracker", None)
    if bucket is None:
        bucket = {}
        setattr(store, "application_tracker", bucket)
    return bucket


def _slugify_terms(text_val: str) -> str:
    tokens = [tok for tok in "".join(ch.lower() if ch.isalnum() else " " for ch in text_val).split() if tok]
    return "-".join(tokens[:5]) or "software-engineer"


def build_platform_hunt_links(
    *,
    query: str = "",
    role_type: RoleType | None = "internship",
    experience_level: ExperienceLevel | None = None,
    is_remote: bool | None = None,
    location: str | None = None,
    skills: list[str] | None = None,
) -> list[HuntPlatformLink]:
    """Build safe browser deep-link hunt URLs across 7 platforms with zero bot/credential risk."""
    eff_skills = [s.strip() for s in (skills or []) if s and s.strip()]
    base_terms: list[str] = []
    if query.strip():
        base_terms.append(query.strip())
    for sk in eff_skills[:3]:
        if sk.lower() not in query.lower():
            base_terms.append(sk)

    is_intern = role_type == "internship" or experience_level == "intern"
    if not base_terms:
        base_terms.append("software engineering intern" if is_intern else "software engineer")
    elif is_intern and "intern" not in " ".join(base_terms).lower():
        base_terms.append("intern")

    keywords_str = " ".join(base_terms).strip()
    kw_slug = _slugify_terms(keywords_str)
    loc_clean = (location or "").strip()

    # 1. LinkedIn safe deep-link (f_E=1 internship, f_WT=2 remote)
    li_params: dict[str, str] = {"keywords": keywords_str}
    if is_intern:
        li_params["f_E"] = "1"
    elif experience_level == "junior":
        li_params["f_E"] = "2"
    elif experience_level == "mid":
        li_params["f_E"] = "3"
    elif experience_level == "senior":
        li_params["f_E"] = "4"
    if is_remote is True:
        li_params["f_WT"] = "2"
    elif is_remote is False:
        li_params["f_WT"] = "1"
    if loc_clean:
        li_params["location"] = loc_clean
    elif is_remote is not True:
        li_params["location"] = "India"
    linkedin_url = f"https://www.linkedin.com/jobs/search/?{urlencode(li_params)}"

    # 2. Internshala
    is_base = "internships" if is_intern else "jobs"
    wfh_prefix = "work-from-home-" if is_remote is True else ""
    loc_suffix = f"-in-{_slugify_terms(loc_clean)}" if (loc_clean and is_remote is not True) else ""
    internshala_url = f"https://internshala.com/{is_base}/{wfh_prefix}keywords-{kw_slug}{loc_suffix}/"

    # 3. Wellfound
    wf_params: dict[str, str] = {"query": keywords_str}
    if is_remote is True:
        wf_params["remote"] = "true"
    if is_intern:
        wf_params["role_type"] = "internship"
    if loc_clean:
        wf_params["location"] = loc_clean
    wellfound_url = f"https://wellfound.com/jobs?{urlencode(wf_params)}"

    # 4. Unstop
    unstop_section = "internships" if is_intern else "jobs"
    unstop_params: dict[str, str] = {"searchTerm": keywords_str}
    if is_remote is True:
        unstop_params["workFromHome"] = "true"
    unstop_url = f"https://unstop.com/{unstop_section}?{urlencode(unstop_params)}"

    # 5. Naukri
    naukri_path = f"https://www.naukri.com/{kw_slug}-jobs"
    if loc_clean and is_remote is not True:
        naukri_path += f"-in-{_slugify_terms(loc_clean)}"
    naukri_params: dict[str, str] = {}
    if is_intern or experience_level == "junior":
        naukri_params["experience"] = "0"
    if is_remote is True:
        naukri_params["wfhType"] = "2"
    naukri_url = f"{naukri_path}?{urlencode(naukri_params)}" if naukri_params else naukri_path

    # 6. Indeed India
    indeed_params: dict[str, str] = {"q": keywords_str}
    if loc_clean:
        indeed_params["l"] = loc_clean
    if is_intern:
        indeed_params["sc"] = "0kf:jt(internship);"
    if is_remote is True:
        indeed_params["remotejob"] = "032b3046-06a3-4876-8dfd-474eb5e7ed11"
    indeed_url = f"https://in.indeed.com/jobs?{urlencode(indeed_params)}"

    # 7. YC Work at a Startup
    yc_params: dict[str, str] = {"query": keywords_str, "role": "eng"}
    if is_intern:
        yc_params["jobType"] = "intern"
    if is_remote is True:
        yc_params["remote"] = "true"
    yc_url = f"https://www.workatastartup.com/jobs?{urlencode(yc_params)}"

    return [
        HuntPlatformLink(
            platform="LinkedIn",
            url=linkedin_url,
            description="Filtered LinkedIn search with experience (f_E) and remote (f_WT) parameters.",
            safety_note="Opens in your browser — zero automated LinkedIn login or scraping.",
        ),
        HuntPlatformLink(
            platform="Internshala",
            url=internshala_url,
            description="Targeted Indian internships & fresher roles matching your skills.",
            safety_note="Direct browser search URL; safe one-click review.",
        ),
        HuntPlatformLink(
            platform="Wellfound",
            url=wellfound_url,
            description="Startup engineering roles and early-stage internships.",
            safety_note="Safe browser search deep-link.",
        ),
        HuntPlatformLink(
            platform="Unstop",
            url=unstop_url,
            description="Campus & early-career tech internships and hiring challenges.",
            safety_note="Safe browser search deep-link.",
        ),
        HuntPlatformLink(
            platform="Naukri",
            url=naukri_url,
            description="India tech openings filtered for fresher/entry experience.",
            safety_note="Safe browser search deep-link.",
        ),
        HuntPlatformLink(
            platform="Indeed",
            url=indeed_url,
            description="Aggregated engineering & internship postings by city or remote.",
            safety_note="Safe browser search deep-link.",
        ),
        HuntPlatformLink(
            platform="YC Work at a Startup",
            url=yc_url,
            description="Y Combinator startup engineering internships & full-time roles.",
            safety_note="Safe browser search deep-link; direct YC startup applications.",
        ),
    ]


class JobHunterService:
    """Safe job discovery, batch resume preparation, and application tracker service."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client or LLMClient(settings=self.settings)
        self.memory_service = MemoryService(llm_client=self.llm_client, settings=self.settings)
        self.search_service = SearchService(llm_client=self.llm_client, settings=self.settings)

    async def _ingest_live_feed_items(
        self,
        session: AsyncSession | None,
        items: list[dict[str, Any]],
    ) -> tuple[int, list[str]]:
        """Upsert live feed items into store (and Postgres if available) without expiring existing jobs."""
        store = get_in_memory_store()
        now = datetime.now(timezone.utc)
        to_embed: list[dict[str, Any]] = []
        used_sources: list[str] = []
        seen_sources: set[str] = set()
        valid_count = 0

        for raw in items:
            if not isinstance(raw, dict):
                continue
            ext_id = str(raw.get("external_id") or "").strip()
            source = str(raw.get("source") or "live_extended").strip()
            if not ext_id:
                continue
            valid_count += 1
            if source not in seen_sources:
                seen_sources.add(source)
                used_sources.append(source)

            job = {
                "source": source,
                "external_id": ext_id,
                "title": str(raw.get("title") or "Software Engineer"),
                "company": str(raw.get("company") or "Unknown Company"),
                "location": raw.get("location") or "Remote",
                "is_remote": bool(raw.get("is_remote", False)),
                "role_type": raw.get("role_type") or "full_time",
                "experience_level": raw.get("experience_level") or "mid",
                "salary_min_inr": raw.get("salary_min_inr"),
                "salary_max_inr": raw.get("salary_max_inr"),
                "salary_raw": raw.get("salary_raw"),
                "skills": list(raw.get("skills") or []),
                "description": str(raw.get("description") or ""),
                "apply_url": str(raw.get("apply_url") or ""),
                "posted_at": raw.get("posted_at") or now,
                "is_active": bool(raw.get("is_active", True)),
            }
            job["content_hash"] = str(raw.get("content_hash") or compute_job_content_hash(job))

            jid = store.jobs_by_source_ext.get((source, ext_id))
            existing = store.jobs.get(jid) if jid is not None else None
            if existing is not None and existing.get("content_hash") == job["content_hash"]:
                existing["is_active"] = True
                existing["expired_at"] = None
                existing["last_seen_at"] = now
            else:
                to_embed.append(job)

        if to_embed:
            texts = [build_embedding_text(j) for j in to_embed]
            vectors = await self.llm_client.embed_texts(texts)
            for job, vec in zip(to_embed, vectors):
                src = job["source"]
                ext_id = job["external_id"]
                jid = store.jobs_by_source_ext.get((src, ext_id)) or uuid.uuid5(
                    uuid.NAMESPACE_URL, f"jobslash://{src}/{ext_id}"
                )
                created_at = (
                    store.jobs[jid]["created_at"]
                    if jid in store.jobs and store.jobs[jid].get("created_at")
                    else now
                )
                store.jobs[jid] = {
                    **job,
                    "id": jid,
                    "embedding": list(vec),
                    "last_seen_at": now,
                    "expired_at": None,
                    "created_at": created_at,
                }
                store.jobs_by_source_ext[(src, ext_id)] = jid

                if session is not None:
                    try:
                        await session.execute(
                            _UPSERT_SOURCE_JOB_SQL,
                            {
                                "external_id": ext_id,
                                "source": src,
                                "title": job["title"],
                                "company": job["company"],
                                "location": job["location"],
                                "is_remote": job["is_remote"],
                                "role_type": job["role_type"],
                                "experience_level": job["experience_level"],
                                "salary_min_inr": job["salary_min_inr"],
                                "salary_max_inr": job["salary_max_inr"],
                                "salary_raw": job["salary_raw"],
                                "skills": job["skills"],
                                "description": job["description"],
                                "apply_url": job["apply_url"],
                                "content_hash": job["content_hash"],
                                "embedding": format_vector_literal(vec),
                                "posted_at": job["posted_at"],
                            },
                        )
                    except Exception:
                        try:
                            await session.rollback()
                        except Exception:
                            pass

            if session is not None:
                try:
                    await session.commit()
                except Exception:
                    try:
                        await session.rollback()
                    except Exception:
                        pass

        return valid_count, used_sources

    async def _try_fetch_extended_live(
        self,
        session: AsyncSession | None,
        limit: int,
        include_internships: bool,
    ) -> tuple[int, list[str], str | None]:
        """Attempt zero-auth extended live feed sync via fetch_extended_live_feeds with graceful fallback."""
        ingestion = IngestionService(settings=self.settings, llm_client=self.llm_client)

        fetch_ext = getattr(ingestion, "fetch_extended_live_feeds", None)
        if callable(fetch_ext):
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    raw_res = await asyncio.wait_for(
                        fetch_ext(
                            client,
                            max(10, min(limit, 60)),
                            include_internships=include_internships,
                        ),
                        timeout=12.0,
                    )
                if isinstance(raw_res, list):
                    fetched_count, used_sources = await self._ingest_live_feed_items(session, raw_res)
                    if fetched_count == 0:
                        return 0, [], "Live ATS feeds returned 0 new matches; showing indexed jobs."
                    return fetched_count, used_sources, None
            except Exception as exc:
                return 0, [], f"Live ATS fetch unavailable ({exc}); using indexed jobs."

        sync_ext = getattr(ingestion, "sync_extended_sources", None)
        if callable(sync_ext):
            try:
                summary = await asyncio.wait_for(
                    sync_ext(
                        session=session,
                        limit=max(10, min(limit, 60)),
                        include_internships=include_internships,
                    ),
                    timeout=12.0,
                )
                fetched = int(getattr(summary, "jobs_fetched", 0) or 0)
                succeeded = list(getattr(summary, "sources_succeeded", []) or [])
                err = getattr(summary, "error_summary", None)
                return fetched, succeeded, (str(err) if err and not succeeded else None)
            except Exception as exc:
                return 0, [], f"Live ATS fetch skipped ({exc}); using indexed jobs."

        return 0, [], "Extended live feed connector not active; using indexed jobs."

    async def scan(
        self,
        session: AsyncSession | None,
        request: HunterScanRequest,
        *,
        pre_extracted_skills: list[str] | None = None,
    ) -> HunterScanResponse:
        """Hunt matching active jobs & internships and return safe platform deep links."""
        t0 = time.perf_counter()

        prefs = None
        if request.user_id is not None:
            prefs = await self.memory_service.get_preferences(session, request.user_id)

        resume_skills: list[str] = list(pre_extracted_skills or [])
        if not resume_skills and request.raw_latex and request.raw_latex.strip():
            stripped = strip_pii_from_latex(request.raw_latex)
            resume_skills = stripped.extracted_skills

        eff_skills: list[str] = []
        seen_skills: set[str] = set()
        for src_list in (request.skills, resume_skills, prefs.skills if prefs else []):
            for sk in src_list:
                clean = str(sk).strip()
                if clean and clean.lower() not in seen_skills:
                    seen_skills.add(clean.lower())
                    eff_skills.append(clean)

        eff_location = request.location
        if eff_location is None and prefs and prefs.preferred_locations and request.is_remote is not True:
            eff_location = prefs.preferred_locations[0]

        eff_is_remote = request.is_remote
        if eff_is_remote is None and prefs is not None and prefs.prefer_remote is not None:
            eff_is_remote = prefs.prefer_remote

        eff_exp_level = request.experience_level
        if eff_exp_level is None and request.role_type == "internship":
            eff_exp_level = "intern"
        elif eff_exp_level is None and prefs is not None:
            eff_exp_level = prefs.experience_level

        live_fetched = 0
        live_sources: list[str] = []
        live_fallback: str | None = None
        if request.fetch_live:
            live_fetched, live_sources, live_fallback = await self._try_fetch_extended_live(
                session=session,
                limit=request.limit,
                include_internships=(request.role_type in (None, "internship")),
            )

        query_str = request.query.strip()
        if not query_str and eff_skills:
            query_str = " ".join(eff_skills[:6])
        elif not query_str and request.role_type == "internship":
            query_str = "software engineering intern"

        search_params = SearchQuery(
            query=query_str,
            user_id=request.user_id,
            is_remote=eff_is_remote,
            experience_level=eff_exp_level,
            role_type=request.role_type,
            location=eff_location,
            excluded_companies=list(prefs.excluded_companies) if prefs else [],
            excluded_keywords=list(prefs.excluded_keywords) if prefs else [],
            user_skills=eff_skills,
            limit=request.limit,
            search_mode="hybrid",
        )
        search_res = await self.search_service.search(session, search_params)

        # If implicit preferences (not explicitly specified in scan request) narrowed results to 0,
        # broaden gracefully while keeping explicit request filters strict.
        if search_res.total == 0 and (
            (request.location is None and eff_location is not None)
            or (request.is_remote is None and eff_is_remote is not None)
        ):
            broadened_params = search_params.model_copy(
                update={
                    "location": request.location,
                    "is_remote": request.is_remote,
                }
            )
            search_res = await self.search_service.search(session, broadened_params)
            eff_location = request.location
            eff_is_remote = request.is_remote

        links = build_platform_hunt_links(
            query=request.query,
            role_type=request.role_type,
            experience_level=eff_exp_level,
            is_remote=eff_is_remote,
            location=eff_location,
            skills=eff_skills,
        )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return HunterScanResponse(
            jobs=search_res.jobs,
            total=search_res.total,
            live_jobs_fetched=live_fetched,
            live_sources_used=live_sources,
            live_fallback_reason=live_fallback,
            platform_links=links,
            safety_notice=SAFE_HUNT_NOTICE,
            effective_skills=eff_skills,
            latency_ms=elapsed_ms,
        )

    async def _load_job_card_by_id(
        self,
        session: AsyncSession | None,
        job_id: UUID,
    ) -> JobCard | None:
        if session is not None:
            try:
                res = await session.execute(
                    text(
                        """
                        SELECT
                            id, external_id, source, title, company, location, is_remote,
                            role_type, experience_level, salary_min_inr, salary_max_inr,
                            salary_raw, skills, description, apply_url, posted_at, is_active
                        FROM jobs
                        WHERE id = CAST(:jid AS uuid)
                        """
                    ),
                    {"jid": str(job_id)},
                )
                row = res.mappings().first()
                if row is not None:
                    return JobCard.model_validate(dict(row))
            except Exception:
                try:
                    await session.rollback()
                except Exception:
                    pass

        store = get_in_memory_store()
        raw = store.jobs.get(job_id)
        if raw is None:
            return None
        return JobCard(
            id=raw["id"],
            external_id=raw["external_id"],
            source=raw["source"],
            title=raw["title"],
            company=raw["company"],
            location=raw.get("location"),
            is_remote=bool(raw.get("is_remote", False)),
            role_type=raw.get("role_type"),
            experience_level=raw.get("experience_level"),
            salary_min_inr=raw.get("salary_min_inr"),
            salary_max_inr=raw.get("salary_max_inr"),
            salary_raw=raw.get("salary_raw"),
            skills=list(raw.get("skills") or []),
            description=raw.get("description"),
            apply_url=raw.get("apply_url"),
            posted_at=raw.get("posted_at"),
            is_active=bool(raw.get("is_active", True)),
        )

    async def list_tracker(
        self,
        session: AsyncSession | None,
        user_id: UUID,
    ) -> TrackerListResponse:
        """Auto-upsert user_id and return all tracked applications sorted newest first."""
        await self.memory_service.ensure_user_exists(session, user_id)
        store = get_in_memory_store()
        bucket = _get_tracker_bucket(store)

        user_items = [
            TrackerItem.model_validate(row)
            for row in bucket.values()
            if row.get("user_id") == user_id
        ]
        user_items.sort(key=lambda it: it.updated_at, reverse=True)

        status_counts: dict[str, int] = {st: 0 for st in _ALL_STATUSES}
        for it in user_items:
            status_counts[it.status] = status_counts.get(it.status, 0) + 1

        return TrackerListResponse(
            user_id=user_id,
            items=user_items,
            total=len(user_items),
            status_counts=status_counts,
        )

    async def create_tracker_item(
        self,
        session: AsyncSession | None,
        payload: TrackerCreateRequest,
    ) -> TrackerItem:
        """Create or save an application tracker entry (auto-upserts user_id)."""
        await self.memory_service.ensure_user_exists(session, payload.user_id)
        store = get_in_memory_store()
        bucket = _get_tracker_bucket(store)
        now = datetime.now(timezone.utc)

        # Upsert if same user + job_id already tracked
        existing_id: UUID | None = None
        if payload.job_id is not None:
            for item_id, row in bucket.items():
                if row.get("user_id") == payload.user_id and row.get("job_id") == payload.job_id:
                    existing_id = item_id
                    break

        item_id = existing_id or uuid.uuid4()
        created_at = bucket[existing_id]["created_at"] if existing_id is not None else now

        item = TrackerItem(
            id=item_id,
            user_id=payload.user_id,
            job_id=payload.job_id,
            title=payload.title.strip(),
            company=payload.company.strip(),
            location=payload.location,
            is_remote=payload.is_remote,
            role_type=payload.role_type,
            source=payload.source,
            apply_url=payload.apply_url,
            status=payload.status,
            match_score_before=payload.match_score_before,
            match_score_after=payload.match_score_after,
            matched_keywords=list(payload.matched_keywords),
            missing_keywords=list(payload.missing_keywords),
            tailored_latex=payload.tailored_latex,
            restored_latex=payload.restored_latex,
            cover_note=payload.cover_note,
            screening_answers=list(payload.screening_answers),
            notes=payload.notes,
            created_at=created_at,
            updated_at=now,
        )
        bucket[item_id] = item.model_dump()
        return item

    async def update_tracker_item(
        self,
        session: AsyncSession | None,
        item_id: UUID,
        payload: TrackerUpdateRequest,
    ) -> TrackerItem:
        """Partially update an application tracker entry (status, notes, LaTeX, cover note)."""
        store = get_in_memory_store()
        bucket = _get_tracker_bucket(store)
        existing = bucket.get(item_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Tracker item not found")
        if payload.user_id is not None and existing.get("user_id") != payload.user_id:
            raise HTTPException(status_code=404, detail="Tracker item not found for user")

        await self.memory_service.ensure_user_exists(session, existing["user_id"])
        fields_set = payload.model_fields_set
        data = dict(existing)

        if "status" in fields_set and payload.status is not None:
            data["status"] = payload.status
        if "notes" in fields_set and payload.notes is not None:
            data["notes"] = payload.notes
        if "tailored_latex" in fields_set and payload.tailored_latex is not None:
            data["tailored_latex"] = payload.tailored_latex
        if "cover_note" in fields_set and payload.cover_note is not None:
            data["cover_note"] = payload.cover_note

        data["updated_at"] = datetime.now(timezone.utc)
        updated = TrackerItem.model_validate(data)
        bucket[item_id] = updated.model_dump()
        return updated

    async def delete_tracker_item(
        self,
        item_id: UUID,
        user_id: UUID | None = None,
    ) -> TrackerDeleteResponse:
        """Delete an application tracker entry by UUID."""
        store = get_in_memory_store()
        bucket = _get_tracker_bucket(store)
        existing = bucket.get(item_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Tracker item not found")
        if user_id is not None and existing.get("user_id") != user_id:
            raise HTTPException(status_code=404, detail="Tracker item not found for user")

        del bucket[item_id]
        return TrackerDeleteResponse(status="deleted", id=item_id)

    async def auto_prepare(
        self,
        session: AsyncSession | None,
        request: AutoPrepareRequest,
    ) -> AutoPrepareResponse:
        """Batch-tailor sanitized LaTeX + cover note for top N matching jobs and save as 'tailored'."""
        await self.memory_service.ensure_user_exists(session, request.user_id)
        stripped = strip_pii_from_latex(request.raw_latex)

        target_jobs: list[JobCard] = []
        if request.job_ids:
            for jid in request.job_ids[: request.top_n]:
                card = await self._load_job_card_by_id(session, jid)
                if card is not None:
                    target_jobs.append(card)
        else:
            scan_res = await self.scan(
                session,
                HunterScanRequest(
                    user_id=request.user_id,
                    query=request.query,
                    role_type=request.role_type,
                    experience_level=request.experience_level,
                    is_remote=request.is_remote,
                    location=request.location,
                    skills=request.skills,
                    fetch_live=request.fetch_live,
                    limit=request.top_n,
                ),
                pre_extracted_skills=stripped.extracted_skills,
            )
            target_jobs = scan_res.jobs[: request.top_n]

        prepared_items: list[TrackerItem] = []
        for job in target_jobs:
            refined = await refine_latex_for_job(
                request.raw_latex,
                session=session,
                job_id=job.id,
                job_title=job.title,
                company=job.company,
                job_description=job.description,
                job_skills=job.skills,
                llm_client=self.llm_client,
                settings=self.settings,
                pre_stripped=stripped,
            )
            item = await self.create_tracker_item(
                session,
                TrackerCreateRequest(
                    user_id=request.user_id,
                    job_id=job.id,
                    title=job.title,
                    company=job.company,
                    location=job.location,
                    is_remote=job.is_remote,
                    role_type=job.role_type,
                    source=job.source,
                    apply_url=job.apply_url,
                    status="tailored",
                    match_score_before=refined.match_score_before,
                    match_score_after=refined.match_score_after,
                    matched_keywords=refined.matched_keywords,
                    missing_keywords=refined.missing_keywords,
                    tailored_latex=refined.tailored_latex,
                    restored_latex=refined.restored_latex,
                    cover_note=refined.cover_note,
                    screening_answers=refined.screening_answers,
                    notes=(
                        f"Auto-prepared ATS upgrade: "
                        f"{refined.match_score_before:.1f}% -> {refined.match_score_after:.1f}%"
                    ),
                ),
            )
            prepared_items.append(item)

        return AutoPrepareResponse(
            prepared_count=len(prepared_items),
            items=prepared_items,
            stripped_items=stripped.stripped_items,
            safety_notice=SAFE_HUNT_NOTICE,
        )


__all__ = [
    "SAFE_HUNT_NOTICE",
    "JobHunterService",
    "build_platform_hunt_links",
]
