from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field


class PetitionSignSchema(BaseModel):
    signer_name: str = Field(..., min_length=2, max_length=150)
    email: EmailStr
    district: str = Field(..., min_length=2, max_length=100)
    comment: str = Field("", max_length=400)
    consent_confirmed: bool
