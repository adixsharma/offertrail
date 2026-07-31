"""Business logic for the application pipeline.

Routes stay thin; every rule (stage transitions, staleness, overdue queries)
lives here so it can be unit-tested without HTTP.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.domain.stages import Stage, validate_transition
from app.models import Application, Company, FollowUp, StageEvent
from app.schemas import (
    ApplicationCreate,
    ApplicationUpdate,
    StageCount,
    StatsOut,
    WeeklyCount,
)


class NotFoundError(LookupError):
    pass


def create_company(db: Session, name: str, website: str | None = None,
                   location: str | None = None, notes: str | None = None) -> Company:
    """Insert a company, or return the existing row if the name already exists.

    Jobscout can race on the first posting for a new company; treating the
    unique constraint as get-or-create keeps the scout resilient.
    """
    existing = db.scalar(select(Company).where(Company.name == name))
    if existing:
        return existing
    company = Company(name=name, website=website, location=location, notes=notes)
    db.add(company)
    try:
        db.commit()
    except Exception:
        db.rollback()
        existing = db.scalar(select(Company).where(Company.name == name))
        if existing:
            return existing
        raise
    db.refresh(company)
    return company


def list_companies(db: Session) -> list[Company]:
    return list(db.scalars(select(Company).order_by(Company.name)))


def get_or_create_company(db: Session, name: str) -> Company:
    existing = db.scalar(select(Company).where(Company.name == name))
    if existing:
        return existing
    return create_company(db, name=name)


def create_application(db: Session, data: ApplicationCreate) -> Application:
    if not db.get(Company, data.company_id):
        raise NotFoundError(f"Company {data.company_id} not found")
    app_row = Application(**data.model_dump())
    db.add(app_row)
    db.flush()
    db.add(StageEvent(application_id=app_row.id, from_stage=None, to_stage=app_row.stage))
    db.commit()
    db.refresh(app_row)
    return app_row


def get_application(db: Session, application_id: int) -> Application:
    app_row = db.get(
        Application,
        application_id,
        options=[
            joinedload(Application.company),
            joinedload(Application.followups),
            joinedload(Application.stage_events),
            joinedload(Application.fit_reports),
        ],
    )
    if not app_row:
        raise NotFoundError(f"Application {application_id} not found")
    return app_row


def list_applications(
    db: Session,
    stage: Stage | None = None,
    origin: str | None = None,
) -> list[Application]:
    query = (
        select(Application)
        .options(joinedload(Application.company))
        .order_by(Application.updated_at.desc())
    )
    if stage is not None:
        query = query.where(Application.stage == stage)
    if origin is not None:
        query = query.where(Application.origin == origin)
    return list(db.scalars(query).unique())


def list_suggested(db: Session) -> list[Application]:
    """Scouted wishlist jobs, best fit_score first — the daily job board."""
    query = (
        select(Application)
        .options(joinedload(Application.company))
        .where(
            Application.origin == "scout",
            Application.stage == Stage.WISHLIST,
        )
        .order_by(
            Application.fit_score.is_(None),
            Application.fit_score.desc(),
            Application.updated_at.desc(),
        )
    )
    return list(db.scalars(query).unique())


def suggested_count(db: Session) -> int:
    return db.scalar(
        select(func.count(Application.id)).where(
            Application.origin == "scout",
            Application.stage == Stage.WISHLIST,
        )
    ) or 0


def update_application(db: Session, application_id: int, data: ApplicationUpdate) -> Application:
    app_row = get_application(db, application_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(app_row, field, value)
    db.commit()
    db.refresh(app_row)
    return app_row


def delete_application(db: Session, application_id: int) -> None:
    app_row = get_application(db, application_id)
    db.delete(app_row)
    db.commit()


def transition_application(db: Session, application_id: int, target: Stage) -> Application:
    """Move an application to a new stage, enforcing the state machine."""
    app_row = get_application(db, application_id)
    validate_transition(app_row.stage, target)
    db.add(StageEvent(application_id=app_row.id, from_stage=app_row.stage, to_stage=target))
    app_row.stage = target
    db.commit()
    db.refresh(app_row)
    return app_row


def add_followup(db: Session, application_id: int, due_date: date, note: str) -> FollowUp:
    get_application(db, application_id)
    followup = FollowUp(application_id=application_id, due_date=due_date, note=note)
    db.add(followup)
    db.commit()
    db.refresh(followup)
    return followup


def complete_followup(db: Session, followup_id: int) -> FollowUp:
    followup = db.get(FollowUp, followup_id)
    if not followup:
        raise NotFoundError(f"Follow-up {followup_id} not found")
    followup.done = True
    db.commit()
    db.refresh(followup)
    return followup


def overdue_followups(db: Session, today: date | None = None) -> list[FollowUp]:
    today = today or date.today()
    query = (
        select(FollowUp)
        .options(joinedload(FollowUp.application).joinedload(Application.company))
        .where(FollowUp.done.is_(False), FollowUp.due_date <= today)
        .order_by(FollowUp.due_date)
    )
    return list(db.scalars(query).unique())


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def compute_stats(db: Session, now: datetime | None = None) -> StatsOut:
    now = now or datetime.now(timezone.utc)
    settings = get_settings()

    total = db.scalar(select(func.count(Application.id))) or 0

    stage_rows = db.execute(
        select(Application.stage, func.count(Application.id)).group_by(Application.stage)
    ).all()
    counts = {stage: count for stage, count in stage_rows}
    by_stage = [StageCount(stage=s, count=counts.get(s, 0)) for s in Stage]

    # Applications per week, computed in Python: dataset is personal-scale, and
    # this stays portable between SQLite and Postgres.
    created_dates = db.scalars(select(Application.created_at)).all()
    weekly: dict[date, int] = {}
    for created in created_dates:
        wk = _week_start(created.date())
        weekly[wk] = weekly.get(wk, 0) + 1
    per_week = [WeeklyCount(week_start=wk, count=c) for wk, c in sorted(weekly.items())]

    stale_cutoff = now - timedelta(days=settings.stale_after_days)
    active_stages = [s for s in Stage if s not in (Stage.OFFER, Stage.REJECTED, Stage.WITHDRAWN)]
    stale_count = db.scalar(
        select(func.count(Application.id)).where(
            Application.stage.in_(active_stages),
            Application.updated_at < stale_cutoff.replace(tzinfo=None),
        )
    ) or 0

    # Local date, matching overdue_followups(): a follow-up due "today" on the
    # user's calendar shouldn't flip early because of UTC.
    overdue = db.scalar(
        select(func.count(FollowUp.id)).where(
            FollowUp.done.is_(False), FollowUp.due_date <= date.today()
        )
    ) or 0

    return StatsOut(
        total_applications=total,
        by_stage=by_stage,
        applications_per_week=per_week,
        stale_count=stale_count,
        overdue_followups=overdue,
    )
