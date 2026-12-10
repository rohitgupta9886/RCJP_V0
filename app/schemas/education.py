from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field


class MigrationCandidateSchema(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    category: Literal["General", "OBC", "SC", "ST", "EWS"]
    marks: float = Field(..., ge=0, le=2000)
    used_relaxation: bool = False
    relaxation_type: Literal["none", "fee_only", "age_or_qualifying_marks"] = "none"


class MigrationSimulationRequest(BaseModel):
    open_cutoff: float = Field(110.0, ge=0, le=2000)
    open_vacancies: int = Field(3, ge=1, le=500)
    candidates: List[MigrationCandidateSchema] = Field(..., min_length=1, max_length=25)
