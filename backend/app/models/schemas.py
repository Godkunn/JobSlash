"""Complete Pydantic v2 schemas for JobSlash API, Tools, Agent Trace, Memory, and Search."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

RoleType = Literal["internship", "full_time", "contract"]
ExperienceLevel = Literal["intern", "junior", "mid", "senior"]
FeedbackAction = Literal["view", "save", "dismiss", "apply_click"]
EvalMode = Literal["mock", "live"]
SearchMode = Literal["hybrid", "vector"]


class ScoreBreakdown(BaseModel):
    """Transparent hybrid ranking signal breakdown for a returned job."""

    model_config = ConfigDict(from_attributes=True)

    dense_rank: Optional[int] = None
    sparse_rank: Optional[int] = None
    rrf_score: float = 0.0
    rrf_norm: float = 0.0
    recency_boost: float = 0.0
    skill_overlap: float = 0.0
    affinity_boost: float = 0.0
    final_score: float = 0.0
    latency_ms: float = 0.0


class JobBase(BaseModel):
    """Shared job fields across seed, ingestion, search, and API layers."""

    model_config = ConfigDict(from_attributes=True)

    external_id: str
    source: str
    title: str
    company: str
    location: Optional[str] = None
    is_remote: bool = False
    role_type: Optional[RoleType] = None
    experience_level: Optional[ExperienceLevel] = None
    salary_min_inr: Optional[int] = Field(default=None, ge=0)
    salary_max_inr: Optional[int] = Field(default=None, ge=0)
    salary_raw: Optional[str] = None
    skills: list[str] = Field(default_factory=list)
    description: Optional[str] = None
    apply_url: Optional[str] = None
    posted_at: Optional[datetime] = None
    is_active: bool = True

    @model_validator(mode="after")
    def _validate_salary_range(self) -> JobBase:
        if (
            self.salary_min_inr is not None
            and self.salary_max_inr is not None
            and self.salary_max_inr < self.salary_min_inr
        ):
            raise ValueError("salary_max_inr must be >= salary_min_inr")
        return self


class JobCard(JobBase):
    """Hydrated job result card returned by search and listing endpoints."""

    id: UUID
    matched_skills: list[str] = Field(default_factory=list)
    score_breakdown: Optional[ScoreBreakdown] = None


class JobListResponse(BaseModel):
    """Paginated or filtered list of active jobs."""

    model_config = ConfigDict(from_attributes=True)

    jobs: list[JobCard] = Field(default_factory=list)
    total: int = 0
    latency_ms: float = 0.0


class SyncRunSummary(BaseModel):
    """Metrics summary for an ingestion synchronization run."""

    model_config = ConfigDict(from_attributes=True)

    id: Optional[UUID] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    status: Literal["running", "success", "completed", "partial", "failed"] = "success"
    sources_attempted: list[str] = Field(default_factory=list)
    sources_succeeded: list[str] = Field(default_factory=list)
    sources_failed: list[str] = Field(default_factory=list)
    jobs_fetched: int = 0
    jobs_inserted: int = 0
    jobs_updated: int = 0
    jobs_unchanged: int = 0
    jobs_expired: int = 0
    embedding_calls_made: int = 0
    embedding_calls_saved: int = 0
    error_summary: Optional[str] = None


class SearchQuery(BaseModel):
    """Parameterized query specification for hybrid/vector search."""

    model_config = ConfigDict(from_attributes=True)

    query: str = ""
    user_id: Optional[UUID] = None
    is_remote: Optional[bool] = None
    experience_level: Optional[ExperienceLevel] = None
    role_type: Optional[RoleType] = None
    min_salary_inr: Optional[int] = Field(default=None, ge=0)
    location: Optional[str] = None
    excluded_companies: list[str] = Field(default_factory=list)
    excluded_keywords: list[str] = Field(default_factory=list)
    user_skills: list[str] = Field(default_factory=list)
    limit: int = Field(default=10, ge=1, le=100)
    search_mode: SearchMode = "hybrid"


class SearchResponse(BaseModel):
    """Search response containing ranked job cards and execution metadata."""

    model_config = ConfigDict(from_attributes=True)

    jobs: list[JobCard] = Field(default_factory=list)
    total: int = 0
    latency_ms: float = 0.0
    search_mode: SearchMode = "hybrid"
    query: str = ""


class UserPreferences(BaseModel):
    """Persistent long-term user preference profile."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    target_roles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    preferred_locations: list[str] = Field(default_factory=list)
    prefer_remote: Optional[bool] = None
    min_salary_inr: Optional[int] = Field(default=None, ge=0)
    experience_level: Optional[ExperienceLevel] = None
    excluded_keywords: list[str] = Field(default_factory=list)
    excluded_companies: list[str] = Field(default_factory=list)
    notes: str = ""
    updated_at: Optional[datetime] = None


class UserPreferencesUpdate(BaseModel):
    """Partial update payload for user preferences (supports nullable prefer_remote)."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    target_roles: Optional[list[str]] = None
    skills: Optional[list[str]] = None
    preferred_locations: Optional[list[str]] = None
    prefer_remote: Optional[bool] = None
    min_salary_inr: Optional[int] = Field(default=None, ge=0)
    experience_level: Optional[ExperienceLevel] = None
    excluded_keywords: Optional[list[str]] = None
    excluded_companies: Optional[list[str]] = None
    notes: Optional[str] = None


class FeedbackRequest(BaseModel):
    """Request payload for logging user-job interaction feedback."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    user_id: UUID
    action: FeedbackAction


class FeedbackResponse(BaseModel):
    """Response payload for recorded user-job interaction feedback."""

    model_config = ConfigDict(from_attributes=True)

    status: str = "ok"
    user_id: UUID
    job_id: UUID
    action: FeedbackAction
    created_at: Optional[datetime] = None


class AgentTrace(BaseModel):
    """Transparent under-the-hood execution trace for an assistant chat turn."""

    model_config = ConfigDict(from_attributes=True)

    tools_called: list[str] = Field(default_factory=list)
    extracted_filters: dict[str, Any] = Field(default_factory=dict)
    memory_updated: bool = False
    latency_ms: float = 0.0
    retrieval_latency_ms: float = 0.0
    validation_retries: int = 0


class ChatRequest(BaseModel):
    """Request payload for POST /api/chat."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    message: str = Field(..., min_length=1, max_length=4000)
    conversation_id: Optional[UUID] = None


class ChatResponse(BaseModel):
    """Response payload for POST /api/chat."""

    model_config = ConfigDict(from_attributes=True)

    conversation_id: UUID
    reply: str
    jobs_returned: list[JobCard] = Field(default_factory=list)
    memory_snapshot: UserPreferences
    trace: AgentTrace


class MessageRecord(BaseModel):
    """Persisted message row inside a conversation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    role: Literal["user", "assistant", "system", "tool"]
    content: str
    trace_json: Optional[dict[str, Any]] = None
    created_at: datetime


class ConversationDetail(BaseModel):
    """Full conversation history and rolling summary returned by GET /api/conversations/{id}."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    title: str = "New Search"
    summary: str = ""
    created_at: datetime
    updated_at: datetime
    messages: list[MessageRecord] = Field(default_factory=list)


class SystemStatsResponse(BaseModel):
    """Observability and index health metrics returned by GET /api/system/stats."""

    model_config = ConfigDict(from_attributes=True)

    status: str = "ok"
    active_jobs_count: int = 0
    total_jobs_count: int = 0
    expired_jobs_count: int = 0
    total_users_count: int = 0
    total_conversations_count: int = 0
    embedding_calls_saved_total: int = 0
    sources_breakdown: dict[str, int] = Field(default_factory=dict)
    last_sync: Optional[SyncRunSummary] = None
    recent_syncs: list[SyncRunSummary] = Field(default_factory=list)
    eval_report: Optional[dict[str, Any]] = None


# =============================================================================
# 5 Strict Pydantic Tool Schemas (extra="forbid" for ValidationError retries)
# =============================================================================


class SearchJobsArgs(BaseModel):
    """Strict arguments for the search_jobs agent tool."""

    model_config = ConfigDict(extra="forbid")

    query: Optional[str] = None
    semantic_query: Optional[str] = None
    role_type: Optional[RoleType] = None
    experience_level: Optional[ExperienceLevel] = None
    location: Optional[str] = None
    is_remote: Optional[bool] = None
    min_salary_inr: Optional[int] = Field(default=None, ge=0)
    excluded_keywords: list[str] = Field(default_factory=list)
    excluded_companies: list[str] = Field(default_factory=list)
    limit: int = Field(default=5, ge=1, le=50)

    @property
    def effective_query(self) -> str:
        if self.semantic_query is not None and self.semantic_query.strip():
            return self.semantic_query.strip()
        if self.query is not None:
            return self.query.strip()
        return ""


class GetJobDetailsArgs(BaseModel):
    """Strict arguments for the get_job_details agent tool."""

    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(..., min_length=1)


class UpdateUserPreferencesArgs(BaseModel):
    """Strict arguments for the update_user_preferences agent tool."""

    model_config = ConfigDict(extra="forbid")

    target_roles: Optional[list[str]] = None
    skills: Optional[list[str]] = None
    preferred_locations: Optional[list[str]] = None
    prefer_remote: Optional[bool] = None
    min_salary_inr: Optional[int] = Field(default=None, ge=0)
    experience_level: Optional[ExperienceLevel] = None
    excluded_keywords: Optional[list[str]] = None
    excluded_companies: Optional[list[str]] = None
    notes: Optional[str] = None


class CompareJobsArgs(BaseModel):
    """Strict arguments for the compare_jobs agent tool."""

    model_config = ConfigDict(extra="forbid")

    job_ids: list[str] = Field(..., min_length=2, max_length=5)


class RecordFeedbackArgs(BaseModel):
    """Strict arguments for the record_feedback agent tool."""

    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(..., min_length=1)
    action: Optional[FeedbackAction] = None
    event_type: Optional[FeedbackAction] = None

    @model_validator(mode="after")
    def _ensure_action(self) -> RecordFeedbackArgs:
        chosen = self.action or self.event_type
        if chosen is None:
            raise ValueError("action is required ('view', 'save', 'dismiss', or 'apply_click')")
        self.action = chosen
        return self


# =============================================================================
# Privacy-First LaTeX Resume Refiner & Safe Job Hunter / Tracker Schemas
# =============================================================================

ApplicationStatus = Literal["saved", "tailored", "applied", "interviewing", "offer"]


class StripPiiRequest(BaseModel):
    """Request payload for stripping personal header & PII from raw LaTeX resume."""

    model_config = ConfigDict(from_attributes=True)

    raw_latex: str = Field(..., min_length=1)


class StripPiiResponse(BaseModel):
    """Result of local-first LaTeX PII stripping before any LLM invocation."""

    model_config = ConfigDict(from_attributes=True)

    sanitized_latex: str
    preserved_header: str
    stripped_items: dict[str, int] = Field(default_factory=dict)
    extracted_skills: list[str] = Field(default_factory=list)
    target_roles: list[str] = Field(default_factory=list)
    experience_level: ExperienceLevel = "intern"


class SampleResumeResponse(BaseModel):
    """Clean sample Indian CS / Backend Intern LaTeX resume with synthetic PII header."""

    model_config = ConfigDict(from_attributes=True)

    sample_latex: str
    note: str = ""


class ResumeRefineRequest(BaseModel):
    """Request payload for JD-tailored LaTeX resume upgrade with privacy shield."""

    model_config = ConfigDict(from_attributes=True)

    raw_latex: str = Field(..., min_length=1)
    job_id: Optional[UUID] = None
    job_title: Optional[str] = None
    company: Optional[str] = None
    job_description: Optional[str] = None
    job_skills: list[str] = Field(default_factory=list)
    user_id: Optional[UUID] = None
    sync_skills_to_memory: bool = False


class ScreeningQA(BaseModel):
    """Tailored screening question & answer generated from sanitized resume + JD."""

    model_config = ConfigDict(from_attributes=True)

    question: str
    answer: str


class ResumeRefineResponse(BaseModel):
    """Full ATS comparison, anonymized tailored LaTeX, restored LaTeX, and application kit."""

    model_config = ConfigDict(from_attributes=True)

    sanitized_latex: str
    preserved_header: str
    stripped_items: dict[str, int] = Field(default_factory=dict)
    tailored_latex: str
    restored_latex: str
    match_score_before: float = Field(ge=0.0, le=100.0)
    match_score_after: float = Field(ge=0.0, le=100.0)
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    added_keywords: list[str] = Field(default_factory=list)
    extracted_skills: list[str] = Field(default_factory=list)
    target_roles: list[str] = Field(default_factory=list)
    experience_level: ExperienceLevel = "intern"
    cover_note: str = ""
    screening_answers: list[ScreeningQA] = Field(default_factory=list)
    changes_summary: list[str] = Field(default_factory=list)
    mode: EvalMode = "mock"


class HuntPlatformLink(BaseModel):
    """Safe browser deep-link URL for hunting jobs without credential risk."""

    model_config = ConfigDict(from_attributes=True)

    platform: str
    url: str
    description: str = ""
    safety_note: str = ""


class HunterScanRequest(BaseModel):
    """Request payload for multi-source job hunt + safe platform deep-link generation."""

    model_config = ConfigDict(from_attributes=True)

    user_id: Optional[UUID] = None
    query: str = ""
    role_type: Optional[RoleType] = "internship"
    experience_level: Optional[ExperienceLevel] = None
    is_remote: Optional[bool] = None
    location: Optional[str] = None
    skills: list[str] = Field(default_factory=list)
    raw_latex: Optional[str] = None
    fetch_live: bool = False
    limit: int = Field(default=20, ge=1, le=100)


class HunterScanResponse(BaseModel):
    """Matched jobs, optional live feed telemetry, and safe browser deep-link URLs."""

    model_config = ConfigDict(from_attributes=True)

    jobs: list[JobCard] = Field(default_factory=list)
    total: int = 0
    live_jobs_fetched: int = 0
    live_sources_used: list[str] = Field(default_factory=list)
    live_fallback_reason: Optional[str] = None
    platform_links: list[HuntPlatformLink] = Field(default_factory=list)
    safety_notice: str = ""
    effective_skills: list[str] = Field(default_factory=list)
    latency_ms: float = 0.0


class TrackerItem(BaseModel):
    """Application Tracker entry storing status, apply link, tailored LaTeX, and cover note."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    job_id: Optional[UUID] = None
    title: str
    company: str
    location: Optional[str] = None
    is_remote: bool = False
    role_type: Optional[RoleType] = None
    source: str = "manual"
    apply_url: Optional[str] = None
    status: ApplicationStatus = "saved"
    match_score_before: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    match_score_after: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    tailored_latex: str = ""
    restored_latex: str = ""
    cover_note: str = ""
    screening_answers: list[ScreeningQA] = Field(default_factory=list)
    notes: str = ""
    created_at: datetime
    updated_at: datetime


class AutoPrepareRequest(BaseModel):
    """Request payload for batch-tailoring LaTeX resumes & cover notes for top N matching jobs."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    raw_latex: str = Field(..., min_length=1)
    job_ids: list[UUID] = Field(default_factory=list)
    query: str = ""
    role_type: Optional[RoleType] = "internship"
    experience_level: Optional[ExperienceLevel] = None
    is_remote: Optional[bool] = None
    location: Optional[str] = None
    skills: list[str] = Field(default_factory=list)
    top_n: int = Field(default=5, ge=1, le=20)
    fetch_live: bool = False


class AutoPrepareResponse(BaseModel):
    """Summary and created/updated tracker items from batch auto-prepare."""

    model_config = ConfigDict(from_attributes=True)

    prepared_count: int = 0
    items: list[TrackerItem] = Field(default_factory=list)
    stripped_items: dict[str, int] = Field(default_factory=dict)
    safety_notice: str = ""


class TrackerCreateRequest(BaseModel):
    """Create or save an application item in the user's Application Tracker."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    job_id: Optional[UUID] = None
    title: str = Field(..., min_length=1)
    company: str = Field(..., min_length=1)
    location: Optional[str] = None
    is_remote: bool = False
    role_type: Optional[RoleType] = None
    source: str = "manual"
    apply_url: Optional[str] = None
    status: ApplicationStatus = "saved"
    match_score_before: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    match_score_after: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    tailored_latex: str = ""
    restored_latex: str = ""
    cover_note: str = ""
    screening_answers: list[ScreeningQA] = Field(default_factory=list)
    notes: str = ""


class TrackerUpdateRequest(BaseModel):
    """Partial update payload for an Application Tracker item."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    user_id: Optional[UUID] = None
    status: Optional[ApplicationStatus] = None
    notes: Optional[str] = None
    tailored_latex: Optional[str] = None
    cover_note: Optional[str] = None


class TrackerListResponse(BaseModel):
    """All tracked applications for a user along with status breakdown counts."""

    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    items: list[TrackerItem] = Field(default_factory=list)
    total: int = 0
    status_counts: dict[str, int] = Field(default_factory=dict)


class TrackerDeleteResponse(BaseModel):
    """Confirmation payload after deleting a tracker item."""

    model_config = ConfigDict(from_attributes=True)

    status: str = "deleted"
    id: UUID


__all__ = [
    "RoleType",
    "ExperienceLevel",
    "FeedbackAction",
    "EvalMode",
    "SearchMode",
    "ApplicationStatus",
    "ScoreBreakdown",
    "JobBase",
    "JobCard",
    "JobListResponse",
    "SyncRunSummary",
    "SearchQuery",
    "SearchResponse",
    "UserPreferences",
    "UserPreferencesUpdate",
    "FeedbackRequest",
    "FeedbackResponse",
    "AgentTrace",
    "ChatRequest",
    "ChatResponse",
    "MessageRecord",
    "ConversationDetail",
    "SystemStatsResponse",
    "SearchJobsArgs",
    "GetJobDetailsArgs",
    "UpdateUserPreferencesArgs",
    "CompareJobsArgs",
    "RecordFeedbackArgs",
    "StripPiiRequest",
    "StripPiiResponse",
    "SampleResumeResponse",
    "ResumeRefineRequest",
    "ScreeningQA",
    "ResumeRefineResponse",
    "HuntPlatformLink",
    "HunterScanRequest",
    "HunterScanResponse",
    "TrackerItem",
    "AutoPrepareRequest",
    "AutoPrepareResponse",
    "TrackerCreateRequest",
    "TrackerUpdateRequest",
    "TrackerListResponse",
    "TrackerDeleteResponse",
]
