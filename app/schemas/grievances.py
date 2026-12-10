from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class GrievanceCreateSchema(BaseModel):
    reporter_name: str = Field(..., min_length=2, max_length=150)
    reporter_email: EmailStr
    reporter_phone: str = Field("", max_length=20)
    district: str = Field(..., min_length=2, max_length=100)
    exam_name: str = Field(..., min_length=2, max_length=200)
    advertisement_no: str = Field("", max_length=80)
    recruitment_stage: Literal[
        "Preliminary",
        "Mains",
        "Interview",
        "Document Verification",
        "Final Selection",
        "Other",
    ]
    category: Literal["EWS", "OBC", "SC", "ST", "General", "Horizontal"]
    roll_number_masked: str = Field("", max_length=40)
    description: str = Field(..., min_length=20, max_length=5000)


class GrievanceStatusUpdateSchema(BaseModel):
    status: Literal["submitted", "under_review", "verified", "needs_info", "resolved", "rejected"]
    reviewer_notes: str = Field("", max_length=2000)
    is_public_anonymized: bool = False
