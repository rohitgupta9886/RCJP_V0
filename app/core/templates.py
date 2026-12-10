from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.core.config import BASE_DIR, get_settings
from app.core.i18n import bi, resolve_language, t
from app.core.security import (
    generate_csrf_token,
    role_in,
    safe_http_url,
    ADMIN_ROLES,
    MODERATOR_ROLES,
    REVIEWER_ROLES,
    EDITOR_ROLES,
    verify_session_token,
)
from app.models.users import User

TEMPLATES_DIR = BASE_DIR / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def get_current_user_optional(request: Request, db: Session) -> Optional[User]:
    token = request.cookies.get("rcjp_session")
    payload = verify_session_token(token) if token else None
    if not payload:
        return None
    user = db.query(User).filter(User.id == payload.get("uid"), User.is_active.is_(True)).first()
    if not user or user.session_nonce != payload.get("nonce"):
        return None
    return user


def get_or_create_csrf(request: Request) -> tuple[str, bool]:
    existing = request.cookies.get("rcjp_csrf")
    if existing and len(existing) >= 24:
        return existing, False
    return generate_csrf_token(), True


def render_template(
    request: Request,
    template_name: str,
    context: Dict[str, Any] | None = None,
    status_code: int = 200,
    user: Optional[User] = None,
) -> HTMLResponse:
    settings = get_settings()
    lang = resolve_language(
        lang_param=request.query_params.get("lang"),
        cookie_lang=request.cookies.get("rcjp_lang"),
    )
    csrf_token, needs_csrf_cookie = get_or_create_csrf(request)
    ctx: Dict[str, Any] = {
        "request": request,
        "lang": lang,
        "t": lambda key: t(lang, key),
        "bi": lambda en, hi: bi(lang, en, hi),
        "csrf_token": csrf_token,
        "current_user": user,
        "is_admin": role_in(user.role, ADMIN_ROLES) if user else False,
        "is_reviewer": role_in(user.role, REVIEWER_ROLES) if user else False,
        "is_editor": role_in(user.role, EDITOR_ROLES) if user else False,
        "is_moderator": role_in(user.role, MODERATOR_ROLES) if user else False,
        "org_name": settings.APP_NAME,
        "org_tagline": settings.APP_TAGLINE,
        "active_path": "/" + request.url.path.lstrip("/"),
        "safe_http_url": safe_http_url,
    }
    if context:
        ctx.update(context)

    response = templates.TemplateResponse(request, template_name, ctx, status_code=status_code)
    if request.query_params.get("lang") in ("en", "hi"):
        response.set_cookie(
            key="rcjp_lang",
            value=lang,
            max_age=60 * 60 * 24 * 180,
            httponly=False,
            samesite="lax",
            secure=settings.is_production,
        )
    if needs_csrf_cookie:
        response.set_cookie(
            key="rcjp_csrf",
            value=csrf_token,
            max_age=60 * 60 * 24 * 7,
            httponly=False,
            samesite="lax",
            secure=settings.is_production,
        )
    return response
