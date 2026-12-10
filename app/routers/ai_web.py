from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import ADMIN_ROLES, EDITOR_ROLES, REVIEWER_ROLES, role_in
from app.core.templates import get_current_user_optional, render_template
from app.models.ai import (
    AIAnalysisReport,
    AIConversation,
    AIDocument,
    AIGrievanceDraft,
    AIModelConfiguration,
    AIUsageLog,
    AIWorkflowExecution,
)

router = APIRouter(tags=["AI UI"])

_STAFF_AI_ROLES = EDITOR_ROLES | REVIEWER_ROLES | ADMIN_ROLES


@router.get("/ai-assistant/")
def ai_assistant_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    indexed_docs_count = (
        db.query(AIDocument)
        .filter(AIDocument.is_verified.is_(True), AIDocument.status == "indexed")
        .count()
    )
    user_conversations = []
    user_drafts = []
    if user:
        user_conversations = (
            db.query(AIConversation)
            .filter(AIConversation.user_id == user.id, AIConversation.is_archived.is_(False))
            .order_by(AIConversation.updated_at.desc())
            .limit(8)
            .all()
        )
        user_drafts = (
            db.query(AIGrievanceDraft)
            .filter(AIGrievanceDraft.user_id == user.id)
            .order_by(AIGrievanceDraft.created_at.desc())
            .limit(8)
            .all()
        )
    return render_template(
        request,
        "ai/assistant.html",
        {
            "indexed_docs_count": indexed_docs_count,
            "user_conversations": user_conversations,
            "user_drafts": user_drafts,
        },
        user=user,
    )


@router.get("/admin/ai/")
def admin_ai_dashboard_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required.")
    if not role_in(user.role, _STAFF_AI_ROLES):
        raise HTTPException(status_code=403, detail="Insufficient role permissions.")

    usage_rows = db.query(AIUsageLog).all()
    overview = {
        "total_queries": db.query(AIWorkflowExecution).count(),
        "active_conversations": db.query(AIConversation).filter(AIConversation.is_archived.is_(False)).count(),
        "documents_processed": db.query(AIDocument).count(),
        "verified_documents": db.query(AIDocument).filter(AIDocument.is_verified.is_(True)).count(),
        "pending_document_approvals": db.query(AIDocument).filter(AIDocument.status == "awaiting_verification").count(),
        "ai_reports": db.query(AIAnalysisReport).count(),
        "pending_report_approvals": db.query(AIAnalysisReport).filter(AIAnalysisReport.approval_status == "pending_review").count(),
        "pending_grievance_reviews": db.query(AIGrievanceDraft).filter(AIGrievanceDraft.status == "pending_review").count(),
        "failed_workflows": db.query(AIWorkflowExecution).filter(AIWorkflowExecution.status == "failed").count(),
        "total_tokens": sum(u.prompt_tokens + u.completion_tokens for u in usage_rows),
        "estimated_cost_usd": round(sum(u.estimated_cost_usd for u in usage_rows), 6),
    }
    modules = db.query(AIModelConfiguration).order_by(AIModelConfiguration.id.asc()).all()
    documents = db.query(AIDocument).order_by(AIDocument.created_at.desc()).limit(30).all()
    reports = db.query(AIAnalysisReport).order_by(AIAnalysisReport.created_at.desc()).limit(25).all()
    grievance_drafts = db.query(AIGrievanceDraft).order_by(AIGrievanceDraft.created_at.desc()).limit(20).all()
    executions = db.query(AIWorkflowExecution).order_by(AIWorkflowExecution.created_at.desc()).limit(20).all()

    return render_template(
        request,
        "admin/ai_dashboard.html",
        {
            "overview": overview,
            "modules": modules,
            "documents": documents,
            "reports": reports,
            "grievance_drafts": grievance_drafts,
            "executions": executions,
        },
        user=user,
    )
