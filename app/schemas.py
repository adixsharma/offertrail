"""Request and response shapes for the JSON API.

Separate from the SQLAlchemy models on purpose: the wire format can stay
stable while the tables underneath change.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.stages import Stage


class CompanyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    website: str | None = None
    location: str | None = None
    notes: str | None = None


class CompanyOut(CompanyCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class ApplicationCreate(BaseModel):
    company_id: int
    role_title: str = Field(min_length=1, max_length=200)
    job_url: str | None = None
    salary_min: int | None = Field(default=None, ge=0)
    salary_max: int | None = Field(default=None, ge=0)
    notes: str | None = None
    location: str | None = Field(default=None, max_length=200)
    origin: str = Field(default="manual", pattern="^(manual|scout)$")
    fit_score: float | None = Field(default=None, ge=0, le=10)
    fit_tier: str | None = None
    source_tag: str | None = Field(default=None, max_length=100)


class ApplicationUpdate(BaseModel):
    role_title: str | None = Field(default=None, min_length=1, max_length=200)
    job_url: str | None = None
    salary_min: int | None = Field(default=None, ge=0)
    salary_max: int | None = Field(default=None, ge=0)
    notes: str | None = None
    location: str | None = Field(default=None, max_length=200)
    origin: str | None = Field(default=None, pattern="^(manual|scout)$")
    fit_score: float | None = Field(default=None, ge=0, le=10)
    fit_tier: str | None = None
    source_tag: str | None = Field(default=None, max_length=100)


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    role_title: str
    job_url: str | None
    salary_min: int | None
    salary_max: int | None
    notes: str | None
    location: str | None = None
    origin: str = "manual"
    fit_score: float | None = None
    fit_tier: str | None = None
    source_tag: str | None = None
    stage: Stage
    created_at: datetime
    updated_at: datetime
    company: CompanyOut


class OllamaStatusOut(BaseModel):
    running: bool
    model: str
    model_loaded: bool
    models_available: list[str] = []
    action: str | None = None
    details: list[str] | None = None
    error: str | None = None


class TransitionRequest(BaseModel):
    target: Stage


class FollowUpCreate(BaseModel):
    due_date: date
    note: str = Field(min_length=1, max_length=500)


class FollowUpOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    due_date: date
    note: str
    done: bool
    created_at: datetime


class OverdueFollowUpOut(FollowUpOut):
    role_title: str
    company_name: str


class StageCount(BaseModel):
    stage: Stage
    count: int


class WeeklyCount(BaseModel):
    week_start: date
    count: int


class StatsOut(BaseModel):
    total_applications: int
    by_stage: list[StageCount]
    applications_per_week: list[WeeklyCount]
    stale_count: int
    overdue_followups: int


class AnalyzeRequest(BaseModel):
    job_description: str = Field(min_length=20)


class FitReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    analysis: str
    model_name: str
    created_at: datetime


class FitPreviewRequest(BaseModel):
    """Score a job description against the resume without saving anything."""

    job_description: str = Field(min_length=20)


class FitPreviewOut(BaseModel):
    tier: str  # strong | moderate | stretch | unknown
    analysis: str
    model_name: str
