from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class RegisterSchema(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    phone: str = Field("", max_length=20)
    district: str = Field("", max_length=100)
    preferred_language: Literal["en", "hi"] = "en"


class LoginSchema(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class MembershipCreateSchema(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    guardian_name: str = Field("", max_length=150)
    email: EmailStr
    phone: str = Field(..., min_length=8, max_length=20)
    district: str = Field(..., min_length=2, max_length=100)
    tehsil_or_block: str = Field("", max_length=120)
    category_interest: Literal["EWS", "OBC", "SC", "ST", "General", "Supporter"]
    membership_tier: Literal["Member", "Volunteer Researcher", "District Coordinator"] = "Member"
    legal_disclaimer_accepted: bool
