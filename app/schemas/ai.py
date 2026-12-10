from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class OrchestrateRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000, description="User query in Hindi or English")
    thread_id: Optional[str] = Field(
        default=None,
        min_length=4,
        max_length=80,
        pattern=r"^[a-zA-Z0-9_-]+$",
        description="Optional LangGraph conversation thread ID for stateful continuation",
    )
    requested_module: Optional[str] = Field(
        default=None,
        max_length=60,
        description="Optional explicit AI workflow module target",
    )
    response_mode: Literal["direct", "simple_explanation"] = Field(
        default="direct",
        description="First-turn concise direct answer or follow-up simple explanation with examples",
    )

    @field_validator("query")
    @classmethod
    def _strip_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("query must not be blank")
        return cleaned


class OrchestrateResponse(BaseModel):
    execution_id: str
    thread_id: str
    workflow: str
    intent: str
    language: str
    status: str
    response_mode: str = "direct"
    offer_simple_explanation: bool = False
    requires_human_approval: bool
    response: str
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    trace_steps: List[str] = Field(default_factory=list)
    latency_ms: int
    provider_used: str
    model_used: str


class FeedbackRequest(BaseModel):
    execution_id: str = Field(..., min_length=4, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    rating: Literal[1, 5]
    comment: str = Field(default="", max_length=500)


class ModuleToggleRequest(BaseModel):
    is_enabled: Optional[bool] = None
    requires_human_approval: Optional[bool] = None
    primary_provider: Optional[Literal["gemini", "openai"]] = None
    model_tier: Optional[Literal["chat", "complex", "embedding", "rerank"]] = None


class VerifyDocumentRequest(BaseModel):
    approve: bool
    notes: str = Field(default="", max_length=1000)


class AnalyzeDocumentTextRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    raw_text: str = Field(..., min_length=10, max_length=50000)
    document_id: Optional[int] = None


class CompareDocumentsRequest(BaseModel):
    document_ids: List[int] = Field(..., min_length=2, max_length=6)
    question: str = Field(..., min_length=3, max_length=1000)


class RecruitmentCategoryRow(BaseModel):
    category: str = Field(..., min_length=1, max_length=40)
    cutoff: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    vacancies: Optional[int] = Field(default=None, ge=0, le=1000000)
    selected: Optional[int] = Field(default=None, ge=0, le=1000000)
    year: Optional[int] = Field(default=None, ge=1990, le=2100)


class RecruitmentAnalysisRequest(BaseModel):
    exam_name: str = Field(default="UPPSC Recruitment Dataset", min_length=2, max_length=200)
    recruitment_year: Optional[int] = Field(default=None, ge=1990, le=2100)
    stage: str = Field(default="", max_length=40)
    raw_text: str = Field(default="", max_length=20000)
    rows: List[RecruitmentCategoryRow] = Field(default_factory=list)


class GrievanceDraftRequest(BaseModel):
    description: str = Field(..., min_length=10, max_length=6000)


class ReviewDecisionRequest(BaseModel):
    approve: bool
    notes: str = Field(default="", max_length=1000)


class ContentDraftRequest(BaseModel):
    task: str = Field(..., min_length=3, max_length=60)
    tone: str = Field(default="institutional", max_length=40)
    title: str = Field(default="", max_length=200)
    source_text: str = Field(..., min_length=5, max_length=15000)


class PetitionDraftRequest(BaseModel):
    topic: str = Field(..., min_length=4, max_length=200)
    addressed_to: str = Field(default="UPPSC & State Government", min_length=2, max_length=160)


class NewsMonitorItem(BaseModel):
    title: str = Field(..., min_length=3, max_length=240)
    content: str = Field(..., min_length=10, max_length=10000)
    authority: str = Field(default="Official Source", max_length=150)
    url: str = Field(default="", max_length=500)


class NewsMonitorRequest(BaseModel):
    updates: List[NewsMonitorItem] = Field(..., min_length=1, max_length=10)
