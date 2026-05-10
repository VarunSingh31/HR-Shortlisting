from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


RUBRIC_WEIGHTS: dict[str, float] = {
    "skills_match": 0.30,
    "experience_relevance": 0.25,
    "education_certs": 0.15,
    "project_portfolio": 0.20,
    "communication_quality": 0.10,
}


class JobRequirements(BaseModel):
    job_title: str
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    min_experience_years: float = 0.0
    preferred_experience_years: float = 0.0
    required_education: list[str] = Field(default_factory=list)
    preferred_certifications: list[str] = Field(default_factory=list)
    domain: Optional[str] = None
    seniority_level: Optional[str] = None
    key_responsibilities: list[str] = Field(default_factory=list)


class CandidateProfile(BaseModel):
    candidate_id: str
    full_name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    current_title: Optional[str] = None
    total_experience_years: float = 0.0
    skills: list[str] = Field(default_factory=list)
    education: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    domains_worked_in: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    communication_quality: Optional[str] = None
    raw_text_snippet: str = ""


class DimensionScore(BaseModel):
    dimension: str
    score: float = Field(ge=0.0, le=10.0)
    weight: float = Field(ge=0.0, le=1.0)
    weighted_score: float = Field(ge=0.0, le=10.0)
    justification: str

    @field_validator("score", "weight", "weighted_score")
    @classmethod
    def _round(cls, v: float) -> float:
        return round(float(v), 3)


class CandidateScore(BaseModel):
    candidate_id: str
    full_name: str
    skills_match: DimensionScore
    experience_relevance: DimensionScore
    education_certs: DimensionScore
    project_portfolio: DimensionScore
    communication_quality: DimensionScore
    total_weighted_score: float = Field(ge=0.0, le=10.0)
    recommendation: Literal["HIRE", "MAYBE", "NO HIRE"]
    overall_summary: str
    hr_override: Optional[str] = None
    hr_override_score: Optional[float] = Field(default=None, ge=0.0, le=10.0)


class ShortlistReport(BaseModel):
    job_title: str
    job_requirements: JobRequirements
    ranked_candidates: list[CandidateScore]
    total_candidates_evaluated: int
    shortlisted_count: int
    generated_at: str = Field(default_factory=lambda: datetime.utcnow().isoformat() + "Z")
    model_used: str
    agent_framework: str = "LangGraph"
