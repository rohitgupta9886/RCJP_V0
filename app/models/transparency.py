from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RecruitmentCase(Base):
    __tablename__ = "recruitment_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    exam_name: Mapped[str] = mapped_column(String(200), nullable=False)
    exam_name_hi: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    advertisement_no: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    recruitment_year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    stage: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    dispute_summary_en: Mapped[str] = mapped_column(Text, nullable=False)
    dispute_summary_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    legal_status_en: Mapped[str] = mapped_column(Text, nullable=False)
    legal_status_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    appeal_status: Mapped[str] = mapped_column(String(120), default="Pending / Under Review", nullable=False)
    unresolved_questions_en: Mapped[str] = mapped_column(Text, default="", nullable=False)
    unresolved_questions_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    cutoff_data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    open_vacancies: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_vacancies: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    verified_update_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class CourtJudgment(Base):
    __tablename__ = "court_judgments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    court: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    case_number: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    title_en: Mapped[str] = mapped_column(String(255), nullable=False)
    title_hi: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    bench: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    judgment_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    summary_en: Mapped[str] = mapped_column(Text, nullable=False)
    summary_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    key_principle_en: Mapped[str] = mapped_column(Text, nullable=False)
    key_principle_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status_note_en: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status_note_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_disputed_or_pending_appeal: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    official_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    document_path: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GovernmentOrder(Base):
    __tablename__ = "government_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    authority: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    order_number: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    title_en: Mapped[str] = mapped_column(String(255), nullable=False)
    title_hi: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    summary_en: Mapped[str] = mapped_column(Text, nullable=False)
    summary_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    relevance_note_en: Mapped[str] = mapped_column(Text, default="", nullable=False)
    relevance_note_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    official_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    document_path: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
