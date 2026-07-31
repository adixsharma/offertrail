"""Database tables: companies, applications, stage history, and follow-ups.

An application's current stage lives on the row, but every move between stages
is also recorded in StageEvent. That history is what makes "how long did I sit
in phone screens" answerable later.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, Enum, Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.domain.stages import Stage


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    website: Mapped[str | None] = mapped_column(String(500))
    location: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    applications: Mapped[list[Application]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    role_title: Mapped[str] = mapped_column(String(200))
    job_url: Mapped[str | None] = mapped_column(String(1000))
    salary_min: Mapped[int | None] = mapped_column()
    salary_max: Mapped[int | None] = mapped_column()
    notes: Mapped[str | None] = mapped_column(Text)
    # Where this specific job is, which often differs from the company's HQ.
    location: Mapped[str | None] = mapped_column(String(200))
    # manual = you logged it; scout = jobscout suggested it
    origin: Mapped[str] = mapped_column(String(20), default="manual", index=True)
    # Overall 0–10 rank from jobscout (null for manual apps)
    fit_score: Mapped[float | None] = mapped_column(Float)
    fit_tier: Mapped[str | None] = mapped_column(String(20))
    # e.g. "greenhouse:stripe"
    source_tag: Mapped[str | None] = mapped_column(String(100))
    stage: Mapped[Stage] = mapped_column(
        Enum(Stage, values_callable=lambda e: [s.value for s in e]),
        default=Stage.WISHLIST,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    company: Mapped[Company] = relationship(back_populates="applications")
    followups: Mapped[list[FollowUp]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )
    stage_events: Mapped[list[StageEvent]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="StageEvent.created_at",
    )
    fit_reports: Mapped[list[FitReport]] = relationship(
        back_populates="application",
        cascade="all, delete-orphan",
        order_by="FitReport.created_at.desc()",
    )

    __table_args__ = (
        Index("ix_applications_stage_updated", "stage", "updated_at"),
        Index("ix_applications_origin_score", "origin", "fit_score"),
    )


class StageEvent(Base):
    """Audit trail of stage transitions — powers 'how long in each stage'."""

    __tablename__ = "stage_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    from_stage: Mapped[Stage | None] = mapped_column(
        Enum(Stage, values_callable=lambda e: [s.value for s in e]), nullable=True
    )
    to_stage: Mapped[Stage] = mapped_column(
        Enum(Stage, values_callable=lambda e: [s.value for s in e])
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    application: Mapped[Application] = relationship(back_populates="stage_events")


class FollowUp(Base):
    __tablename__ = "followups"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    note: Mapped[str] = mapped_column(String(500))
    done: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    application: Mapped[Application] = relationship(back_populates="followups")


class FitReport(Base):
    """Cached result of the Ollama fit analysis for a job description."""

    __tablename__ = "fit_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), index=True)
    job_description: Mapped[str] = mapped_column(Text)
    analysis: Mapped[str] = mapped_column(Text)
    model_name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    application: Mapped[Application] = relationship(back_populates="fit_reports")
