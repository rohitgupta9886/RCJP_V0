from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    ADMIN_ROLES,
    EDITOR_ROLES,
    MODERATOR_ROLES,
    REVIEWER_ROLES,
    role_in,
    sanitize_plain_text,
    verify_csrf_token,
)
from app.core.tasks import dispatch_notification_broadcast, enqueue_task
from app.core.templates import get_current_user_optional, render_template
from app.models import (
    Announcement,
    AuditLog,
    ForumPost,
    Grievance,
    GrievanceStatusLog,
    NotificationBroadcast,
    PostReport,
    User,
)
from app.services.analytics import export_grievances_csv, get_admin_analytics

router = APIRouter()

STAFF_ROLES = REVIEWER_ROLES | EDITOR_ROLES | MODERATOR_ROLES | ADMIN_ROLES


def _require_staff(request: Request, db: Session, allowed_roles: set[str]) -> User:
    user = get_current_user_optional(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required.")
    if not role_in(user.role, allowed_roles):
        raise HTTPException(status_code=403, detail="Insufficient role permissions.")
    return user


@router.get("/admin/", tags=["Admin"])
def admin_dashboard(request: Request, db: Session = Depends(get_db)):
    user = _require_staff(request, db, STAFF_ROLES)
    analytics = get_admin_analytics(db)
    grievances = db.query(Grievance).order_by(Grievance.created_at.desc()).limit(25).all()
    reports = db.query(PostReport).filter(PostReport.status == "open").order_by(PostReport.created_at.desc()).all()
    broadcasts = db.query(NotificationBroadcast).order_by(NotificationBroadcast.created_at.desc()).limit(10).all()
    audit_logs = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(15).all()
    return render_template(
        request,
        "admin/dashboard.html",
        {
            "analytics": analytics,
            "grievances": grievances,
            "reports": reports,
            "broadcasts": broadcasts,
            "audit_logs": audit_logs,
            "msg": request.query_params.get("msg", ""),
        },
        user=user,
    )


@router.post("/admin/grievances/{grievance_id}/review", tags=["Admin"])
def review_grievance(
    grievance_id: int,
    request: Request,
    csrf_token: str = Form(""),
    status: str = Form(...),
    reviewer_notes: str = Form(""),
    is_public_anonymized: bool = Form(False),
    db: Session = Depends(get_db),
):
    user = _require_staff(request, db, REVIEWER_ROLES)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    if status not in {"submitted", "under_review", "verified", "needs_info", "resolved", "rejected"}:
        raise HTTPException(status_code=400, detail="Invalid status.")

    grievance = db.query(Grievance).filter(Grievance.id == grievance_id).first()
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found.")

    old_status = grievance.status
    grievance.status = status
    grievance.is_verified = status in {"verified", "resolved"}
    grievance.is_public_anonymized = bool(is_public_anonymized)
    grievance.reviewer_notes = sanitize_plain_text(reviewer_notes)[:2000]
    grievance.assigned_reviewer_id = user.id

    db.add(
        GrievanceStatusLog(
            grievance_id=grievance.id,
            old_status=old_status,
            new_status=status,
            changed_by_id=user.id,
            note=grievance.reviewer_notes[:400],
        )
    )
    db.add(
        AuditLog(
            actor_id=user.id,
            actor_email=user.email,
            action="grievance_reviewed",
            target_type="Grievance",
            target_id=grievance.tracking_code,
            details=f"{old_status} -> {status}",
            ip_address=request.client.host if request.client else "",
        )
    )
    db.commit()
    return RedirectResponse(url="/admin/?msg=grievance_updated", status_code=303)


@router.post("/admin/broadcasts", tags=["Admin"])
def create_broadcast(
    request: Request,
    csrf_token: str = Form(""),
    title_en: str = Form(...),
    title_hi: str = Form(""),
    message_en: str = Form(...),
    message_hi: str = Form(""),
    target_role: str = Form("all"),
    db: Session = Depends(get_db),
):
    user = _require_staff(request, db, EDITOR_ROLES | ADMIN_ROLES)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    clean_title_en = sanitize_plain_text(title_en)
    clean_msg_en = sanitize_plain_text(message_en)
    if len(clean_title_en) < 3 or len(clean_msg_en) < 5:
        raise HTTPException(status_code=400, detail="Broadcast title and message are required.")

    recipient_count = db.query(User).filter(User.is_active.is_(True)).count()
    broadcast = NotificationBroadcast(
        title_en=clean_title_en[:220],
        title_hi=sanitize_plain_text(title_hi)[:220],
        message_en=clean_msg_en[:2000],
        message_hi=sanitize_plain_text(message_hi)[:2000],
        target_role=sanitize_plain_text(target_role)[:40] or "all",
        sent_by_id=user.id,
        recipient_count=recipient_count,
        status="dispatched",
    )
    db.add(broadcast)
    db.flush()
    db.add(
        AuditLog(
            actor_id=user.id,
            actor_email=user.email,
            action="broadcast_sent",
            target_type="NotificationBroadcast",
            target_id=str(broadcast.id),
            details=clean_title_en[:120],
        )
    )
    db.commit()
    enqueue_task(dispatch_notification_broadcast, broadcast.id, broadcast.target_role, broadcast.title_en)
    return RedirectResponse(url="/admin/?msg=broadcast_dispatched", status_code=303)


@router.post("/admin/announcements", tags=["Admin"])
def publish_announcement(
    request: Request,
    csrf_token: str = Form(""),
    category: str = Form("Official Update"),
    title_en: str = Form(...),
    title_hi: str = Form(""),
    body_en: str = Form(...),
    body_hi: str = Form(""),
    db: Session = Depends(get_db),
):
    user = _require_staff(request, db, EDITOR_ROLES | ADMIN_ROLES)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    clean_title = sanitize_plain_text(title_en)
    clean_body = sanitize_plain_text(body_en)
    if len(clean_title) < 3 or len(clean_body) < 5:
        raise HTTPException(status_code=400, detail="Announcement title and body are required.")

    slug_base = "-".join(clean_title.lower().split())[:60]
    slug = f"{slug_base}-{secrets.token_hex(3)}"
    db.add(
        Announcement(
            slug=slug,
            category=sanitize_plain_text(category)[:50] or "Official Update",
            title_en=clean_title[:250],
            title_hi=sanitize_plain_text(title_hi)[:250],
            body_en=clean_body[:4000],
            body_hi=sanitize_plain_text(body_hi)[:4000],
            is_verified=True,
            is_published=True,
        )
    )
    db.commit()
    return RedirectResponse(url="/admin/?msg=announcement_published", status_code=303)


@router.post("/admin/forum/reports/{report_id}/resolve", tags=["Admin"])
def moderate_forum_report(
    report_id: int,
    request: Request,
    csrf_token: str = Form(""),
    action: str = Form("dismiss"),
    db: Session = Depends(get_db),
):
    user = _require_staff(request, db, MODERATOR_ROLES)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    report = db.query(PostReport).filter(PostReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found.")

    if action == "hide_post":
        post = db.query(ForumPost).filter(ForumPost.id == report.post_id).first()
        if post:
            post.is_hidden = True
    report.status = "reviewed"
    db.add(
        AuditLog(
            actor_id=user.id,
            actor_email=user.email,
            action="forum_moderated",
            target_type="PostReport",
            target_id=str(report.id),
            details=action,
        )
    )
    db.commit()
    return RedirectResponse(url="/admin/?msg=forum_moderated", status_code=303)


@router.get("/admin/export/grievances.csv", tags=["Admin"])
def export_grievances(request: Request, db: Session = Depends(get_db)):
    _require_staff(request, db, REVIEWER_ROLES | ADMIN_ROLES)
    csv_text = export_grievances_csv(db)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="rcjp-grievances-anonymized.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )
