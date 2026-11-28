"""FastAPI routes for Privacy-First LaTeX Resume Studio (/api/resume/*)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schemas import (
    ResumeRefineRequest,
    ResumeRefineResponse,
    SampleResumeResponse,
    StripPiiRequest,
    StripPiiResponse,
    UserPreferencesUpdate,
)
from app.services.memory import MemoryService, get_optional_db
from app.services.resume_refiner import (
    SAMPLE_LATEX_RESUME,
    refine_latex_for_job,
    strip_pii_from_latex,
)

router = APIRouter(prefix="/api/resume", tags=["resume"])


@router.get("/sample", response_model=SampleResumeResponse)
async def get_sample_latex_resume() -> SampleResumeResponse:
    """Return a synthetic Indian CS/Backend Intern LaTeX resume to test PII stripping & tailoring."""
    return SampleResumeResponse(
        sample_latex=SAMPLE_LATEX_RESUME,
        note=(
            "Synthetic demo LaTeX resume with fake header PII (example.com, +91-98765-01234) "
            "and an inline project GitHub URL so you can preview local stripping before pasting your own."
        ),
    )


@router.post("/strip-pii", response_model=StripPiiResponse)
async def preview_strip_pii(payload: StripPiiRequest) -> StripPiiResponse:
    """Preview local PII/header stripping vs anonymized LaTeX body without any LLM call."""
    return strip_pii_from_latex(payload.raw_latex)


@router.post("/refine", response_model=ResumeRefineResponse)
async def refine_resume(
    payload: ResumeRefineRequest,
    session: AsyncSession | None = Depends(get_optional_db),
) -> ResumeRefineResponse:
    """Strip PII locally first, then upgrade LaTeX Summary/Skills/bullets for the target JD."""
    result = await refine_latex_for_job(
        payload.raw_latex,
        session=session,
        job_id=payload.job_id,
        job_title=payload.job_title,
        company=payload.company,
        job_description=payload.job_description,
        job_skills=payload.job_skills,
    )

    if payload.user_id is not None and payload.sync_skills_to_memory and result.extracted_skills:
        memory = MemoryService()
        prefs = await memory.get_preferences(session, payload.user_id)
        merged_skills = list(prefs.skills)
        seen = {s.lower() for s in merged_skills}
        for sk in result.extracted_skills:
            if sk.lower() not in seen:
                seen.add(sk.lower())
                merged_skills.append(sk)
        await memory.update_preferences(
            session,
            payload.user_id,
            UserPreferencesUpdate(
                skills=merged_skills,
                experience_level=prefs.experience_level or result.experience_level,
            ),
        )

    return result
