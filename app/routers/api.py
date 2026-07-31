"""JSON REST API. Thin routes: parse -> call service -> serialize."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.domain.stages import InvalidTransitionError, Stage, allowed_targets
from app.schemas import (
    AnalyzeRequest,
    ApplicationCreate,
    ApplicationOut,
    ApplicationUpdate,
    CompanyCreate,
    CompanyOut,
    FitPreviewOut,
    FitPreviewRequest,
    FitReportOut,
    FollowUpCreate,
    FollowUpOut,
    OllamaStatusOut,
    OverdueFollowUpOut,
    StatsOut,
    TransitionRequest,
)
from app.services import applications as svc
from app.services import backup, ollama_ctl
from app.services.fit_agent import (
    OllamaUnavailableError,
    analyze_application,
    preview_fit,
)

router = APIRouter(prefix="/api", tags=["api"])


@router.post("/companies", response_model=CompanyOut, status_code=201)
def create_company(payload: CompanyCreate, db: Session = Depends(get_db)):
    return svc.create_company(db, **payload.model_dump())


@router.get("/companies", response_model=list[CompanyOut])
def list_companies(db: Session = Depends(get_db)):
    return svc.list_companies(db)


@router.post("/applications", response_model=ApplicationOut, status_code=201)
def create_application(payload: ApplicationCreate, db: Session = Depends(get_db)):
    try:
        return svc.create_application(db, payload)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/applications", response_model=list[ApplicationOut])
def list_applications(
    stage: Stage | None = None,
    origin: str | None = None,
    db: Session = Depends(get_db),
):
    return svc.list_applications(db, stage=stage, origin=origin)


@router.get("/suggested", response_model=list[ApplicationOut])
def list_suggested(db: Session = Depends(get_db)):
    """Scouted wishlist jobs ranked by fit_score — the daily board feed."""
    return svc.list_suggested(db)


@router.get("/applications/{application_id}", response_model=ApplicationOut)
def get_application(application_id: int, db: Session = Depends(get_db)):
    try:
        return svc.get_application(db, application_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/applications/{application_id}", response_model=ApplicationOut)
def update_application(
    application_id: int, payload: ApplicationUpdate, db: Session = Depends(get_db)
):
    try:
        return svc.update_application(db, application_id, payload)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/applications/{application_id}", status_code=204)
def delete_application(application_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_application(db, application_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/applications/{application_id}/transition", response_model=ApplicationOut)
def transition_application(
    application_id: int, payload: TransitionRequest, db: Session = Depends(get_db)
):
    try:
        return svc.transition_application(db, application_id, payload.target)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/applications/{application_id}/transitions", response_model=list[Stage])
def list_allowed_transitions(application_id: int, db: Session = Depends(get_db)):
    try:
        app_row = svc.get_application(db, application_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return allowed_targets(app_row.stage)


@router.post(
    "/applications/{application_id}/followups",
    response_model=FollowUpOut,
    status_code=201,
)
def add_followup(
    application_id: int, payload: FollowUpCreate, db: Session = Depends(get_db)
):
    try:
        return svc.add_followup(db, application_id, payload.due_date, payload.note)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/followups/{followup_id}/complete", response_model=FollowUpOut)
def complete_followup(followup_id: int, db: Session = Depends(get_db)):
    try:
        return svc.complete_followup(db, followup_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/followups/overdue", response_model=list[OverdueFollowUpOut])
def list_overdue_followups(db: Session = Depends(get_db)):
    rows = svc.overdue_followups(db)
    return [
        OverdueFollowUpOut(
            id=f.id,
            application_id=f.application_id,
            due_date=f.due_date,
            note=f.note,
            done=f.done,
            created_at=f.created_at,
            role_title=f.application.role_title,
            company_name=f.application.company.name,
        )
        for f in rows
    ]


@router.get("/stats", response_model=StatsOut)
def get_stats(db: Session = Depends(get_db)):
    return svc.compute_stats(db)


@router.post("/applications/{application_id}/analyze", response_model=FitReportOut)
def analyze(application_id: int, payload: AnalyzeRequest, db: Session = Depends(get_db)):
    try:
        app_row = svc.get_application(db, application_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    try:
        return analyze_application(db, app_row, payload.job_description)
    except OllamaUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/fit/preview", response_model=FitPreviewOut)
def preview_fit_route(payload: FitPreviewRequest):
    """Score a job description against the resume without persisting.

    Used by the jobscout companion to decide whether a scraped posting is
    worth adding to the pipeline. Returns a coarse tier plus the full report.
    """
    try:
        tier, analysis, model_name = preview_fit(payload.job_description)
    except OllamaUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return FitPreviewOut(tier=tier, analysis=analysis, model_name=model_name)


@router.get("/ollama/status", response_model=OllamaStatusOut)
def ollama_status():
    return OllamaStatusOut(**ollama_ctl.status())


@router.post("/ollama/start", response_model=OllamaStatusOut)
def ollama_start():
    """Turn Ollama on for interactive fit analysis. Leaves it running until
    you hit Off (or the morning scout shuts it down)."""
    return OllamaStatusOut(**ollama_ctl.start())


@router.post("/ollama/stop", response_model=OllamaStatusOut)
def ollama_stop():
    """Unload the model and quit Ollama so it stops taxing the CPU/GPU."""
    return OllamaStatusOut(**ollama_ctl.stop(quit_app=True))


@router.post("/backup", status_code=201)
def create_backup():
    """Snapshot the database on demand, without stopping the app."""
    try:
        path = backup.create_backup()
    except backup.BackupError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"file": path.name, "counts": backup.summarize(path)}


@router.get("/backups")
def list_backups():
    return {
        "backups": [
            {"file": p.name, "bytes": p.stat().st_size} for p in backup.list_backups()
        ]
    }
