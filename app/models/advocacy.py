from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Demand(Base):
    __tablename__ = "demands"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    demand_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    title_en: Mapped[str] = mapped_column(String(255), nullable=False)
    title_hi: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    summary_en: Mapped[str] = mapped_column(Text, nullable=False)
    summary_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    legal_basis_en: Mapped[str] = mapped_column(Text, default="", nullable=False)
    legal_basis_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="submitted", index=True, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), default="High", nullable=False)
    support_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Memorandum(Base):
    __tablename__ = "memorandums"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title_en: Mapped[str] = mapped_column(String(255), nullable=False)
    title_hi: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    submitted_to: Mapped[str] = mapped_column(String(200), nullable=False)
    submission_date: Mapped[date] = mapped_column(Date, nullable=False)
    reference_number: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    summary_en: Mapped[str] = mapped_column(Text, nullable=False)
    summary_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    document_path: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GovernmentResponse(Base):
    __tablename__ = "government_responses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    demand_id: Mapped[int | None] = mapped_column(ForeignKey("demands.id", ondelete="SET NULL"), nullable=True)
    memorandum_id: Mapped[int | None] = mapped_column(
        ForeignKey("memorandums.id", ondelete="SET NULL"), nullable=True
    )
    authority: Mapped[str] = mapped_column(String(200), nullable=False)
    response_date: Mapped[date] = mapped_column(Date, nullable=False)
    reference_number: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="acknowledged", index=True, nullable=False)
    summary_en: Mapped[str] = mapped_column(Text, nullable=False)
    summary_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    document_path: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Petition(Base):
    __tablename__ = "petitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    title_en: Mapped[str] = mapped_column(String(255), nullable=False)
    title_hi: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    summary_en: Mapped[str] = mapped_column(Text, nullable=False)
    summary_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    full_text_en: Mapped[str] = mapped_column(Text, nullable=False)
    full_text_hi: Mapped[str] = mapped_column(Text, default="", nullable=False)
    target_authority: Mapped[str] = mapped_column(String(200), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    voluntary_notice_en: Mapped[str] = mapped_column(
        String(300),
        default="Signing this public petition is entirely voluntary and represents an appeal for lawful transparency.",
        nullable=False,
    )
    voluntary_notice_hi: Mapped[str] = mapped_column(
        String(300),
        default="इस सार्वजनिक याचिका पर हस्ताक्षर पूर्णतः स्वैच्छिक हैं और यह विधिक पारदर्शिता के लिए एक अपील है।",
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    signatures: Mapped[list["PetitionSignature"]] = relationship(
        back_populates="petition", cascade="all, delete-orphan"
    )


class PetitionSignature(Base):
    __tablename__ = "petition_signatures"
    __table_args__ = (UniqueConstraint("petition_id", "email_hash", name="uq_petition_email_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    petition_id: Mapped[int] = mapped_column(ForeignKey("petitions.id", ondelete="CASCADE"), nullable=False)
    signer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    district: Mapped[str] = mapped_column(String(100), nullable=False)
    email_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    comment: Mapped[str] = mapped_column(String(400), default="", nullable=False)
    consent_confirmed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    petition: Mapped["Petition"] = relationship(back_populates="signatures")
