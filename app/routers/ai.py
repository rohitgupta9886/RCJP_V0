from __future__ import annotations

import hashlib
import json
from typing import Iterator, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy.orm import Session, sessionmaker

from app.ai.orchestrator import AIOrchestrator, WORKFLOW_MODULES
from app.ai.providers import ModelProviderService
from app.ai.rag.ingestion import KnowledgeCentreService
from app.ai.rag.retrieval import retrieve_verified_chunks
from app.ai.workflows import (
    CONTENT_TASKS,
    CONTENT_TONES,
    ContentAssistantGraph,
    DocumentAnalyzerGraph,
    GrievanceAssistantGraph,
    NewsMonitorGraph,
    PetitionAssistantGraph,
    RecruitmentAnalyzerGraph,
    build_memorandum_pdf_bytes,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    ADMIN_ROLES,
    EDITOR_ROLES,
    REVIEWER_ROLES,
    UserRole,
    rate_limiter,
    role_in,
    sanitize_plain_text,
)
from app.core.templates import get_current_user_optional
from app.models.ai import (
    AIAnalysisReport,
    AIApproval,
    AIConversation,
    AIDocument,
    AIFeedback,
    AIGrievanceDraft,
    AIMessage,
    AIModelConfiguration,
    AIUsageLog,
    AIWorkflowExecution,
)
from app.models.users import User
from app.schemas.ai import (
    AnalyzeDocumentTextRequest,
    CompareDocumentsRequest,
    ContentDraftRequest,
    FeedbackRequest,
    GrievanceDraftRequest,
    ModuleToggleRequest,
    NewsMonitorRequest,
    OrchestrateRequest,
    PetitionDraftRequest,
    RecruitmentAnalysisRequest,
    ReviewDecisionRequest,
    VerifyDocumentRequest,
)
from app.services.file_upload import FileUploadError, save_validated_upload

router = APIRouter(prefix="/api/v1/ai", tags=["AI v1"])

_STAFF_AI_ROLES = EDITOR_ROLES | REVIEWER_ROLES | ADMIN_ROLES


def _client_rate_key(request: Request, prefix: str, user: Optional[User]) -> str:
    if user is not None:
        return f"{prefix}:user:{user.id}"
    host = request.client.host if request.client else "unknown"
    return f"{prefix}:ip:{host}"


def _session_key_for_request(request: Request, user: Optional[User]) -> str:
    if user is not None:
        return f"user-{user.id}"
    raw_cookie = request.cookies.get("rcjp_csrf") or (request.client.host if request.client else "anon")
    return hashlib.sha256(raw_cookie.encode("utf-8")).hexdigest()[:32]


def _bound_session_factory(db: Session):
    return sessionmaker(autocommit=False, autoflush=False, bind=db.get_bind())


def _build_orchestrator(db: Session) -> AIOrchestrator:
    return AIOrchestrator(session_factory=_bound_session_factory(db))


def _enforce_thread_access(
    db: Session,
    *,
    thread_id: Optional[str],
    user: Optional[User],
    session_key: str,
) -> None:
    if not thread_id:
        return
    conv = db.query(AIConversation).filter(AIConversation.thread_id == thread_id).first()
    if not conv:
        return
    if conv.user_id is not None:
        is_owner = user is not None and user.id == conv.user_id
        is_admin = user is not None and role_in(user.role, ADMIN_ROLES)
        if not (is_owner or is_admin):
            raise HTTPException(status_code=403, detail="Not authorized to access this conversation thread.")
    elif conv.session_key and conv.session_key != session_key:
        if not (user is not None and role_in(user.role, ADMIN_ROLES)):
            raise HTTPException(status_code=403, detail="Not authorized to continue this anonymous thread.")


def _require_authenticated_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = get_current_user_optional(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user


def _require_staff_user(user: User = Depends(_require_authenticated_user)) -> User:
    if not role_in(user.role, _STAFF_AI_ROLES):
        raise HTTPException(status_code=403, detail="Staff, reviewer, editor, or admin role required.")
    return user


def _require_reviewer_user(user: User = Depends(_require_authenticated_user)) -> User:
    if not role_in(user.role, REVIEWER_ROLES | ADMIN_ROLES):
        raise HTTPException(status_code=403, detail="Legal reviewer or administrator role required.")
    return user


def _require_admin_user(user: User = Depends(_require_authenticated_user)) -> User:
    if not role_in(user.role, ADMIN_ROLES):
        raise HTTPException(status_code=403, detail="Administrator role required.")
    return user


def _http_status_for_orchestrator_result(res: dict) -> int:
    if res.get("status") != "rejected":
        return 200
    steps = " ".join(res.get("trace_steps", []))
    reason = res.get("response", "").lower()
    if "not authorized" in reason or "forbidden" in steps:
        return 403
    if "disabled" in reason or "disabled" in steps:
        return 503
    return 400


# ==============================================================================
# PHASE 1: FOUNDATION ORCHESTRATOR, STREAMING, HISTORY & FEEDBACK
# ==============================================================================


@router.get("/health")
def ai_health(db: Session = Depends(get_db)):
    settings = get_settings()
    providers = ModelProviderService()
    configured = providers.configured_providers()
    enabled_modules = (
        db.query(AIModelConfiguration)
        .filter(AIModelConfiguration.is_enabled.is_(True))
        .count()
    )
    return {
        "ai_enabled": settings.AI_ENABLED,
        "primary_provider": settings.AI_PRIMARY_PROVIDER,
        "fallback_provider": settings.AI_FALLBACK_PROVIDER,
        "providers_configured": configured,
        "enabled_modules_count": enabled_modules,
        "supported_modules": sorted(WORKFLOW_MODULES),
        "phase": "phase_8_complete",
    }


@router.get("/modules")
def list_ai_modules(db: Session = Depends(get_db)):
    rows = db.query(AIModelConfiguration).order_by(AIModelConfiguration.id.asc()).all()
    return [
        {
            "module_name": row.module_name,
            "display_name": row.display_name,
            "is_enabled": row.is_enabled,
            "primary_provider": row.primary_provider,
            "model_tier": row.model_tier,
            "requires_human_approval": row.requires_human_approval,
        }
        for row in rows
    ]


@router.post("/orchestrate")
def orchestrate_request(
    payload: OrchestrateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not rate_limiter.is_allowed(_client_rate_key(request, "ai-orchestrate", user), limit=30, window_seconds=60):
        raise HTTPException(status_code=429, detail="AI rate limit exceeded. Please retry in a minute.")

    if payload.requested_module and payload.requested_module.strip().lower() not in WORKFLOW_MODULES:
        raise HTTPException(status_code=422, detail=f"Unknown AI module '{payload.requested_module}'.")

    session_key = _session_key_for_request(request, user)
    _enforce_thread_access(db, thread_id=payload.thread_id, user=user, session_key=session_key)

    orchestrator = _build_orchestrator(db)
    res = orchestrator.run(
        db,
        query=payload.query,
        user_id=user.id if user else None,
        user_role=user.role if user else UserRole.PUBLIC_VISITOR.value,
        thread_id=payload.thread_id,
        requested_module=payload.requested_module,
        response_mode=payload.response_mode,
        session_key=session_key,
    )
    status_code = _http_status_for_orchestrator_result(res)
    return JSONResponse(status_code=status_code, content=res)


@router.post("/stream")
def stream_orchestration(
    payload: OrchestrateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not rate_limiter.is_allowed(_client_rate_key(request, "ai-stream", user), limit=20, window_seconds=60):
        raise HTTPException(status_code=429, detail="AI streaming rate limit exceeded.")

    if payload.requested_module and payload.requested_module.strip().lower() not in WORKFLOW_MODULES:
        raise HTTPException(status_code=422, detail=f"Unknown AI module '{payload.requested_module}'.")

    session_key = _session_key_for_request(request, user)
    _enforce_thread_access(db, thread_id=payload.thread_id, user=user, session_key=session_key)

    orchestrator = _build_orchestrator(db)

    def _event_generator() -> Iterator[str]:
        for evt in orchestrator.stream_events(
            db,
            query=payload.query,
            user_id=user.id if user else None,
            user_role=user.role if user else UserRole.PUBLIC_VISITOR.value,
            thread_id=payload.thread_id,
            requested_module=payload.requested_module,
            response_mode=payload.response_mode,
        ):
            event_name = evt.get("event", "message")
            yield f"event: {event_name}\ndata: {json.dumps(evt, ensure_ascii=False)}\n\n"

    return StreamingResponse(_event_generator(), media_type="text/event-stream")


@router.get("/conversations")
def list_user_conversations(
    user: User = Depends(_require_authenticated_user),
    db: Session = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=100),
):
    rows = (
        db.query(AIConversation)
        .filter(AIConversation.user_id == user.id, AIConversation.is_archived.is_(False))
        .order_by(AIConversation.updated_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "thread_id": row.thread_id,
            "title": row.title,
            "language": row.language,
            "active_module": row.active_module,
            "updated_at": row.updated_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/conversations/{thread_id}")
def get_conversation_detail(
    thread_id: str,
    user: User = Depends(_require_authenticated_user),
    db: Session = Depends(get_db),
):
    conv = db.query(AIConversation).filter(AIConversation.thread_id == thread_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    is_owner = conv.user_id == user.id
    is_admin = role_in(user.role, ADMIN_ROLES)
    if not (is_owner or is_admin):
        raise HTTPException(status_code=403, detail="Not authorized to access this conversation.")

    messages = (
        db.query(AIMessage)
        .filter(AIMessage.conversation_id == conv.id)
        .order_by(AIMessage.id.asc())
        .all()
    )
    return {
        "thread_id": conv.thread_id,
        "title": conv.title,
        "language": conv.language,
        "active_module": conv.active_module,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "intent": m.intent,
                "citations": m.citations,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
    }


@router.post("/feedback")
def submit_ai_feedback(
    payload: FeedbackRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    exec_row = (
        db.query(AIWorkflowExecution)
        .filter(AIWorkflowExecution.execution_id == payload.execution_id)
        .first()
    )
    if not exec_row:
        raise HTTPException(status_code=404, detail="AI execution not found.")
    if exec_row.user_id is not None:
        is_owner = user is not None and user.id == exec_row.user_id
        is_admin = user is not None and role_in(user.role, ADMIN_ROLES)
        if not (is_owner or is_admin):
            raise HTTPException(status_code=403, detail="Not authorized to submit feedback for this execution.")

    fb = AIFeedback(
        execution_id=payload.execution_id,
        user_id=user.id if user else None,
        rating=payload.rating,
        comment=sanitize_plain_text(payload.comment)[:500],
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return {"id": fb.id, "execution_id": fb.execution_id, "rating": fb.rating, "status": "recorded"}


# ==============================================================================
# PHASE 2: RAG KNOWLEDGE CENTRE & VERIFIED DOCUMENT SEARCH
# ==============================================================================


@router.get("/search")
def search_verified_legal_documents(
    q: str = Query(..., min_length=2, max_length=300),
    doc_type: Optional[str] = Query(default=None, max_length=60),
    limit: int = Query(default=6, ge=1, le=20),
    db: Session = Depends(get_db),
):
    types_filter = [doc_type] if doc_type else None
    results = retrieve_verified_chunks(db, query=q, document_types=types_filter, top_k=limit)
    return {"query": q, "count": len(results), "results": results}


@router.get("/knowledge/documents")
def list_knowledge_documents(
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    is_staff = user is not None and role_in(user.role, _STAFF_AI_ROLES)
    query = db.query(AIDocument)
    if not is_staff:
        query = query.filter(AIDocument.is_verified.is_(True), AIDocument.status == "indexed")
    rows = query.order_by(AIDocument.created_at.desc()).all()
    return [
        {
            "id": d.id,
            "slug": d.slug,
            "title": d.title,
            "document_type": d.document_type,
            "issuing_authority": d.issuing_authority,
            "recruitment_name": d.recruitment_name,
            "case_number": d.case_number,
            "legal_nature": d.legal_nature,
            "official_url": d.official_url,
            "status": d.status,
            "is_verified": d.is_verified,
        }
        for d in rows
    ]


@router.post("/knowledge/documents")
async def upload_knowledge_document(
    title: str = Form(..., min_length=2, max_length=300),
    document_type: str = Form(..., min_length=2, max_length=80),
    issuing_authority: str = Form(..., min_length=2, max_length=180),
    recruitment_name: str = Form(""),
    case_number: str = Form(""),
    court_name: str = Form(""),
    official_url: str = Form(""),
    legal_nature: str = Form("informational"),
    raw_text: str = Form(""),
    file: Optional[UploadFile] = File(default=None),
    user: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    storage_path = ""
    pdf_bytes: Optional[bytes] = None

    if file and file.filename:
        try:
            storage_path, _orig = await save_validated_upload(file, subdir="ai_knowledge")
        except FileUploadError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        settings = get_settings()
        saved_file = (settings.UPLOAD_DIR / storage_path).resolve()
        pdf_bytes = saved_file.read_bytes()
    elif not raw_text.strip():
        raise HTTPException(status_code=400, detail="Provide either a validated PDF file or document text.")

    svc = KnowledgeCentreService()
    try:
        doc, ver, note = svc.ingest_text_or_pdf(
            db,
            title=title,
            document_type=document_type,
            issuing_authority=issuing_authority,
            uploaded_by_id=user.id,
            recruitment_name=recruitment_name,
            case_number=case_number,
            court_name=court_name,
            official_url=official_url,
            legal_nature=legal_nature,
            raw_text=raw_text,
            pdf_bytes=pdf_bytes,
            storage_path=storage_path,
            auto_verify=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "document_id": doc.id,
        "slug": doc.slug,
        "status": doc.status,
        "is_verified": doc.is_verified,
        "page_count": ver.page_count,
        "used_ocr": ver.used_ocr,
        "extraction_note": note,
    }


@router.post("/knowledge/documents/{doc_id}/verify")
def verify_knowledge_document(
    doc_id: int,
    payload: VerifyDocumentRequest,
    reviewer: User = Depends(_require_reviewer_user),
    db: Session = Depends(get_db),
):
    svc = KnowledgeCentreService()
    try:
        doc = svc.verify_document(
            db,
            doc_id=doc_id,
            reviewer_id=reviewer.id,
            approve=payload.approve,
            notes=payload.notes,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"document_id": doc.id, "status": doc.status, "is_verified": doc.is_verified}


@router.post("/knowledge/documents/{doc_id}/index")
def index_knowledge_document(
    doc_id: int,
    _staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    svc = KnowledgeCentreService()
    try:
        return svc.index_document(db, doc_id=doc_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/knowledge/documents/{doc_id}/archive")
def archive_knowledge_document(
    doc_id: int,
    _staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    svc = KnowledgeCentreService()
    try:
        doc = svc.archive_document(db, doc_id=doc_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"document_id": doc.id, "status": doc.status, "is_verified": doc.is_verified}


@router.post("/knowledge/sync-platform")
def sync_platform_knowledge_base(
    admin: User = Depends(_require_admin_user),
    db: Session = Depends(get_db),
):
    return KnowledgeCentreService().sync_platform_corpus(db, admin_user_id=admin.id)


# ==============================================================================
# PHASE 3: COURT JUDGMENT & GOVERNMENT ORDER ANALYZER
# ==============================================================================


@router.post("/documents/analyze-text")
def analyze_document_text(
    payload: AnalyzeDocumentTextRequest,
    staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    graph = DocumentAnalyzerGraph(session_factory=_bound_session_factory(db))
    return graph.start_analysis(
        user_id=staff.id,
        filename=payload.title,
        raw_text=payload.raw_text,
        document_id=payload.document_id,
    )


@router.post("/documents/analyze-file")
async def analyze_document_file(
    file: UploadFile = File(...),
    document_id: Optional[int] = Form(default=None),
    staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    try:
        storage_path, orig_name = await save_validated_upload(file, subdir="ai_analysis")
    except FileUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    settings = get_settings()
    raw_bytes = (settings.UPLOAD_DIR / storage_path).resolve().read_bytes()
    graph = DocumentAnalyzerGraph(session_factory=_bound_session_factory(db))
    return graph.start_analysis(
        user_id=staff.id,
        filename=orig_name,
        raw_bytes=raw_bytes,
        document_id=document_id,
    )


@router.post("/documents/compare")
def compare_legal_documents(
    payload: CompareDocumentsRequest,
    staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    graph = DocumentAnalyzerGraph(session_factory=_bound_session_factory(db))
    try:
        return graph.compare_documents(
            db,
            document_ids=payload.document_ids,
            question=payload.question,
            user_id=staff.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reports/{report_id}/review")
def review_ai_report(
    report_id: int,
    payload: ReviewDecisionRequest,
    reviewer: User = Depends(_require_reviewer_user),
    db: Session = Depends(get_db),
):
    report = db.query(AIAnalysisReport).filter(AIAnalysisReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="AI analysis report not found.")
    approval = (
        db.query(AIApproval)
        .filter(AIApproval.target_id == str(report_id), AIApproval.status == "pending")
        .first()
    )
    if approval and approval.thread_id:
        factory = _bound_session_factory(db)
        if report.report_type == "document_analysis":
            return DocumentAnalyzerGraph(session_factory=factory).resume_review(
                thread_id=approval.thread_id,
                approve=payload.approve,
                reviewer_id=reviewer.id,
                notes=payload.notes,
            )
        if report.report_type == "content_draft":
            return ContentAssistantGraph(session_factory=factory).resume_review(
                thread_id=approval.thread_id,
                approve=payload.approve,
                reviewer_id=reviewer.id,
                notes=payload.notes,
            )
        if report.report_type == "petition_memorandum":
            return PetitionAssistantGraph(session_factory=factory).resume_review(
                thread_id=approval.thread_id,
                approve=payload.approve,
                reviewer_id=reviewer.id,
                notes=payload.notes,
            )
        if report.report_type == "news_update":
            return NewsMonitorGraph(session_factory=factory).resume_review(
                thread_id=approval.thread_id,
                approve=payload.approve,
                reviewer_id=reviewer.id,
                notes=payload.notes,
            )

    # Non-interrupted report fallback (e.g., recruitment_analysis)
    report.approval_status = "approved" if payload.approve else "rejected"
    if approval:
        from datetime import datetime, timezone

        approval.status = "approved" if payload.approve else "rejected"
        approval.reviewer_id = reviewer.id
        approval.reviewer_notes = sanitize_plain_text(payload.notes)[:1000]
        approval.decided_at = datetime.now(timezone.utc)
    db.commit()
    return {"report_id": report.id, "approval_status": report.approval_status}


# ==============================================================================
# PHASE 4: DETERMINISTIC RECRUITMENT & MIGRATION ANALYZER
# ==============================================================================


@router.post("/recruitment/analyze")
def analyze_recruitment_metrics(
    payload: RecruitmentAnalysisRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not rate_limiter.is_allowed(_client_rate_key(request, "ai-recruitment", user), limit=20, window_seconds=60):
        raise HTTPException(status_code=429, detail="Rate limit exceeded for recruitment analyzer.")

    graph = RecruitmentAnalyzerGraph(session_factory=_bound_session_factory(db))
    res = graph.analyze(
        user_id=user.id if user else None,
        exam_name=payload.exam_name,
        recruitment_year=payload.recruitment_year,
        stage=payload.stage,
        raw_text=payload.raw_text,
        structured_rows=[r.model_dump() for r in payload.rows],
    )
    if res.get("status") == "rejected":
        raise HTTPException(status_code=400, detail=res.get("validation_error") or "Invalid recruitment data.")
    return res


# ==============================================================================
# PHASE 5: PRIVATE CANDIDATE GRIEVANCE ASSISTANT
# ==============================================================================


@router.post("/grievances/draft")
def create_ai_grievance_draft(
    payload: GrievanceDraftRequest,
    request: Request,
    user: User = Depends(_require_authenticated_user),
    db: Session = Depends(get_db),
):
    if not rate_limiter.is_allowed(_client_rate_key(request, "ai-grievance", user), limit=15, window_seconds=60):
        raise HTTPException(status_code=429, detail="Rate limit exceeded for grievance drafting.")
    graph = GrievanceAssistantGraph(session_factory=_bound_session_factory(db))
    res = graph.start_draft(user_id=user.id, raw_input=payload.description)
    if res.get("status") == "rejected":
        raise HTTPException(status_code=400, detail=res.get("rejection_reason") or "Request blocked.")
    return res


@router.get("/grievances/drafts")
def list_ai_grievance_drafts(
    user: User = Depends(_require_authenticated_user),
    db: Session = Depends(get_db),
):
    is_reviewer = role_in(user.role, REVIEWER_ROLES | ADMIN_ROLES)
    q = db.query(AIGrievanceDraft)
    if not is_reviewer:
        q = q.filter(AIGrievanceDraft.user_id == user.id)
    rows = q.order_by(AIGrievanceDraft.created_at.desc()).limit(50).all()
    return [
        {
            "id": d.id,
            "user_id": d.user_id,
            "language": d.language,
            "status": d.status,
            "missing_info": d.missing_info,
            "structured_draft": d.structured_draft,
            "created_at": d.created_at.isoformat(),
        }
        for d in rows
    ]


@router.get("/grievances/drafts/{draft_id}")
def get_ai_grievance_draft_detail(
    draft_id: int,
    user: User = Depends(_require_authenticated_user),
    db: Session = Depends(get_db),
):
    draft = db.query(AIGrievanceDraft).filter(AIGrievanceDraft.id == draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="AI grievance draft not found.")
    is_owner = draft.user_id == user.id
    is_reviewer = role_in(user.role, REVIEWER_ROLES | ADMIN_ROLES)
    if not (is_owner or is_reviewer):
        raise HTTPException(status_code=403, detail="Not authorized to access another candidate's grievance draft.")
    return {
        "id": draft.id,
        "user_id": draft.user_id,
        "language": draft.language,
        "raw_input": draft.raw_input,
        "structured_draft": draft.structured_draft,
        "missing_info": draft.missing_info,
        "status": draft.status,
    }


@router.post("/grievances/drafts/{draft_id}/review")
def review_ai_grievance_draft(
    draft_id: int,
    payload: ReviewDecisionRequest,
    reviewer: User = Depends(_require_reviewer_user),
    db: Session = Depends(get_db),
):
    draft = db.query(AIGrievanceDraft).filter(AIGrievanceDraft.id == draft_id).first()
    if not draft:
        raise HTTPException(status_code=404, detail="AI grievance draft not found.")
    app = (
        db.query(AIApproval)
        .filter(AIApproval.target_type == "grievance_draft", AIApproval.target_id == str(draft_id))
        .first()
    )
    if not app or not app.thread_id:
        raise HTTPException(status_code=409, detail="Grievance draft approval thread not found.")
    return GrievanceAssistantGraph(session_factory=_bound_session_factory(db)).resume_review(
        thread_id=app.thread_id,
        approve=payload.approve,
        reviewer_id=reviewer.id,
        notes=payload.notes,
    )


# ==============================================================================
# PHASE 6: CONTENT TRANSLATION & PETITION / MEMORANDUM ASSISTANT
# ==============================================================================


@router.post("/content/generate")
def generate_bilingual_content(
    payload: ContentDraftRequest,
    staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    if payload.task not in CONTENT_TASKS:
        raise HTTPException(status_code=422, detail=f"Unsupported content task '{payload.task}'.")
    if payload.tone not in CONTENT_TONES:
        raise HTTPException(status_code=422, detail=f"Unsupported content tone '{payload.tone}'.")
    res = ContentAssistantGraph(session_factory=_bound_session_factory(db)).start_generation(
        user_id=staff.id,
        task=payload.task,
        tone=payload.tone,
        source_text=payload.source_text,
        title=payload.title,
    )
    if res.get("status") == "rejected":
        raise HTTPException(status_code=400, detail=res.get("rejection_reason") or "Content generation blocked.")
    return res


@router.post("/petitions/memorandum")
def draft_memorandum(
    payload: PetitionDraftRequest,
    staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    return PetitionAssistantGraph(session_factory=_bound_session_factory(db)).start_draft(
        user_id=staff.id,
        topic=payload.topic,
        addressed_to=payload.addressed_to,
    )


@router.get("/petitions/memorandum/{report_id}/pdf")
def download_memorandum_pdf(
    report_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    report = (
        db.query(AIAnalysisReport)
        .filter(AIAnalysisReport.id == report_id, AIAnalysisReport.report_type == "petition_memorandum")
        .first()
    )
    if not report:
        raise HTTPException(status_code=404, detail="Memorandum draft not found.")

    user = get_current_user_optional(request, db)
    is_staff = user is not None and role_in(user.role, _STAFF_AI_ROLES)
    if report.approval_status != "approved" and not is_staff:
        raise HTTPException(status_code=403, detail="Unapproved memorandum PDFs are restricted to authorized staff.")

    pl = report.report_payload or {}
    pdf_bytes = build_memorandum_pdf_bytes(
        title=report.title,
        addressed_to=str(pl.get("addressed_to", "")),
        summary_en=report.summary_en,
        summary_hi=report.summary_hi,
        demands=list(pl.get("demands", [])),
        legal_refs=list(pl.get("legal_refs", [])),
        version=int(pl.get("version", 1)),
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="rcjp-memorandum-{report.id}.pdf"'},
    )


# ==============================================================================
# PHASE 7: UPPSC NEWS & LEGAL UPDATE MONITOR
# ==============================================================================


@router.post("/news/monitor")
def run_news_monitor(
    payload: NewsMonitorRequest,
    staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    res = NewsMonitorGraph(session_factory=_bound_session_factory(db)).check_updates(
        user_id=staff.id,
        updates=[u.model_dump() for u in payload.updates],
    )
    if res.get("status") == "rejected":
        raise HTTPException(status_code=400, detail=res.get("source_error") or "Update blocked by source security rules.")
    return res


# ==============================================================================
# ADMIN CONTROLS, APPROVAL QUEUE & TELEMETRY OVERVIEW
# ==============================================================================


@router.patch("/admin/modules/{module_name}")
def update_ai_module_config(
    module_name: str,
    payload: ModuleToggleRequest,
    _admin: User = Depends(_require_admin_user),
    db: Session = Depends(get_db),
):
    cfg = db.query(AIModelConfiguration).filter(AIModelConfiguration.module_name == module_name).first()
    if not cfg:
        raise HTTPException(status_code=404, detail=f"AI module '{module_name}' not found.")

    if payload.is_enabled is not None:
        cfg.is_enabled = payload.is_enabled
    if payload.requires_human_approval is not None:
        cfg.requires_human_approval = payload.requires_human_approval
    if payload.primary_provider is not None:
        cfg.primary_provider = payload.primary_provider
    if payload.model_tier is not None:
        cfg.model_tier = payload.model_tier

    db.commit()
    db.refresh(cfg)
    return {
        "module_name": cfg.module_name,
        "display_name": cfg.display_name,
        "is_enabled": cfg.is_enabled,
        "primary_provider": cfg.primary_provider,
        "model_tier": cfg.model_tier,
        "requires_human_approval": cfg.requires_human_approval,
    }


@router.get("/admin/executions")
def list_ai_executions(
    _admin: User = Depends(_require_admin_user),
    db: Session = Depends(get_db),
    limit: int = Query(default=25, ge=1, le=200),
):
    executions = (
        db.query(AIWorkflowExecution)
        .order_by(AIWorkflowExecution.created_at.desc())
        .limit(limit)
        .all()
    )
    usage_rows = db.query(AIUsageLog).all()
    total_prompt = sum(u.prompt_tokens for u in usage_rows)
    total_completion = sum(u.completion_tokens for u in usage_rows)
    total_cost = round(sum(u.estimated_cost_usd for u in usage_rows), 6)

    return {
        "summary": {
            "total_executions": db.query(AIWorkflowExecution).count(),
            "total_prompt_tokens": total_prompt,
            "total_completion_tokens": total_completion,
            "total_estimated_cost_usd": total_cost,
        },
        "executions": [
            {
                "execution_id": row.execution_id,
                "thread_id": row.thread_id,
                "workflow_name": row.workflow_name,
                "user_id": row.user_id,
                "status": row.status,
                "latency_ms": row.latency_ms,
                "provider_used": row.provider_used,
                "model_used": row.model_used,
                "estimated_cost_usd": row.estimated_cost_usd,
                "trace_steps": row.trace_steps,
                "created_at": row.created_at.isoformat(),
            }
            for row in executions
        ],
    }


@router.get("/admin/overview")
def admin_ai_overview(
    _staff: User = Depends(_require_staff_user),
    db: Session = Depends(get_db),
):
    usage_rows = db.query(AIUsageLog).all()
    return {
        "total_queries": db.query(AIWorkflowExecution).count(),
        "active_conversations": db.query(AIConversation).filter(AIConversation.is_archived.is_(False)).count(),
        "documents_processed": db.query(AIDocument).count(),
        "verified_documents": db.query(AIDocument).filter(AIDocument.is_verified.is_(True)).count(),
        "pending_document_approvals": db.query(AIDocument).filter(AIDocument.status == "awaiting_verification").count(),
        "ai_reports": db.query(AIAnalysisReport).count(),
        "pending_report_approvals": db.query(AIAnalysisReport).filter(AIAnalysisReport.approval_status == "pending_review").count(),
        "pending_grievance_reviews": db.query(AIGrievanceDraft).filter(AIGrievanceDraft.status == "pending_review").count(),
        "failed_workflows": db.query(AIWorkflowExecution).filter(AIWorkflowExecution.status == "failed").count(),
        "total_prompt_tokens": sum(u.prompt_tokens for u in usage_rows),
        "total_completion_tokens": sum(u.completion_tokens for u in usage_rows),
        "estimated_expenditure_usd": round(sum(u.estimated_cost_usd for u in usage_rows), 6),
    }
