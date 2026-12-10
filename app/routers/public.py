from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.templates import get_current_user_optional, render_template
from app.models import (
    Announcement,
    DistrictContact,
    EventMeeting,
    NotificationBroadcast,
    RecruitmentCase,
    SocialChannel,
)
from app.services.analytics import get_transparency_dashboard_stats

router = APIRouter()


@router.get("/health", tags=["Health"])
def health_check(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}


@router.get("/", tags=["Public"])
def home(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    stats = get_transparency_dashboard_stats(db)
    latest_date = (
        db.query(func.max(RecruitmentCase.verified_update_date))
        .filter(RecruitmentCase.is_published.is_(True))
        .scalar()
    ) or date(2026, 3, 15)
    latest_announcements = (
        db.query(Announcement)
        .filter(Announcement.is_published.is_(True))
        .order_by(Announcement.published_at.desc())
        .limit(3)
        .all()
    )
    return render_template(
        request,
        "home.html",
        {
            "stats": stats,
            "latest_verified_date": latest_date,
            "latest_announcements": latest_announcements,
        },
        user=user,
    )


@router.get("/about/", tags=["Public"])
def about_us(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    districts = (
        db.query(DistrictContact)
        .filter(DistrictContact.is_active.is_(True))
        .order_by(DistrictContact.district_name.asc())
        .all()
    )
    return render_template(request, "public/about.html", {"districts": districts}, user=user)


@router.get("/connect/", tags=["Public"])
def connect_with_us(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    channels = db.query(SocialChannel).order_by(SocialChannel.display_order.asc()).all()
    return render_template(request, "public/connect.html", {"channels": channels}, user=user)


@router.get("/updates/", tags=["Public"])
def latest_updates(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    announcements = (
        db.query(Announcement)
        .filter(Announcement.is_published.is_(True))
        .order_by(Announcement.published_at.desc())
        .all()
    )
    events = (
        db.query(EventMeeting)
        .filter(EventMeeting.is_published.is_(True))
        .order_by(EventMeeting.event_date.asc())
        .all()
    )
    broadcasts = (
        db.query(NotificationBroadcast)
        .filter(NotificationBroadcast.target_role == "all")
        .order_by(NotificationBroadcast.created_at.desc())
        .limit(10)
        .all()
    )
    return render_template(
        request,
        "public/updates.html",
        {
            "announcements": announcements,
            "events": events,
            "broadcasts": broadcasts,
        },
        user=user,
    )


@router.get("/robots.txt", response_class=PlainTextResponse, tags=["SEO"])
def robots_txt():
    return "User-agent: *\nAllow: /\nDisallow: /admin/\nSitemap: /sitemap.xml\n"


@router.get("/sitemap.xml", tags=["SEO"])
def sitemap_xml(request: Request):
    base = str(request.base_url).rstrip("/")
    paths = [
        "/",
        "/understand-migration/",
        "/case-tracker/",
        "/know-the-law/",
        "/judgments/",
        "/government-orders/",
        "/demands/",
        "/report-case/",
        "/petitions/",
        "/updates/",
        "/about/",
        "/connect/",
        "/membership/",
    ]
    urls = "\n".join(f"  <url><loc>{base}{p}</loc></url>" for p in paths)
    xml = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}\n</urlset>'
    return Response(content=xml, media_type="application/xml")
