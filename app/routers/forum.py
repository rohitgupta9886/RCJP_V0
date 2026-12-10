from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import rate_limiter, sanitize_plain_text, verify_csrf_token
from app.core.templates import get_current_user_optional, render_template
from app.models import ForumPost, ForumTopic, PostReport

router = APIRouter()


@router.get("/forum/", tags=["Forum"])
def forum_home(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    topics = (
        db.query(ForumTopic)
        .filter(ForumTopic.is_approved.is_(True))
        .order_by(ForumTopic.is_pinned.desc(), ForumTopic.created_at.desc())
        .all()
    )
    return render_template(
        request,
        "forum/forum_list.html",
        {"topics": topics, "error": request.query_params.get("error", "")},
        user=user,
    )


@router.post("/forum/topics", tags=["Forum"])
def create_topic(
    request: Request,
    csrf_token: str = Form(""),
    category: str = Form("UPPSC Migration"),
    title: str = Form(...),
    body: str = Form(...),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not user:
        return RedirectResponse(url="/accounts/login/", status_code=303)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")
    if not rate_limiter.is_allowed(f"forum-topic:{user.id}", limit=5, window_seconds=3600):
        raise HTTPException(status_code=429, detail="Forum posting rate limit exceeded.")

    clean_title = sanitize_plain_text(title)
    clean_body = sanitize_plain_text(body)
    clean_cat = sanitize_plain_text(category) or "General"
    if len(clean_title) < 5 or len(clean_body) < 10:
        return RedirectResponse(url="/forum/?error=invalid_topic", status_code=303)

    topic = ForumTopic(
        author_id=user.id,
        category=clean_cat[:60],
        title=clean_title[:220],
        body=clean_body[:3000],
    )
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return RedirectResponse(url=f"/forum/topics/{topic.id}", status_code=303)


@router.get("/forum/topics/{topic_id}", tags=["Forum"])
def topic_detail(topic_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    topic = db.query(ForumTopic).filter(ForumTopic.id == topic_id, ForumTopic.is_approved.is_(True)).first()
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found.")
    posts = (
        db.query(ForumPost)
        .filter(ForumPost.topic_id == topic.id, ForumPost.is_approved.is_(True), ForumPost.is_hidden.is_(False))
        .order_by(ForumPost.created_at.asc())
        .all()
    )
    return render_template(
        request,
        "forum/topic_detail.html",
        {"topic": topic, "posts": posts, "reported": request.query_params.get("reported") == "1"},
        user=user,
    )


@router.post("/forum/topics/{topic_id}/reply", tags=["Forum"])
def reply_topic(
    topic_id: int,
    request: Request,
    csrf_token: str = Form(""),
    body: str = Form(...),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not user:
        return RedirectResponse(url="/accounts/login/", status_code=303)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")
    if not rate_limiter.is_allowed(f"forum-reply:{user.id}", limit=15, window_seconds=3600):
        raise HTTPException(status_code=429, detail="Reply rate limit exceeded.")

    topic = db.query(ForumTopic).filter(ForumTopic.id == topic_id).first()
    if not topic or topic.is_locked:
        raise HTTPException(status_code=400, detail="Topic unavailable or locked.")

    clean_body = sanitize_plain_text(body)
    if len(clean_body) < 3:
        return RedirectResponse(url=f"/forum/topics/{topic_id}", status_code=303)

    db.add(ForumPost(topic_id=topic.id, author_id=user.id, body=clean_body[:2500]))
    db.commit()
    return RedirectResponse(url=f"/forum/topics/{topic_id}", status_code=303)


@router.post("/forum/posts/{post_id}/report", tags=["Forum"])
def report_post(
    post_id: int,
    request: Request,
    csrf_token: str = Form(""),
    reason: str = Form("Needs moderation review"),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not user:
        return RedirectResponse(url="/accounts/login/", status_code=303)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")
    post = db.query(ForumPost).filter(ForumPost.id == post_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found.")
    db.add(PostReport(post_id=post.id, reporter_id=user.id, reason=sanitize_plain_text(reason)[:300]))
    db.commit()
    return RedirectResponse(url=f"/forum/topics/{post.topic_id}?reported=1", status_code=303)
