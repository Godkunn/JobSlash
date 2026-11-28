"""Tests for Privacy-First LaTeX Resume Refiner, Safe Job Hunter, and Application Tracker."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.config import Settings, get_settings  # noqa: E402
from app.db.in_memory import get_in_memory_store, reset_in_memory_store  # noqa: E402
from app.main import app  # noqa: E402
from app.services.llm_client import LLMClient  # noqa: E402
from app.services.resume_refiner import (  # noqa: E402
    SAMPLE_LATEX_RESUME,
    refine_latex_for_job,
    strip_pii_from_latex,
)


def test_strip_pii_header_and_body_links_and_preserves_dates() -> None:
    raw = r"""\documentclass[11pt]{article}
\usepackage[hidelinks]{hyperref}
\begin{document}
\begin{center}
    \textbf{\Huge Priya Nair} \\
    Mumbai, India $|$ +91 98201 44556 $|$
    \href{mailto:priya.nair.real@gmail.com}{priya.nair.real@gmail.com} $|$
    \href{https://linkedin.com/in/priya-nair-dev}{linkedin.com/in/priya-nair-dev} $|$
    \href{https://github.com/priya-nair-dev}{github.com/priya-nair-dev}
\end{center}

\section*{Summary}
Backend CS student building FastAPI services. Contact backup: \href{mailto:backup.priya@college.edu}{\underline{backup.priya@college.edu}} or \href{tel:+919820144556}{+91-98201-44556}.

\section{Education}
\textbf{IIT Bombay} \hfill 2022 -- 2026 \\
B.Tech Computer Science (Senior Secondary: 96\%)

\section{Technical Skills}
Python, FastAPI, PostgreSQL, Docker, Git

\section{Projects}
\textbf{QueryLens} $|$ \href{https://github.com/priya-nair-dev/querylens}{\textbf{Repo}} $|$ Live at https://priya-portfolio.vercel.app
\begin{itemize}
    \item Built REST APIs with FastAPI and PostgreSQL; handled 10,000 requests/day.
    \item Reach out at priya.inline@proton.me or (415) 555-0192.
\end{itemize}
\end{document}
Trailing notes outside document should be ignored.
"""
    res = strip_pii_from_latex(raw)

    # Header PII must be stripped from sanitized_latex and saved in preserved_header
    assert "Priya Nair" in res.preserved_header
    assert "Priya Nair" not in res.sanitized_latex
    assert "priya.nair.real@gmail.com" not in res.sanitized_latex
    assert "98201" not in res.sanitized_latex
    assert "backup.priya@college.edu" not in res.sanitized_latex
    assert "priya.inline@proton.me" not in res.sanitized_latex
    assert "415" not in res.sanitized_latex
    assert "priya-nair-dev" not in res.sanitized_latex
    assert "priya-portfolio.vercel.app" not in res.sanitized_latex
    assert "Trailing notes outside document" not in res.sanitized_latex

    # Body redaction tokens & preserved resume dates/metrics
    assert "[REDACTED_EMAIL]" in res.sanitized_latex
    assert "[REDACTED_PHONE]" in res.sanitized_latex
    assert "[REDACTED_URL]" in res.sanitized_latex
    assert "2022 -- 2026" in res.sanitized_latex
    assert "10,000" in res.sanitized_latex
    assert res.sanitized_latex.rstrip().endswith(r"\end{document}")

    assert res.stripped_items["header_lines"] >= 4
    assert res.stripped_items["emails"] >= 3
    assert res.stripped_items["phones"] >= 3
    assert res.stripped_items["linkedin"] >= 1
    assert res.stripped_items["github"] >= 2
    assert res.stripped_items["urls"] >= 3

    assert "Python" in res.extracted_skills
    assert "FastAPI" in res.extracted_skills
    assert "PostgreSQL" in res.extracted_skills
    assert res.experience_level == "intern"


@pytest.mark.asyncio
async def test_refine_never_sends_pii_to_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_prompts: list[str] = []

    class FakeLLMClient(LLMClient):
        @property
        def is_mock(self) -> bool:
            return False

        async def chat_completion(
            self,
            messages: list[dict[str, Any]],
            tools: list[dict[str, Any]] | None = None,
            temperature: float = 0.1,
            response_format: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            del tools, temperature, response_format
            captured_prompts.append(json.dumps(messages))
            return {
                "role": "assistant",
                "content": json.dumps(
                    {
                        "tailored_latex": (
                            "\\section{Summary}\n"
                            "Backend engineering student skilled in Python, FastAPI, PostgreSQL, Redis, and Docker.\n\n"
                            "\\section{Technical Skills}\n"
                            "Python, FastAPI, PostgreSQL, Redis, Docker, REST APIs\n"
                            "\\end{document}\n"
                        ),
                        "cover_note": "Excited to contribute to Backend Intern role.",
                        "screening_answers": [
                            {"question": "Why this role?", "answer": "Strong Python & FastAPI alignment."}
                        ],
                        "changes_summary": ["Aligned Summary and Technical Skills with Redis and REST APIs."],
                    }
                ),
                "tool_calls": [],
            }

    settings = Settings(MOCK_MODE=False, LLM_API_KEY="dummy-test-key", _env_file=None)
    fake_client = FakeLLMClient(settings=settings)

    res = await refine_latex_for_job(
        SAMPLE_LATEX_RESUME,
        job_title="Backend Engineering Intern",
        company="FinStack India",
        job_description="Build Python FastAPI microservices with PostgreSQL, Redis, and Docker.",
        job_skills=["Python", "FastAPI", "PostgreSQL", "Redis", "Docker"],
        llm_client=fake_client,
        settings=settings,
    )

    assert len(captured_prompts) == 1
    outbound = captured_prompts[0]
    for pii_tok in (
        "Aarav Verma",
        "aarav.verma.demo@example.com",
        "98765-01234",
        "linkedin.com/in/aarav-verma-demo",
        "github.com/aarav-verma-demo",
    ):
        assert pii_tok not in outbound, f"PII leaked to LLM payload: {pii_tok}"
        assert pii_tok not in res.tailored_latex

    assert "Aarav Verma" in res.restored_latex
    assert "aarav.verma.demo@example.com" in res.restored_latex
    assert res.mode == "live"
    assert res.match_score_after >= res.match_score_before
    assert "Redis" in res.matched_keywords


@pytest.mark.asyncio
async def test_resume_endpoints_sample_strip_and_refine_mock_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_in_memory_store()
    monkeypatch.setenv("MOCK_MODE", "true")
    get_settings.cache_clear()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        r_sample = await client.get("/api/resume/sample")
        assert r_sample.status_code == 200
        sample_data = r_sample.json()
        assert "Aarav Verma" in sample_data["sample_latex"]
        assert "\\section{Summary}" in sample_data["sample_latex"]

        r_strip = await client.post(
            "/api/resume/strip-pii",
            json={"raw_latex": sample_data["sample_latex"]},
        )
        assert r_strip.status_code == 200
        strip_data = r_strip.json()
        assert "Aarav Verma" not in strip_data["sanitized_latex"]
        assert "aarav.verma.demo@example.com" not in strip_data["sanitized_latex"]
        assert "Aarav Verma" in strip_data["preserved_header"]
        assert "Python" in strip_data["extracted_skills"]

        uid = str(uuid4())
        r_refine = await client.post(
            "/api/resume/refine",
            json={
                "raw_latex": sample_data["sample_latex"],
                "job_title": "AI Backend Engineering Intern",
                "company": "VectorCraft AI",
                "job_description": "Build RAG pipelines with Python, FastAPI, pgvector, Redis, and Kubernetes.",
                "job_skills": ["Python", "FastAPI", "pgvector", "Redis", "Kubernetes"],
                "user_id": uid,
                "sync_skills_to_memory": True,
            },
        )
        assert r_refine.status_code == 200
        ref_data = r_refine.json()
        assert ref_data["mode"] == "mock"
        assert ref_data["match_score_after"] > ref_data["match_score_before"]
        assert "Aarav Verma" not in ref_data["tailored_latex"]
        assert "Aarav Verma" in ref_data["restored_latex"]
        assert ref_data["tailored_latex"].rstrip().endswith("\\end{document}")
        assert ref_data["cover_note"]
        assert len(ref_data["screening_answers"]) >= 2
        assert any(k in ref_data["matched_keywords"] for k in ("pgvector", "Redis", "Kubernetes"))

        # Verify sync_skills_to_memory persisted skills for user_id
        r_prefs = await client.get(f"/api/users/{uid}/preferences")
        assert r_prefs.status_code == 200
        assert "Python" in r_prefs.json()["skills"]


@pytest.mark.asyncio
async def test_hunter_scan_safe_platform_links_and_live_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_in_memory_store()
    monkeypatch.setenv("MOCK_MODE", "true")
    get_settings.cache_clear()

    from app.services.ingestion import IngestionService

    async def offline_fetch_extended(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        del args, kwargs
        raise httpx.ConnectError("simulated offline network")

    monkeypatch.setattr(IngestionService, "fetch_extended_live_feeds", offline_fetch_extended)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        r_scan = await client.post(
            "/api/hunter/scan",
            json={
                "user_id": str(uuid4()),
                "query": "python backend",
                "role_type": "internship",
                "is_remote": True,
                "skills": ["Python", "FastAPI"],
                "raw_latex": SAMPLE_LATEX_RESUME,
                "fetch_live": True,
                "limit": 10,
            },
        )
        assert r_scan.status_code == 200
        body = r_scan.json()
        assert body["total"] >= 1
        assert body["live_jobs_fetched"] == 0
        assert body["live_fallback_reason"] is not None
        assert all(j["role_type"] == "internship" for j in body["jobs"])
        assert all(j["is_remote"] is True for j in body["jobs"])
        assert "Zero passwords" in body["safety_notice"]

        platforms = {link["platform"]: link for link in body["platform_links"]}
        for expected in (
            "LinkedIn",
            "Internshala",
            "Wellfound",
            "Unstop",
            "Naukri",
            "Indeed",
            "YC Work at a Startup",
        ):
            assert expected in platforms, f"Missing safe hunt link for {expected}"

        li_parsed = urlparse(platforms["LinkedIn"]["url"])
        li_qs = parse_qs(li_parsed.query)
        assert li_qs.get("f_E") == ["1"], "LinkedIn deep-link must set f_E=1 for internships"
        assert li_qs.get("f_WT") == ["2"], "LinkedIn deep-link must set f_WT=2 for remote"
        assert "internshala.com/internships/" in platforms["Internshala"]["url"]
        assert "workatastartup.com/jobs" in platforms["YC Work at a Startup"]["url"]


@pytest.mark.asyncio
async def test_hunter_scan_ingests_extended_live_feeds_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_in_memory_store()
    monkeypatch.setenv("MOCK_MODE", "true")
    get_settings.cache_clear()

    from app.services.ingestion import IngestionService

    async def fake_fetch_extended(
        self: Any,
        client: Any = None,
        limit: int = 25,
        include_internships: bool = True,
    ) -> list[dict[str, Any]]:
        del self, client, limit, include_internships
        return [
            {
                "source": "lever:stripe",
                "external_id": "lev-intern-99",
                "title": "Software Engineering Intern (Python & FastAPI)",
                "company": "Stripe Live",
                "location": "Remote",
                "is_remote": True,
                "role_type": "internship",
                "experience_level": "intern",
                "salary_min_inr": 900000,
                "salary_max_inr": 1200000,
                "salary_raw": "₹75k–₹100k/month",
                "skills": ["Python", "FastAPI", "PostgreSQL"],
                "description": "Build live backend APIs in Python and FastAPI.",
                "apply_url": "https://jobs.lever.co/stripe/lev-intern-99",
                "is_active": True,
            }
        ]

    monkeypatch.setattr(IngestionService, "fetch_extended_live_feeds", fake_fetch_extended)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        r_scan = await client.post(
            "/api/hunter/scan",
            json={
                "user_id": str(uuid4()),
                "query": "Stripe Live Python FastAPI",
                "role_type": "internship",
                "is_remote": True,
                "fetch_live": True,
                "limit": 10,
            },
        )
        assert r_scan.status_code == 200
        body = r_scan.json()
        assert body["live_jobs_fetched"] == 1
        assert body["live_sources_used"] == ["lever:stripe"]
        assert body["live_fallback_reason"] is None
        assert any(j["external_id"] == "lev-intern-99" for j in body["jobs"])


@pytest.mark.asyncio
async def test_hunter_auto_prepare_and_tracker_crud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_in_memory_store()
    monkeypatch.setenv("MOCK_MODE", "true")
    get_settings.cache_clear()

    uid = str(uuid4())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Auto-prepare top 5 internship matches
        r_prep = await client.post(
            "/api/hunter/auto-prepare",
            json={
                "user_id": uid,
                "raw_latex": SAMPLE_LATEX_RESUME,
                "role_type": "internship",
                "top_n": 5,
            },
        )
        assert r_prep.status_code == 200
        prep_data = r_prep.json()
        assert prep_data["prepared_count"] == 5
        assert len(prep_data["items"]) == 5
        for item in prep_data["items"]:
            assert item["status"] == "tailored"
            assert item["role_type"] == "internship"
            assert item["tailored_latex"]
            assert "Aarav Verma" not in item["tailored_latex"]
            assert "Aarav Verma" in item["restored_latex"]
            assert item["cover_note"]

        # 2. List tracker items (GET)
        r_list = await client.get(f"/api/hunter/tracker?user_id={uid}")
        assert r_list.status_code == 200
        list_data = r_list.json()
        assert list_data["total"] == 5
        assert list_data["status_counts"]["tailored"] == 5

        first_id = list_data["items"][0]["id"]

        # 3. Update status & notes (PATCH)
        r_patch = await client.patch(
            f"/api/hunter/tracker/{first_id}",
            json={"status": "applied", "notes": "Submitted via safe browser link"},
        )
        assert r_patch.status_code == 200
        patched = r_patch.json()
        assert patched["status"] == "applied"
        assert patched["notes"] == "Submitted via safe browser link"

        # 4. Create manual tracker entry (POST)
        new_uid = str(uuid4())
        r_create = await client.post(
            "/api/hunter/tracker",
            json={
                "user_id": new_uid,
                "title": "Backend Intern",
                "company": "Razorpay",
                "location": "Bengaluru",
                "is_remote": False,
                "role_type": "internship",
                "apply_url": "https://razorpay.com/jobs/",
                "status": "saved",
            },
        )
        assert r_create.status_code == 200
        created_id = r_create.json()["id"]
        assert created_id in {str(k) for k in get_in_memory_store().application_tracker}

        # 5. Delete tracker entry (DELETE) & verify 404 after delete
        r_del = await client.delete(f"/api/hunter/tracker/{created_id}?user_id={new_uid}")
        assert r_del.status_code == 200
        assert r_del.json()["status"] == "deleted"

        r_patch_missing = await client.patch(
            f"/api/hunter/tracker/{created_id}",
            json={"status": "interviewing"},
        )
        assert r_patch_missing.status_code == 404

        r_del_missing = await client.delete(f"/api/hunter/tracker/{created_id}")
        assert r_del_missing.status_code == 404


def test_resume_hunter_files_have_lf_line_endings() -> None:
    for rel in (
        "app/models/schemas.py",
        "app/main.py",
        "app/services/resume_refiner.py",
        "app/services/job_hunter.py",
        "app/api/resume.py",
        "app/api/hunter.py",
        "tests/test_resume_hunter.py",
    ):
        raw = (_BACKEND_DIR / rel).read_bytes()
        assert b"\r\n" not in raw, f"CRLF found in {rel}"
