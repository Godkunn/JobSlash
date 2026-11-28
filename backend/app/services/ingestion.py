"""Live incremental multi-source job ingestion pipeline with SHA-256 deduplication and soft-expiry."""

from __future__ import annotations

import asyncio
import html
import re
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from uuid import UUID

import httpx
from bs4 import BeautifulSoup
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from app.config import Settings, get_settings
from app.db.database import get_session_factory
from app.db.in_memory import _deterministic_job_uuid, get_in_memory_store
from app.models.schemas import ExperienceLevel, RoleType, SyncRunSummary
from app.services.llm_client import LLMClient
from scripts.seed_benchmark import (
    build_embedding_text,
    compute_job_content_hash,
    format_vector_literal,
)

REMOTIVE_API_URL = "https://remotive.com/api/remote-jobs?category=software-dev&limit=100"
REMOTIVE_EXTENDED_API_URL = "https://remotive.com/api/remote-jobs?limit=100"
ARBEITNOW_API_URL = "https://www.arbeitnow.com/api/job-board-api"
GREENHOUSE_API_URL_TEMPLATE = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
LEVER_API_URL_TEMPLATE = "https://api.lever.co/v0/postings/{slug}?mode=json"
ASHBY_API_URL_TEMPLATE = "https://api.ashbyhq.com/posting-api/job-board/{slug}"

EXTENDED_GREENHOUSE_SLUGS: tuple[str, ...] = ("datadog", "cloudflare", "coinbase", "gitlab")
DEFAULT_LEVER_SLUGS: tuple[str, ...] = ("netflix", "palantir", "plaid")
DEFAULT_ASHBY_SLUGS: tuple[str, ...] = ("linear", "notion", "ramp")

USD_TO_INR_RATE = 84
EUR_TO_INR_RATE = 90
GBP_TO_INR_RATE = 106

_REAL_HTTPX_ASYNC_CLIENT = httpx.AsyncClient

_UNTRUSTED_CLOSE_RE = re.compile(r"</\s*untrusted_job_data\s*>", re.IGNORECASE)
_UNTRUSTED_OPEN_RE = re.compile(r"<\s*untrusted_job_data\s*>", re.IGNORECASE)
_CLOSE_PLACEHOLDER = "__JOBSLASH_UNTRUSTED_CLOSE_TAG__"
_OPEN_PLACEHOLDER = "__JOBSLASH_UNTRUSTED_OPEN_TAG__"

# Canonical skill definitions: (Canonical Name, compiled regex pattern)
_SKILL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Python", re.compile(r"(?<![A-Za-z0-9_])python(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("FastAPI", re.compile(r"(?<![A-Za-z0-9_])fastapi(?![A-Za-z0-9_])", re.IGNORECASE)),
    (
        "PostgreSQL",
        re.compile(r"(?<![A-Za-z0-9_])(?:postgresql|postgres)(?![A-Za-z0-9_])", re.IGNORECASE),
    ),
    ("pgvector", re.compile(r"(?<![A-Za-z0-9_])pgvector(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("C++", re.compile(r"(?<![A-Za-z0-9_])c\+\+(?![A-Za-z0-9_+#])", re.IGNORECASE)),
    ("C#", re.compile(r"(?<![A-Za-z0-9_])c#(?![A-Za-z0-9_+#])", re.IGNORECASE)),
    ("Node.js", re.compile(r"(?<![A-Za-z0-9_])node(?:\.js|js)\b", re.IGNORECASE)),
    ("Next.js", re.compile(r"(?<![A-Za-z0-9_])next(?:\.js|js)\b", re.IGNORECASE)),
    ("React Native", re.compile(r"\breact\s+native\b", re.IGNORECASE)),
    ("React", re.compile(r"(?<![A-Za-z0-9_])react(?:\.js|js)?(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("TypeScript", re.compile(r"\btypescript\b", re.IGNORECASE)),
    ("JavaScript", re.compile(r"\bjavascript\b", re.IGNORECASE)),
    (
        "Kubernetes",
        re.compile(r"\b(?:kubernetes|k8s)\b", re.IGNORECASE),
    ),
    ("Docker", re.compile(r"\bdocker\b", re.IGNORECASE)),
    ("Rust", re.compile(r"\brust\b", re.IGNORECASE)),
    ("Tokio", re.compile(r"\btokio\b", re.IGNORECASE)),
    ("Java", re.compile(r"\bjava\b", re.IGNORECASE)),
    ("Spring Boot", re.compile(r"\bspring\s+boot\b", re.IGNORECASE)),
    ("AWS", re.compile(r"\b(?:aws|amazon\s+web\s+services)\b", re.IGNORECASE)),
    ("GCP", re.compile(r"\b(?:gcp|google\s+cloud)\b", re.IGNORECASE)),
    ("Azure", re.compile(r"\bazure\b", re.IGNORECASE)),
    ("Terraform", re.compile(r"\bterraform\b", re.IGNORECASE)),
    ("Kafka", re.compile(r"\bkafka\b", re.IGNORECASE)),
    ("Redis", re.compile(r"\bredis\b", re.IGNORECASE)),
    ("GraphQL", re.compile(r"\bgraphql\b", re.IGNORECASE)),
    ("Tailwind CSS", re.compile(r"\btailwind(?:\s+css)?\b", re.IGNORECASE)),
    ("PyTorch", re.compile(r"\bpytorch\b", re.IGNORECASE)),
    ("LLM", re.compile(r"\bllms?\b", re.IGNORECASE)),
    ("RAG", re.compile(r"\brag\b|\bretrieval[- ]augmented\s+generation\b", re.IGNORECASE)),
    ("SQL", re.compile(r"\bsql\b", re.IGNORECASE)),
    ("MySQL", re.compile(r"\bmysql\b", re.IGNORECASE)),
    ("Airflow", re.compile(r"\bairflow\b", re.IGNORECASE)),
    ("dbt", re.compile(r"\bdbt\b", re.IGNORECASE)),
    ("Snowflake", re.compile(r"\bsnowflake\b", re.IGNORECASE)),
    ("Spark", re.compile(r"\b(?:apache\s+)?spark\b", re.IGNORECASE)),
    ("Flutter", re.compile(r"\bflutter\b", re.IGNORECASE)),
    ("Dart", re.compile(r"\bdart\b", re.IGNORECASE)),
    ("Kotlin", re.compile(r"\bkotlin\b", re.IGNORECASE)),
    ("Android", re.compile(r"\bandroid\b", re.IGNORECASE)),
    ("iOS", re.compile(r"\bios\b", re.IGNORECASE)),
    ("Solidity", re.compile(r"\bsolidity\b", re.IGNORECASE)),
    ("Web3", re.compile(r"\bweb3\b", re.IGNORECASE)),
    ("Blockchain", re.compile(r"\bblockchain\b", re.IGNORECASE)),
    ("Crypto", re.compile(r"\bcrypto(?:currency)?\b", re.IGNORECASE)),
    ("Linux", re.compile(r"\blinux\b", re.IGNORECASE)),
    ("GitHub Actions", re.compile(r"\bgithub\s+actions\b", re.IGNORECASE)),
    ("CI/CD", re.compile(r"(?<![A-Za-z0-9_])ci\s*/\s*cd(?![A-Za-z0-9_])", re.IGNORECASE)),
    ("Git", re.compile(r"\bgit\b", re.IGNORECASE)),
    ("Django", re.compile(r"\bdjango\b", re.IGNORECASE)),
    ("Flask", re.compile(r"\bflask\b", re.IGNORECASE)),
    ("Ruby", re.compile(r"\bruby\b", re.IGNORECASE)),
    ("gRPC", re.compile(r"\bgrpc\b", re.IGNORECASE)),
    ("AsyncIO", re.compile(r"\basyncio\b", re.IGNORECASE)),
    ("asyncpg", re.compile(r"\basyncpg\b", re.IGNORECASE)),
    ("Elasticsearch", re.compile(r"\belasticsearch\b", re.IGNORECASE)),
    ("MongoDB", re.compile(r"\bmongodb\b", re.IGNORECASE)),
    ("Microservices", re.compile(r"\bmicroservices\b", re.IGNORECASE)),
    ("Distributed Systems", re.compile(r"\bdistributed\s+systems\b", re.IGNORECASE)),
]

# Special pattern for Go to prevent false positives from common words like "good" or "go to"
_GOLANG_RE = re.compile(r"\bgolang\b", re.IGNORECASE)
_GO_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-/])Go(?![A-Za-z0-9_+#.\-])"
    r"(?!\s+(?:to|ahead|beyond|through|further|live|market|on|out|back|into|with|for)\b)"
)

_NON_TECH_TITLE_RE = re.compile(
    r"\b(?:accountant|bookkeeper|recruiter|hr\s+manager|human\s+resources|"
    r"sales\s+representative|account\s+executive|customer\s+support\s+agent|"
    r"office\s+manager|receptionist|forklift|warehouse\s+worker|nurse|legal\s+counsel)\b",
    re.IGNORECASE,
)

_TECH_SIGNAL_RE = re.compile(
    r"\b(?:software|engineer|developer|programming|backend|frontend|fullstack|full[- ]stack|"
    r"data|devops|sre|cloud|security|ai|ml|machine\s+learning|platform|systems|architect|"
    r"mobile|ios|android|web3|blockchain|qa|test|automation|infra|infrastructure|database|"
    r"python|java|javascript|typescript|react|rust|golang|kubernetes|docker|aws|sql|api)\b",
    re.IGNORECASE,
)


def _is_retryable_http_error(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code >= 500
    return False


def _resolve_async_client_cls() -> type[httpx.AsyncClient]:
    """Return patched AsyncClient whether tests patched httpx.AsyncClient or module AsyncClient."""
    if AsyncClient is not _REAL_HTTPX_ASYNC_CLIENT:
        return AsyncClient
    return httpx.AsyncClient


def clean_html(raw_html: str | None) -> str:
    """Unescape nested HTML entities and strip HTML/script/style tags safely."""
    if not raw_html:
        return ""

    # First unescape turns single-escaped tags (&lt;div&gt;, &lt;script&gt;) into real HTML tags
    step1 = html.unescape(raw_html)
    step1 = _UNTRUSTED_CLOSE_RE.sub(_CLOSE_PLACEHOLDER, step1)
    step1 = _UNTRUSTED_OPEN_RE.sub(_OPEN_PLACEHOLDER, step1)

    soup = BeautifulSoup(step1, "html.parser")
    for bad_tag in soup(["script", "style", "noscript", "iframe", "object", "embed"]):
        bad_tag.decompose()

    text_out = soup.get_text(separator=" ", strip=True)
    text_out = text_out.replace(_CLOSE_PLACEHOLDER, "</untrusted_job_data>")
    text_out = text_out.replace(_OPEN_PLACEHOLDER, "<untrusted_job_data>")

    # Second unescape resolves double-escaped entities (&amp;amp; -> &, &amp;lt;/untrusted_job_data&amp;gt; -> </untrusted_job_data>)
    text_out = html.unescape(text_out)

    if "<" in text_out and ">" in text_out:
        step2 = _UNTRUSTED_CLOSE_RE.sub(_CLOSE_PLACEHOLDER, text_out)
        step2 = _UNTRUSTED_OPEN_RE.sub(_OPEN_PLACEHOLDER, step2)
        soup2 = BeautifulSoup(step2, "html.parser")
        for bad_tag in soup2(["script", "style", "noscript", "iframe", "object", "embed"]):
            bad_tag.decompose()
        text_out = soup2.get_text(separator=" ", strip=True)
        text_out = text_out.replace(_CLOSE_PLACEHOLDER, "</untrusted_job_data>")
        text_out = text_out.replace(_OPEN_PLACEHOLDER, "<untrusted_job_data>")

    return re.sub(r"\s+", " ", text_out).strip()


strip_html = clean_html


def extract_skills(text_input: str | None, raw_tags: list[str] | None = None) -> list[str]:
    """Extract canonical technology skills without false-positive substring matches (e.g. 'Go' in 'good')."""
    combined_parts: list[str] = []
    if text_input:
        combined_parts.append(text_input)
    tag_list = [str(t).strip() for t in (raw_tags or []) if str(t).strip()]
    if tag_list:
        combined_parts.append(" ".join(tag_list))

    combined = " ".join(combined_parts)
    if not combined.strip():
        return []

    found: list[str] = []
    seen_lower: set[str] = set()

    for canonical, pattern in _SKILL_PATTERNS:
        if pattern.search(combined):
            low = canonical.lower()
            if low not in seen_lower:
                seen_lower.add(low)
                found.append(canonical)

    # Check Go explicitly via 'golang', explicit tag 'go', or capitalized token 'Go'
    has_go_tag = any(t.lower() in ("go", "golang") for t in tag_list)
    if has_go_tag or _GOLANG_RE.search(combined) or _GO_TOKEN_RE.search(combined):
        if "go" not in seen_lower:
            seen_lower.add("go")
            found.append("Go")

    return found


_INTERN_TITLE_OR_TYPE_RE = re.compile(
    r"\b(?:intern|interns|internship|internships|summer\s+intern|sde\s+intern|"
    r"swe\s+intern|202[4-9]\s+intern|co[- ]?op|trainee|apprenticeship|apprentice|stipend)\b",
    re.IGNORECASE,
)
_SENIOR_TITLE_SIGNAL_RE = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|lead|architect|head|director|vp|distinguished|founding)\b",
    re.IGNORECASE,
)
_INTERN_DESC_PHRASE_RE = re.compile(
    r"\b(?:summer\s+intern(?:ship)?|sde\s+intern|swe\s+intern|202[4-9]\s+intern(?:ship)?|"
    r"co[- ]?op\s+(?:program|student|position|role|intern)|"
    r"(?:internship|monthly|weekly)\s+stipend)\b",
    re.IGNORECASE,
)
_PERK_STIPEND_CONTEXT_RE = re.compile(
    r"\b(?:home\s+office|wellness|learning|education|equipment|wfh|internet|relocation|"
    r"commuter|travel|phone|remote\s+work)\b",
    re.IGNORECASE,
)


def _has_intern_description_signal(title: str | None, description: str | None) -> bool:
    if not description or _SENIOR_TITLE_SIGNAL_RE.search(title or ""):
        return False
    if _INTERN_DESC_PHRASE_RE.search(description):
        return True
    for match in re.finditer(r"\bstipend\b", description, flags=re.IGNORECASE):
        start = max(0, match.start() - 40)
        end = min(len(description), match.end() + 40)
        if not _PERK_STIPEND_CONTEXT_RE.search(description[start:end]):
            if re.search(r"\bstipend\s+(?:of|per|:|\d|₹|\$)", description[start:end], re.IGNORECASE):
                return True
    return False


def infer_role_type(
    title: str | None,
    raw_job_type: str | list[str] | None = None,
    description: str | None = None,
) -> RoleType:
    """Infer canonical role_type ('internship', 'full_time', 'contract') from title, job_type, and description."""
    if isinstance(raw_job_type, list):
        jt_str = " ".join(str(x) for x in raw_job_type if x)
    else:
        jt_str = str(raw_job_type or "")

    haystack = f"{title or ''} {jt_str}".lower()
    if _INTERN_TITLE_OR_TYPE_RE.search(haystack) or _has_intern_description_signal(title, description):
        return "internship"
    if re.search(r"\b(?:contract|contractor|freelance|temporary|temp)\b", haystack):
        return "contract"
    return "full_time"


def infer_experience_level(
    title: str | None,
    role_type: RoleType | None = None,
    description: str | None = None,
) -> ExperienceLevel:
    """Infer canonical experience_level ('intern', 'junior', 'mid', 'senior') from title, role_type, and description."""
    t_low = (title or "").lower()
    if role_type == "internship" or _INTERN_TITLE_OR_TYPE_RE.search(t_low):
        return "intern"
    if _has_intern_description_signal(title, description):
        return "intern"
    if re.search(r"\b(?:junior|jr\.?|entry[- ]level|associate|graduate|grad|fresher)\b", t_low):
        return "junior"
    if _SENIOR_TITLE_SIGNAL_RE.search(t_low):
        return "senior"
    return "mid"


def parse_salary_to_inr(salary_raw: str | None) -> tuple[int | None, int | None]:
    """Parse INR LPA, monthly INR stipends, and USD/EUR/GBP salary ranges into annual (min_inr, max_inr)."""
    if not salary_raw or not salary_raw.strip():
        return (None, None)

    raw = salary_raw.strip()
    if not re.search(r"\d", raw):
        return (None, None)

    # Strip parenthetical approximations when primary currency is present before '('
    primary_segment = raw.split("(")[0].strip() or raw
    low = primary_segment.lower()

    is_monthly = bool(re.search(r"(?:/\s*month|/\s*mo\b|per\s+month|\bmonthly\b|\bp\.?m\.?\b)", low))
    is_lpa = bool(re.search(r"\b(?:lpa|lakhs?|lacs?)\b", low))
    is_crore = bool(re.search(r"\b(?:cr|crores?)\b", low))
    has_usd = "$" in primary_segment or bool(re.search(r"\busd\b", low))
    has_eur = "€" in primary_segment or bool(re.search(r"\beur\b", low))
    has_gbp = "£" in primary_segment or bool(re.search(r"\bgbp\b", low))
    has_inr = "₹" in primary_segment or bool(re.search(r"\b(?:inr|rs\.?)\b", low))

    tokens = re.findall(r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*([kKmMlL]|(?:\s*lpa)|(?:\s*cr))?", primary_segment)
    if not tokens:
        return (None, None)

    any_k = any(suffix and suffix.strip().lower() == "k" for _, suffix in tokens[:2])
    parsed_values: list[float] = []

    for num_str, suffix in tokens[:2]:
        val = float(num_str.replace(",", ""))
        sfx = (suffix or "").strip().lower()

        if is_lpa or sfx in ("l", "lpa"):
            val_inr = val * 100_000.0
        elif is_crore or sfx == "cr":
            val_inr = val * 10_000_000.0
        elif has_usd and not has_inr:
            if sfx == "k" or (any_k and val < 1000):
                val *= 1_000.0
            elif sfx == "m":
                val *= 1_000_000.0
            elif val < 1000:
                val *= 1_000.0
            val_inr = val * USD_TO_INR_RATE
        elif has_eur and not has_inr:
            if sfx == "k" or (any_k and val < 1000):
                val *= 1_000.0
            elif val < 1000:
                val *= 1_000.0
            val_inr = val * EUR_TO_INR_RATE
        elif has_gbp and not has_inr:
            if sfx == "k" or (any_k and val < 1000):
                val *= 1_000.0
            elif val < 1000:
                val *= 1_000.0
            val_inr = val * GBP_TO_INR_RATE
        else:
            if sfx == "k" or (any_k and val < 1000):
                val_inr = val * 1_000.0
            elif sfx == "m":
                val_inr = val * 1_000_000.0
            elif val < 100 and not is_monthly:
                # Bare numbers like "18 - 24" in Indian context represent LPA
                val_inr = val * 100_000.0
            else:
                val_inr = val

        if is_monthly:
            val_inr *= 12.0

        parsed_values.append(val_inr)

    if not parsed_values:
        return (None, None)

    min_val = int(round(parsed_values[0]))
    max_val = int(round(parsed_values[1])) if len(parsed_values) > 1 else min_val
    if max_val < min_val:
        min_val, max_val = max_val, min_val
    return (min_val, max_val)


def is_tech_role(
    title: str | None,
    tags: list[str] | None = None,
    description: str | None = None,
) -> bool:
    """Return True if a job posting represents a technical/engineering role."""
    t_str = (title or "").strip()
    tag_str = " ".join(str(t) for t in (tags or []) if t)
    desc_str = (description or "").strip()

    if _NON_TECH_TITLE_RE.search(t_str) and not _TECH_SIGNAL_RE.search(f"{t_str} {tag_str}"):
        return False
    if _TECH_SIGNAL_RE.search(f"{t_str} {tag_str} {desc_str}"):
        return True
    return not bool(_NON_TECH_TITLE_RE.search(t_str))


def _parse_datetime(raw_val: Any) -> datetime:
    """Parse Unix epoch timestamps (seconds or ms), ISO-8601, or RFC-2822 strings into UTC datetimes."""
    now = datetime.now(timezone.utc)
    if raw_val is None:
        return now
    if isinstance(raw_val, datetime):
        if raw_val.tzinfo is None:
            return raw_val.replace(tzinfo=timezone.utc)
        return raw_val.astimezone(timezone.utc)
    if isinstance(raw_val, (int, float)):
        try:
            ts = float(raw_val)
            if ts > 1e11:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return now
    if isinstance(raw_val, str):
        cleaned = raw_val.strip()
        if not cleaned:
            return now
        if cleaned.isdigit():
            try:
                ts = float(cleaned)
                if ts > 1e11:
                    ts /= 1000.0
                return datetime.fromtimestamp(ts, tz=timezone.utc)
            except (ValueError, OSError, OverflowError):
                return now
        try:
            iso_val = cleaned.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso_val)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except ValueError:
            try:
                dt_rfc = parsedate_to_datetime(cleaned)
                if dt_rfc.tzinfo is None:
                    return dt_rfc.replace(tzinfo=timezone.utc)
                return dt_rfc.astimezone(timezone.utc)
            except (TypeError, ValueError):
                return now
    return now


def _is_intern_job(job: dict[str, Any]) -> bool:
    return job.get("role_type") == "internship" or job.get("experience_level") == "intern"


_EXTENDED_NON_TECH_RE = re.compile(
    r"\b(?:marketing|social\s+media|seo|copywriter|content\s+writer|sales|"
    r"business\s+development|customer\s+success|customer\s+support|recruiter|"
    r"talent\s+acquisition|human\s+resources|accountant|bookkeeper|legal)\b",
    re.IGNORECASE,
)


def _is_extended_tech_role(
    title: str | None,
    tags: list[str] | None = None,
    description: str | None = None,
) -> bool:
    """Require an explicit tech signal and reject non-tech titles on broad ATS feeds."""
    t_str = (title or "").strip()
    tag_str = " ".join(str(t) for t in (tags or []) if t)
    desc_str = (description or "").strip()
    if not is_tech_role(t_str, tags=tags, description=desc_str):
        return False
    if _EXTENDED_NON_TECH_RE.search(t_str) and not _TECH_SIGNAL_RE.search(t_str):
        return False
    return bool(_TECH_SIGNAL_RE.search(f"{t_str} {tag_str} {desc_str}"))


def _prioritize_for_extended_limit(
    jobs: list[dict[str, Any]],
    limit: int,
    include_internships: bool,
) -> list[dict[str, Any]]:
    """Filter or prioritize internships and junior roles before slicing to per-source limit."""
    if not include_internships:
        filtered = [j for j in jobs if not _is_intern_job(j)]
        return filtered[:limit]
    ordered = sorted(
        jobs,
        key=lambda j: 0 if _is_intern_job(j) else (1 if j.get("experience_level") == "junior" else 2),
    )
    return ordered[:limit]


def _format_lever_salary(item: dict[str, Any]) -> str | None:
    raw_desc = str(
        item.get("salaryDescriptionPlain") or item.get("salaryDescription") or item.get("salary") or ""
    ).strip()
    if raw_desc:
        return raw_desc
    salary_range = item.get("salaryRange")
    if not isinstance(salary_range, dict):
        return None
    s_min = salary_range.get("min")
    s_max = salary_range.get("max")
    if s_min is None and s_max is None:
        return None
    currency = str(salary_range.get("currency") or "USD").strip().upper()
    interval = str(salary_range.get("interval") or "per-year-salary").strip().lower()
    symbol = {"$": "$", "USD": "$", "EUR": "€", "GBP": "£", "INR": "₹"}.get(currency, f"{currency} ")

    def _to_annual_or_period(val: Any) -> float | None:
        if val is None:
            return None
        try:
            num = float(val)
        except (TypeError, ValueError):
            return None
        if "hour" in interval:
            return num * 2080.0
        return num

    low = _to_annual_or_period(s_min)
    high = _to_annual_or_period(s_max)
    suffix = "/month" if "month" in interval else ""
    if low is not None and high is not None:
        return f"{symbol}{int(round(low))} - {symbol}{int(round(high))}{suffix}"
    single = low if low is not None else high
    return f"{symbol}{int(round(single))}{suffix}" if single is not None else None


def _build_normalized_job(
    *,
    source: str,
    external_id: str,
    title: str,
    company: str,
    location: str,
    is_remote: bool,
    role_type: RoleType,
    experience_level: ExperienceLevel,
    salary_raw: str | None,
    skills: list[str],
    description: str,
    apply_url: str,
    posted_at: datetime,
) -> dict[str, Any]:
    salary_min_inr, salary_max_inr = parse_salary_to_inr(salary_raw)
    job: dict[str, Any] = {
        "source": source,
        "external_id": external_id,
        "title": title,
        "company": company,
        "location": location,
        "is_remote": is_remote,
        "role_type": role_type,
        "experience_level": experience_level,
        "salary_min_inr": salary_min_inr,
        "salary_max_inr": salary_max_inr,
        "salary_raw": salary_raw,
        "skills": skills,
        "description": description,
        "apply_url": apply_url,
        "posted_at": posted_at,
        "is_active": True,
    }
    job["content_hash"] = compute_job_content_hash(job)
    return job


_SELECT_SOURCE_JOBS_SQL = text(
    "SELECT external_id, content_hash, is_active FROM jobs WHERE source = :source"
)

_REFRESH_SOURCE_UNCHANGED_SQL = text(
    """
    UPDATE jobs
    SET last_seen_at = NOW(), is_active = TRUE, expired_at = NULL
    WHERE source = :source
      AND external_id = ANY(CAST(:unchanged_ids AS text[]))
    """
)

_UPSERT_SOURCE_JOB_SQL = text(
    """
    INSERT INTO jobs (
        external_id,
        source,
        title,
        company,
        location,
        is_remote,
        role_type,
        experience_level,
        salary_min_inr,
        salary_max_inr,
        salary_raw,
        skills,
        description,
        apply_url,
        content_hash,
        embedding,
        is_active,
        posted_at,
        last_seen_at,
        expired_at
    ) VALUES (
        :external_id,
        :source,
        :title,
        :company,
        :location,
        :is_remote,
        :role_type,
        :experience_level,
        :salary_min_inr,
        :salary_max_inr,
        :salary_raw,
        :skills,
        :description,
        :apply_url,
        :content_hash,
        CAST(:embedding AS vector),
        TRUE,
        :posted_at,
        NOW(),
        NULL
    )
    ON CONFLICT (source, external_id) DO UPDATE SET
        title = EXCLUDED.title,
        company = EXCLUDED.company,
        location = EXCLUDED.location,
        is_remote = EXCLUDED.is_remote,
        role_type = EXCLUDED.role_type,
        experience_level = EXCLUDED.experience_level,
        salary_min_inr = EXCLUDED.salary_min_inr,
        salary_max_inr = EXCLUDED.salary_max_inr,
        salary_raw = EXCLUDED.salary_raw,
        skills = EXCLUDED.skills,
        description = EXCLUDED.description,
        apply_url = EXCLUDED.apply_url,
        content_hash = EXCLUDED.content_hash,
        embedding = EXCLUDED.embedding,
        is_active = TRUE,
        posted_at = EXCLUDED.posted_at,
        last_seen_at = NOW(),
        expired_at = NULL
    """
)

_EXPIRE_SOURCE_MISSING_SQL = text(
    """
    UPDATE jobs
    SET is_active = FALSE, expired_at = NOW()
    WHERE source = :source
      AND is_active = TRUE
      AND NOT (external_id = ANY(CAST(:seen_ids AS text[])))
    """
)

_INSERT_SYNC_RUN_SQL = text(
    """
    INSERT INTO sync_runs (
        id,
        started_at,
        finished_at,
        status,
        sources_attempted,
        sources_succeeded,
        sources_failed,
        jobs_fetched,
        jobs_inserted,
        jobs_updated,
        jobs_unchanged,
        jobs_expired,
        embedding_calls_made,
        embedding_calls_saved,
        error_summary
    ) VALUES (
        :id,
        :started_at,
        :finished_at,
        :status,
        :sources_attempted,
        :sources_succeeded,
        :sources_failed,
        :jobs_fetched,
        :jobs_inserted,
        :jobs_updated,
        :jobs_unchanged,
        :jobs_expired,
        :embedding_calls_made,
        :embedding_calls_saved,
        :error_summary
    )
    """
)


class IngestionService:
    """Multi-source job ingestion orchestrator with content-hash dedup and soft-expiry."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client or LLMClient(settings=self.settings)

    @retry(
        retry=retry_if_exception(_is_retryable_http_error),
        wait=wait_exponential(multiplier=0.01, min=0.01, max=0.05),
        stop=stop_after_attempt(2),
        reraise=True,
    )
    async def _get_json_any(self, client: httpx.AsyncClient, url: str) -> Any:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.json()

    async def _get_json(self, client: httpx.AsyncClient, url: str) -> dict[str, Any]:
        data = await self._get_json_any(client, url)
        return data if isinstance(data, dict) else {}

    def normalize_remotive_item(self, item: dict[str, Any]) -> dict[str, Any] | None:
        raw_id = item.get("id")
        if raw_id is None or str(raw_id).strip() == "":
            return None
        external_id = str(raw_id).strip()
        title = clean_html(str(item.get("title") or "Software Engineer"))
        company = clean_html(str(item.get("company_name") or "Unknown Company")) or "Unknown Company"
        location = (
            clean_html(str(item.get("candidate_required_location") or "Remote")) or "Remote"
        )
        description = clean_html(str(item.get("description") or ""))
        raw_tags = [str(t) for t in (item.get("tags") or []) if t]
        skills = extract_skills(f"{title} {description}", raw_tags=raw_tags)
        role_type = infer_role_type(title, item.get("job_type"), description=description)
        experience_level = infer_experience_level(
            title, role_type=role_type, description=description
        )
        salary_raw = str(item.get("salary") or "").strip() or None
        apply_url = str(item.get("url") or "").strip()
        posted_at = _parse_datetime(item.get("publication_date"))

        return _build_normalized_job(
            source="remotive",
            external_id=external_id,
            title=title,
            company=company,
            location=location,
            is_remote=True,
            role_type=role_type,
            experience_level=experience_level,
            salary_raw=salary_raw,
            skills=skills,
            description=description,
            apply_url=apply_url,
            posted_at=posted_at,
        )

    def normalize_arbeitnow_item(self, item: dict[str, Any]) -> dict[str, Any] | None:
        raw_slug = item.get("slug") or item.get("id")
        if raw_slug is None or str(raw_slug).strip() == "":
            return None
        external_id = str(raw_slug).strip()
        title = clean_html(str(item.get("title") or "Software Engineer"))
        raw_tags = [str(t) for t in (item.get("tags") or []) if t]
        description = clean_html(str(item.get("description") or ""))
        if not is_tech_role(title, tags=raw_tags, description=description):
            return None

        company = clean_html(str(item.get("company_name") or "Unknown Company")) or "Unknown Company"
        location = clean_html(str(item.get("location") or "Remote")) or "Remote"
        is_remote = (
            bool(item.get("remote", False))
            or "remote" in location.lower()
            or "remote" in title.lower()
        )
        skills = extract_skills(f"{title} {description}", raw_tags=raw_tags)
        job_types = item.get("job_types") or item.get("job_type")
        role_type = infer_role_type(title, job_types, description=description)
        experience_level = infer_experience_level(
            title, role_type=role_type, description=description
        )
        salary_raw = str(item.get("salary") or "").strip() or None
        apply_url = str(item.get("url") or "").strip()
        posted_at = _parse_datetime(item.get("created_at"))

        return _build_normalized_job(
            source="arbeitnow",
            external_id=external_id,
            title=title,
            company=company,
            location=location,
            is_remote=is_remote,
            role_type=role_type,
            experience_level=experience_level,
            salary_raw=salary_raw,
            skills=skills,
            description=description,
            apply_url=apply_url,
            posted_at=posted_at,
        )

    def normalize_greenhouse_item(self, item: dict[str, Any], slug: str) -> dict[str, Any] | None:
        raw_id = item.get("id")
        if raw_id is None or str(raw_id).strip() == "":
            return None
        clean_slug = slug.strip().lower()
        source = f"greenhouse:{clean_slug}"
        external_id = str(raw_id).strip()
        title = clean_html(str(item.get("title") or "Software Engineer"))
        company = (
            clean_html(str(item.get("company_name") or clean_slug.capitalize()))
            or clean_slug.capitalize()
        )

        loc_obj = item.get("location")
        if isinstance(loc_obj, dict):
            loc_name = str(loc_obj.get("name") or "Remote")
        else:
            loc_name = str(loc_obj or "Remote")
        location = clean_html(loc_name) or "Remote"

        is_remote = any(
            kw in location.lower() or kw in title.lower()
            for kw in ("remote", "anywhere", "distributed", "work from home", "wfh")
        )
        description = clean_html(str(item.get("content") or item.get("description") or ""))
        depts = [
            str(d.get("name", ""))
            for d in (item.get("departments") or [])
            if isinstance(d, dict) and d.get("name")
        ]
        skills = extract_skills(f"{title} {description}", raw_tags=depts)
        role_type = infer_role_type(title, item.get("job_type"), description=description)
        experience_level = infer_experience_level(
            title, role_type=role_type, description=description
        )
        salary_raw = str(item.get("salary") or "").strip() or None
        apply_url = str(item.get("absolute_url") or item.get("url") or "").strip()
        posted_at = _parse_datetime(item.get("updated_at") or item.get("first_published"))

        return _build_normalized_job(
            source=source,
            external_id=external_id,
            title=title,
            company=company,
            location=location,
            is_remote=is_remote,
            role_type=role_type,
            experience_level=experience_level,
            salary_raw=salary_raw,
            skills=skills,
            description=description,
            apply_url=apply_url,
            posted_at=posted_at,
        )

    def normalize_lever_item(self, item: dict[str, Any], slug: str) -> dict[str, Any] | None:
        """Normalize a Lever Public Postings API JSON object into canonical job dict."""
        raw_id = item.get("id") or item.get("postingId")
        if raw_id is None or str(raw_id).strip() == "":
            return None
        clean_slug = slug.strip().lower()
        source = f"lever:{clean_slug}"
        external_id = str(raw_id).strip()
        title = clean_html(str(item.get("text") or item.get("title") or "Software Engineer"))
        company = (
            clean_html(str(item.get("company") or item.get("company_name") or clean_slug.capitalize()))
            or clean_slug.capitalize()
        )
        categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
        all_locs = categories.get("allLocations")
        loc_fallback = ", ".join(str(x) for x in all_locs if x) if isinstance(all_locs, list) else ""
        location = (
            clean_html(str(categories.get("location") or loc_fallback or item.get("location") or "Remote"))
            or "Remote"
        )
        workplace = str(item.get("workplaceType") or "").strip().lower()
        is_remote = workplace == "remote" or any(
            kw in location.lower() or kw in title.lower()
            for kw in ("remote", "anywhere", "distributed", "work from home", "wfh")
        )

        desc_parts: list[str] = []
        primary_desc = str(item.get("descriptionPlain") or item.get("description") or "").strip()
        if primary_desc:
            desc_parts.append(primary_desc)
        for lst in item.get("lists") or []:
            if isinstance(lst, dict):
                hdr = str(lst.get("text") or "").strip()
                body = str(lst.get("content") or "").strip()
                if hdr or body:
                    desc_parts.append(f"{hdr} {body}".strip())
        extra_desc = str(item.get("additionalPlain") or item.get("additional") or "").strip()
        if extra_desc:
            desc_parts.append(extra_desc)
        description = clean_html(" ".join(desc_parts))

        raw_tags = [
            str(x)
            for x in (
                categories.get("department"),
                categories.get("team"),
                *(item.get("tags") or []),
            )
            if x
        ]
        skills = extract_skills(f"{title} {description}", raw_tags=raw_tags)
        commitment = categories.get("commitment") or item.get("commitment") or item.get("job_type")
        role_type = infer_role_type(title, commitment, description=description)
        experience_level = infer_experience_level(
            title, role_type=role_type, description=description
        )
        salary_raw = _format_lever_salary(item)
        apply_url = str(item.get("hostedUrl") or item.get("applyUrl") or item.get("url") or "").strip()
        posted_at = _parse_datetime(item.get("createdAt") or item.get("updatedAt"))

        return _build_normalized_job(
            source=source,
            external_id=external_id,
            title=title,
            company=company,
            location=location,
            is_remote=is_remote,
            role_type=role_type,
            experience_level=experience_level,
            salary_raw=salary_raw,
            skills=skills,
            description=description,
            apply_url=apply_url,
            posted_at=posted_at,
        )

    def normalize_ashby_item(self, item: dict[str, Any], slug: str) -> dict[str, Any] | None:
        """Normalize an Ashby Public Job Board API JSON object into canonical job dict."""
        if item.get("isListed") is False:
            return None
        raw_id = item.get("id") or item.get("jobId")
        if raw_id is None or str(raw_id).strip() == "":
            return None
        clean_slug = slug.strip().lower()
        source = f"ashby:{clean_slug}"
        external_id = str(raw_id).strip()
        title = clean_html(str(item.get("title") or "Software Engineer"))
        company = (
            clean_html(str(item.get("company") or item.get("company_name") or clean_slug.capitalize()))
            or clean_slug.capitalize()
        )
        loc_obj = item.get("location") or item.get("locationName")
        if isinstance(loc_obj, dict):
            loc_raw = str(loc_obj.get("name") or loc_obj.get("location") or "Remote")
        else:
            loc_raw = str(loc_obj or "Remote")
        location = clean_html(loc_raw) or "Remote"

        workplace = str(item.get("workplaceType") or "").strip().lower()
        is_remote = bool(item.get("isRemote", False)) or workplace == "remote" or any(
            kw in location.lower() or kw in title.lower()
            for kw in ("remote", "anywhere", "distributed", "work from home", "wfh")
        )
        description = clean_html(
            str(item.get("descriptionPlain") or item.get("descriptionHtml") or item.get("description") or "")
        )
        raw_tags = [
            str(x)
            for x in (
                item.get("department"),
                item.get("departmentName"),
                item.get("team"),
                item.get("teamName"),
                *(item.get("tags") or []),
            )
            if x
        ]
        skills = extract_skills(f"{title} {description}", raw_tags=raw_tags)
        employment_type = item.get("employmentType") or item.get("job_type")
        role_type = infer_role_type(title, employment_type, description=description)
        experience_level = infer_experience_level(
            title, role_type=role_type, description=description
        )
        comp = item.get("compensation")
        comp_summary = comp.get("compensationTierSummary") if isinstance(comp, dict) else None
        salary_raw = str(item.get("salary") or comp_summary or "").strip() or None
        apply_url = str(item.get("applyUrl") or item.get("jobUrl") or item.get("url") or "").strip()
        posted_at = _parse_datetime(
            item.get("publishedAt") or item.get("updatedAt") or item.get("createdAt")
        )

        return _build_normalized_job(
            source=source,
            external_id=external_id,
            title=title,
            company=company,
            location=location,
            is_remote=is_remote,
            role_type=role_type,
            experience_level=experience_level,
            salary_raw=salary_raw,
            skills=skills,
            description=description,
            apply_url=apply_url,
            posted_at=posted_at,
        )

    async def fetch_remotive(
        self,
        client: httpx.AsyncClient,
        limit: int,
    ) -> tuple[list[dict[str, Any]], set[str]]:
        payload = await self._get_json(client, REMOTIVE_API_URL)
        raw_items = payload.get("jobs") or []
        all_normalized: list[dict[str, Any]] = []
        all_seen_ids: set[str] = set()
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            norm = self.normalize_remotive_item(raw_item)
            if norm is not None:
                all_seen_ids.add(norm["external_id"])
                all_normalized.append(norm)
        return all_normalized[:limit], all_seen_ids

    async def fetch_remotive_extended(
        self,
        client: httpx.AsyncClient,
        limit: int,
        include_internships: bool = True,
    ) -> tuple[list[dict[str, Any]], set[str]]:
        """Fetch broad Remotive feed filtering tech & intern/junior roles."""
        payload = await self._get_json(client, REMOTIVE_EXTENDED_API_URL)
        raw_items = payload.get("jobs") or []
        all_normalized: list[dict[str, Any]] = []
        all_seen_ids: set[str] = set()
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            norm = self.normalize_remotive_item(raw_item)
            if norm is None:
                continue
            raw_tags = [str(t) for t in (raw_item.get("tags") or []) if t]
            category = str(raw_item.get("category") or "").strip()
            if category:
                raw_tags.append(category)
            if not _is_extended_tech_role(
                norm["title"], tags=raw_tags, description=norm["description"]
            ):
                continue
            if not include_internships and _is_intern_job(norm):
                continue
            all_seen_ids.add(norm["external_id"])
            all_normalized.append(norm)
        return _prioritize_for_extended_limit(all_normalized, limit, include_internships), all_seen_ids

    async def fetch_arbeitnow(
        self,
        client: httpx.AsyncClient,
        limit: int,
    ) -> tuple[list[dict[str, Any]], set[str]]:
        payload = await self._get_json(client, ARBEITNOW_API_URL)
        raw_items = payload.get("data") or []
        all_normalized: list[dict[str, Any]] = []
        all_seen_ids: set[str] = set()
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            norm = self.normalize_arbeitnow_item(raw_item)
            if norm is not None:
                all_seen_ids.add(norm["external_id"])
                all_normalized.append(norm)
        return all_normalized[:limit], all_seen_ids

    async def fetch_greenhouse_board(
        self,
        client: httpx.AsyncClient,
        slug: str,
        limit: int,
        *,
        tech_only: bool = False,
        include_internships: bool = True,
    ) -> tuple[list[dict[str, Any]], set[str]]:
        clean_slug = slug.strip().lower()
        url = GREENHOUSE_API_URL_TEMPLATE.format(slug=clean_slug)
        payload = await self._get_json(client, url)
        raw_items = payload.get("jobs") or []
        all_normalized: list[dict[str, Any]] = []
        all_seen_ids: set[str] = set()
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            norm = self.normalize_greenhouse_item(raw_item, clean_slug)
            if norm is None:
                continue
            if tech_only:
                depts = [
                    str(d.get("name", ""))
                    for d in (raw_item.get("departments") or [])
                    if isinstance(d, dict) and d.get("name")
                ]
                if not _is_extended_tech_role(
                    norm["title"], tags=depts, description=norm["description"]
                ):
                    continue
                if not include_internships and _is_intern_job(norm):
                    continue
            all_seen_ids.add(norm["external_id"])
            all_normalized.append(norm)
        if tech_only:
            return _prioritize_for_extended_limit(all_normalized, limit, include_internships), all_seen_ids
        return all_normalized[:limit], all_seen_ids

    async def fetch_lever_board(
        self,
        client: httpx.AsyncClient,
        slug: str,
        limit: int,
        *,
        tech_only: bool = True,
        include_internships: bool = True,
    ) -> tuple[list[dict[str, Any]], set[str]]:
        """Fetch and normalize jobs from a Lever Public Postings JSON board."""
        clean_slug = slug.strip().lower()
        url = LEVER_API_URL_TEMPLATE.format(slug=clean_slug)
        payload = await self._get_json_any(client, url)
        if isinstance(payload, list):
            raw_items = payload
        elif isinstance(payload, dict):
            raw_items = payload.get("data") or payload.get("postings") or []
        else:
            raw_items = []

        all_normalized: list[dict[str, Any]] = []
        all_seen_ids: set[str] = set()
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            norm = self.normalize_lever_item(raw_item, clean_slug)
            if norm is None:
                continue
            if tech_only:
                cats = raw_item.get("categories") if isinstance(raw_item.get("categories"), dict) else {}
                raw_tags = [str(x) for x in (cats.get("department"), cats.get("team")) if x]
                if not _is_extended_tech_role(
                    norm["title"], tags=raw_tags, description=norm["description"]
                ):
                    continue
            if not include_internships and _is_intern_job(norm):
                continue
            all_seen_ids.add(norm["external_id"])
            all_normalized.append(norm)
        return _prioritize_for_extended_limit(all_normalized, limit, include_internships), all_seen_ids

    async def fetch_ashby_board(
        self,
        client: httpx.AsyncClient,
        slug: str,
        limit: int,
        *,
        tech_only: bool = True,
        include_internships: bool = True,
    ) -> tuple[list[dict[str, Any]], set[str]]:
        """Fetch and normalize jobs from an Ashby Public Job Board API."""
        clean_slug = slug.strip().lower()
        url = ASHBY_API_URL_TEMPLATE.format(slug=clean_slug)
        payload = await self._get_json(client, url)
        raw_items = payload.get("jobs") or []
        all_normalized: list[dict[str, Any]] = []
        all_seen_ids: set[str] = set()
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            norm = self.normalize_ashby_item(raw_item, clean_slug)
            if norm is None:
                continue
            if tech_only:
                raw_tags = [
                    str(x)
                    for x in (
                        raw_item.get("department"),
                        raw_item.get("departmentName"),
                        raw_item.get("team"),
                        raw_item.get("teamName"),
                    )
                    if x
                ]
                if not _is_extended_tech_role(
                    norm["title"], tags=raw_tags, description=norm["description"]
                ):
                    continue
            if not include_internships and _is_intern_job(norm):
                continue
            all_seen_ids.add(norm["external_id"])
            all_normalized.append(norm)
        return _prioritize_for_extended_limit(all_normalized, limit, include_internships), all_seen_ids

    def _build_extended_fetchers(
        self,
        client: httpx.AsyncClient,
        limit: int,
        include_internships: bool = True,
        lever_slugs: list[str] | tuple[str, ...] | None = None,
        ashby_slugs: list[str] | tuple[str, ...] | None = None,
        extra_greenhouse_slugs: list[str] | tuple[str, ...] | None = None,
    ) -> list[tuple[str, Any]]:
        gh_slugs = list(
            dict.fromkeys(
                s.strip().lower()
                for s in [
                    *self.settings.greenhouse_slug_list,
                    *(extra_greenhouse_slugs if extra_greenhouse_slugs is not None else EXTENDED_GREENHOUSE_SLUGS),
                ]
                if s and s.strip()
            )
        )
        lv_slugs = list(
            dict.fromkeys(
                s.strip().lower()
                for s in (lever_slugs if lever_slugs is not None else DEFAULT_LEVER_SLUGS)
                if s and s.strip()
            )
        )
        ab_slugs = list(
            dict.fromkeys(
                s.strip().lower()
                for s in (ashby_slugs if ashby_slugs is not None else DEFAULT_ASHBY_SLUGS)
                if s and s.strip()
            )
        )

        async def _fetch_arbeitnow_filtered() -> tuple[list[dict[str, Any]], set[str]]:
            jobs, seen_ids = await self.fetch_arbeitnow(client, limit)
            if not include_internships:
                jobs = [j for j in jobs if not _is_intern_job(j)]
            else:
                jobs = _prioritize_for_extended_limit(jobs, limit, include_internships=True)
            return jobs, seen_ids

        fetchers: list[tuple[str, Any]] = [
            ("remotive", lambda: self.fetch_remotive_extended(client, limit, include_internships=include_internships)),
            ("arbeitnow", _fetch_arbeitnow_filtered),
        ]
        for slug in gh_slugs:
            fetchers.append(
                (
                    f"greenhouse:{slug}",
                    lambda s=slug: self.fetch_greenhouse_board(
                        client,
                        s,
                        limit,
                        tech_only=True,
                        include_internships=include_internships,
                    ),
                )
            )
        for slug in lv_slugs:
            fetchers.append(
                (
                    f"lever:{slug}",
                    lambda s=slug: self.fetch_lever_board(
                        client,
                        s,
                        limit,
                        tech_only=True,
                        include_internships=include_internships,
                    ),
                )
            )
        for slug in ab_slugs:
            fetchers.append(
                (
                    f"ashby:{slug}",
                    lambda s=slug: self.fetch_ashby_board(
                        client,
                        s,
                        limit,
                        tech_only=True,
                        include_internships=include_internships,
                    ),
                )
            )
        return fetchers

    async def fetch_extended_live_feeds(
        self,
        client: httpx.AsyncClient | None = None,
        limit: int = 25,
        include_internships: bool = True,
    ) -> list[dict[str, Any]]:
        """Fetch live tech & internship jobs concurrently across Remotive, Arbeitnow, Greenhouse, Lever, and Ashby."""
        effective_limit = max(1, int(limit))

        async def _collect(active_client: httpx.AsyncClient) -> list[dict[str, Any]]:
            fetchers = self._build_extended_fetchers(
                active_client,
                effective_limit,
                include_internships=include_internships,
            )
            results = await asyncio.gather(
                *(fetcher() for _, fetcher in fetchers),
                return_exceptions=True,
            )
            collected: list[dict[str, Any]] = []
            seen_keys: set[tuple[str, str]] = set()
            for res in results:
                if isinstance(res, BaseException):
                    continue
                sliced_jobs, _ = res
                for job in sliced_jobs:
                    key = (str(job["source"]), str(job["external_id"]))
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    collected.append(job)
            if include_internships:
                collected.sort(
                    key=lambda j: 0
                    if _is_intern_job(j)
                    else (1 if j.get("experience_level") == "junior" else 2)
                )
            return collected

        if client is not None:
            return await _collect(client)

        client_cls = _resolve_async_client_cls()
        async with client_cls(timeout=15.0) as owned_client:
            return await _collect(owned_client)

    async def _process_source(
        self,
        source: str,
        sliced_jobs: list[dict[str, Any]],
        all_seen_ids: set[str],
        session: AsyncSession | None,
    ) -> dict[str, int]:
        store = get_in_memory_store()
        now = datetime.now(timezone.utc)

        db_available = False
        existing_map: dict[str, dict[str, Any]] = {}

        if session is not None:
            try:
                res = await session.execute(_SELECT_SOURCE_JOBS_SQL, {"source": source})
                rows = res.fetchall()
                db_available = True
                for row in rows:
                    ext_id = str(row[0])
                    c_hash = str(row[1])
                    is_act = bool(row[2]) if len(row) > 2 else True
                    existing_map[ext_id] = {
                        "content_hash": c_hash,
                        "is_active": is_act,
                    }
            except Exception:
                db_available = False

        if not db_available:
            for jid, row in store.jobs.items():
                if row.get("source") == source:
                    existing_map[str(row["external_id"])] = {
                        "id": jid,
                        "content_hash": str(row.get("content_hash", "")),
                        "is_active": bool(row.get("is_active", True)),
                    }

        unchanged_ids: list[str] = []
        to_embed: list[tuple[dict[str, Any], bool]] = []

        for job in sliced_jobs:
            ext_id = job["external_id"]
            existing_info = existing_map.get(ext_id)
            if existing_info is not None and existing_info["content_hash"] == job["content_hash"]:
                unchanged_ids.append(ext_id)
            else:
                is_update = existing_info is not None
                to_embed.append((job, is_update))

        # 1. Refresh unchanged jobs (updates last_seen_at and reactivates if previously expired)
        if unchanged_ids:
            if db_available and session is not None:
                try:
                    await session.execute(
                        _REFRESH_SOURCE_UNCHANGED_SQL,
                        {"source": source, "unchanged_ids": unchanged_ids},
                    )
                except Exception:
                    db_available = False

            for ext_id in unchanged_ids:
                jid = store.jobs_by_source_ext.get((source, ext_id))
                if jid is not None and jid in store.jobs:
                    store.jobs[jid]["is_active"] = True
                    store.jobs[jid]["expired_at"] = None
                    store.jobs[jid]["last_seen_at"] = now

        # 2. Batch embed and upsert new or changed jobs
        jobs_inserted = 0
        jobs_updated = 0
        embedding_calls_made = 0

        if to_embed:
            texts = [build_embedding_text(job) for job, _ in to_embed]
            vectors = await self.llm_client.embed_texts(texts)
            embedding_calls_made = len(to_embed)

            for (job, is_update), vec in zip(to_embed, vectors):
                job["embedding"] = vec
                ext_id = job["external_id"]

                if db_available and session is not None:
                    try:
                        await session.execute(
                            _UPSERT_SOURCE_JOB_SQL,
                            {
                                "external_id": ext_id,
                                "source": source,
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
                        db_available = False

                jid = store.jobs_by_source_ext.get((source, ext_id)) or _deterministic_job_uuid(
                    source, ext_id
                )
                created_at = (
                    store.jobs[jid]["created_at"]
                    if jid in store.jobs and store.jobs[jid].get("created_at")
                    else now
                )
                store.jobs[jid] = {
                    "id": jid,
                    "external_id": ext_id,
                    "source": source,
                    "title": job["title"],
                    "company": job["company"],
                    "location": job["location"],
                    "is_remote": bool(job["is_remote"]),
                    "role_type": job["role_type"],
                    "experience_level": job["experience_level"],
                    "salary_min_inr": job["salary_min_inr"],
                    "salary_max_inr": job["salary_max_inr"],
                    "salary_raw": job["salary_raw"],
                    "skills": list(job["skills"]),
                    "description": job["description"],
                    "apply_url": job["apply_url"],
                    "content_hash": job["content_hash"],
                    "embedding": list(vec),
                    "is_active": True,
                    "posted_at": job["posted_at"],
                    "last_seen_at": now,
                    "expired_at": None,
                    "created_at": created_at,
                }
                store.jobs_by_source_ext[(source, ext_id)] = jid

                if is_update:
                    jobs_updated += 1
                else:
                    jobs_inserted += 1

        # 3. Soft-expire active jobs for this source whose external_id is not in pre-limit all_seen_ids
        to_expire_ids = [
            ext_id
            for ext_id, info in existing_map.items()
            if info.get("is_active", True) and ext_id not in all_seen_ids
        ]

        if db_available and session is not None:
            try:
                await session.execute(
                    _EXPIRE_SOURCE_MISSING_SQL,
                    {"source": source, "seen_ids": sorted(all_seen_ids)},
                )
            except Exception:
                db_available = False

        mem_expired = 0
        for row in store.jobs.values():
            if (
                row.get("source") == source
                and row.get("is_active", True)
                and str(row.get("external_id")) not in all_seen_ids
            ):
                row["is_active"] = False
                row["expired_at"] = now
                mem_expired += 1

        jobs_expired = len(to_expire_ids) if db_available else mem_expired

        return {
            "jobs_fetched": len(sliced_jobs),
            "jobs_inserted": jobs_inserted,
            "jobs_updated": jobs_updated,
            "jobs_unchanged": len(unchanged_ids),
            "jobs_expired": jobs_expired,
            "embedding_calls_made": embedding_calls_made,
            "embedding_calls_saved": len(unchanged_ids),
        }

    async def _run_sources_sync(
        self,
        source_fetchers: list[tuple[str, Any]],
        session: AsyncSession | None,
    ) -> SyncRunSummary:
        started_at = datetime.now(timezone.utc)
        run_id: UUID = uuid.uuid4()

        sources_attempted: list[str] = []
        sources_succeeded: list[str] = []
        sources_failed: list[str] = []
        errors: list[str] = []

        totals = {
            "jobs_fetched": 0,
            "jobs_inserted": 0,
            "jobs_updated": 0,
            "jobs_unchanged": 0,
            "jobs_expired": 0,
            "embedding_calls_made": 0,
            "embedding_calls_saved": 0,
        }

        for source_name, fetcher in source_fetchers:
            sources_attempted.append(source_name)
            try:
                sliced_jobs, all_seen_ids = await fetcher()
            except Exception as exc:
                sources_failed.append(source_name)
                errors.append(f"{source_name}: {exc}")
                continue

            sources_succeeded.append(source_name)
            metrics = await self._process_source(
                source=source_name,
                sliced_jobs=sliced_jobs,
                all_seen_ids=all_seen_ids,
                session=session,
            )
            for k, v in metrics.items():
                totals[k] += v

        finished_at = datetime.now(timezone.utc)
        if not sources_failed:
            status: str = "success"
        elif sources_succeeded:
            status = "partial"
        else:
            status = "failed"

        summary = SyncRunSummary(
            id=run_id,
            started_at=started_at,
            finished_at=finished_at,
            status=status,  # type: ignore[arg-type]
            sources_attempted=sources_attempted,
            sources_succeeded=sources_succeeded,
            sources_failed=sources_failed,
            jobs_fetched=totals["jobs_fetched"],
            jobs_inserted=totals["jobs_inserted"],
            jobs_updated=totals["jobs_updated"],
            jobs_unchanged=totals["jobs_unchanged"],
            jobs_expired=totals["jobs_expired"],
            embedding_calls_made=totals["embedding_calls_made"],
            embedding_calls_saved=totals["embedding_calls_saved"],
            error_summary="; ".join(errors) if errors else None,
        )

        store = get_in_memory_store()
        store.sync_runs.append(summary.model_dump())

        if session is not None:
            try:
                await session.execute(
                    _INSERT_SYNC_RUN_SQL,
                    {
                        "id": summary.id,
                        "started_at": summary.started_at,
                        "finished_at": summary.finished_at,
                        "status": summary.status,
                        "sources_attempted": summary.sources_attempted,
                        "sources_succeeded": summary.sources_succeeded,
                        "sources_failed": summary.sources_failed,
                        "jobs_fetched": summary.jobs_fetched,
                        "jobs_inserted": summary.jobs_inserted,
                        "jobs_updated": summary.jobs_updated,
                        "jobs_unchanged": summary.jobs_unchanged,
                        "jobs_expired": summary.jobs_expired,
                        "embedding_calls_made": summary.embedding_calls_made,
                        "embedding_calls_saved": summary.embedding_calls_saved,
                        "error_summary": summary.error_summary,
                    },
                )
                if hasattr(session, "commit"):
                    await session.commit()
            except Exception:
                if hasattr(session, "rollback"):
                    try:
                        await session.rollback()
                    except Exception:
                        pass

        return summary

    async def sync_all_sources(
        self,
        session: AsyncSession | None = None,
        limit: int | None = None,
    ) -> SyncRunSummary:
        """Fetch configured default sources (Remotive, Arbeitnow, Greenhouse), dedup, and soft-expire stale rows."""
        effective_limit = (
            limit if limit is not None else int(self.settings.INGESTION_DEFAULT_LIMIT)
        )
        if effective_limit <= 0:
            raise ValueError("limit must be >= 1")

        client_cls = _resolve_async_client_cls()
        async with client_cls(timeout=20.0) as client:
            source_fetchers: list[tuple[str, Any]] = [
                ("remotive", lambda: self.fetch_remotive(client, effective_limit)),
                ("arbeitnow", lambda: self.fetch_arbeitnow(client, effective_limit)),
            ]
            for slug in self.settings.greenhouse_slug_list:
                source_name = f"greenhouse:{slug}"
                source_fetchers.append(
                    (
                        source_name,
                        lambda s=slug: self.fetch_greenhouse_board(client, s, effective_limit),
                    )
                )
            return await self._run_sources_sync(source_fetchers, session=session)

    async def sync_extended_sources(
        self,
        session: AsyncSession | None = None,
        limit: int | None = None,
        include_internships: bool = True,
        lever_slugs: list[str] | tuple[str, ...] | None = None,
        ashby_slugs: list[str] | tuple[str, ...] | None = None,
        extra_greenhouse_slugs: list[str] | tuple[str, ...] | None = None,
    ) -> SyncRunSummary:
        """Sync extended zero-auth ATS feeds (Remotive, Arbeitnow, Greenhouse+, Lever, Ashby)."""
        effective_limit = (
            limit if limit is not None else int(self.settings.INGESTION_DEFAULT_LIMIT)
        )
        if effective_limit <= 0:
            raise ValueError("limit must be >= 1")

        client_cls = _resolve_async_client_cls()
        async with client_cls(timeout=20.0) as client:
            source_fetchers = self._build_extended_fetchers(
                client,
                effective_limit,
                include_internships=include_internships,
                lever_slugs=lever_slugs,
                ashby_slugs=ashby_slugs,
                extra_greenhouse_slugs=extra_greenhouse_slugs,
            )
            return await self._run_sources_sync(source_fetchers, session=session)

    async def sync(
        self,
        session: AsyncSession | None = None,
        limit: int | None = None,
    ) -> SyncRunSummary:
        """Alias for sync_all_sources."""
        return await self.sync_all_sources(session=session, limit=limit)


async def _run_sync_with_optional_db(
    runner: Any,
    session: AsyncSession | None = None,
    strict_db: bool = False,
) -> SyncRunSummary:
    if session is not None:
        return await runner(session)

    session_factory = None
    db_reachable = False
    probe_exc: Exception | None = None
    try:
        session_factory = get_session_factory()

        async def _ping() -> None:
            async with session_factory() as probe_session:
                await probe_session.execute(text("SELECT 1"))

        await asyncio.wait_for(_ping(), timeout=2.5)
        db_reachable = True
    except Exception as exc:
        probe_exc = exc
        db_reachable = False

    if not db_reachable:
        if strict_db and probe_exc is not None:
            raise probe_exc
        return await runner(None)

    assert session_factory is not None
    async with session_factory() as owned_session:
        return await runner(owned_session)


async def sync_jobs(
    session: AsyncSession | None = None,
    limit: int | None = None,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    strict_db: bool = False,
) -> SyncRunSummary:
    """Convenience entrypoint for running a full multi-source ingestion sync."""
    service = IngestionService(settings=settings, llm_client=llm_client)
    return await _run_sync_with_optional_db(
        lambda s: service.sync_all_sources(session=s, limit=limit),
        session=session,
        strict_db=strict_db,
    )


async def sync_extended_jobs(
    session: AsyncSession | None = None,
    limit: int | None = None,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    strict_db: bool = False,
    include_internships: bool = True,
) -> SyncRunSummary:
    """Convenience entrypoint for syncing extended ATS feeds including Lever and Ashby."""
    service = IngestionService(settings=settings, llm_client=llm_client)
    return await _run_sync_with_optional_db(
        lambda s: service.sync_extended_sources(
            session=s, limit=limit, include_internships=include_internships
        ),
        session=session,
        strict_db=strict_db,
    )


run_ingestion_sync = sync_jobs

__all__ = [
    "REMOTIVE_API_URL",
    "REMOTIVE_EXTENDED_API_URL",
    "ARBEITNOW_API_URL",
    "GREENHOUSE_API_URL_TEMPLATE",
    "LEVER_API_URL_TEMPLATE",
    "ASHBY_API_URL_TEMPLATE",
    "EXTENDED_GREENHOUSE_SLUGS",
    "DEFAULT_LEVER_SLUGS",
    "DEFAULT_ASHBY_SLUGS",
    "USD_TO_INR_RATE",
    "AsyncClient",
    "IngestionService",
    "clean_html",
    "strip_html",
    "extract_skills",
    "infer_role_type",
    "infer_experience_level",
    "parse_salary_to_inr",
    "is_tech_role",
    "compute_job_content_hash",
    "build_embedding_text",
    "sync_jobs",
    "sync_extended_jobs",
    "run_ingestion_sync",
]
