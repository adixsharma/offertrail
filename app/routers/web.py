"""Server-rendered UI (Jinja2 + HTMX).

Full pages redirect after form posts; HTMX endpoints return partials that swap
in place (stage changes, follow-up completion, fit analysis, Ollama controls).
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from sqlalchemy.orm import Session

from app.database import get_db
from app.domain.stages import InvalidTransitionError, Stage, allowed_targets, is_terminal
from app.schemas import ApplicationCreate, ApplicationUpdate
from app.services import applications as svc
from app.services import ollama_ctl
from app.services.fit_agent import OllamaUnavailableError, analyze_application

router = APIRouter(include_in_schema=False)

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))
templates.env.globals.update(
    Stage=Stage, allowed_targets=allowed_targets, is_terminal=is_terminal, today=date.today
)


def md_lite(text: str) -> Markup:
    """Render the fit report's constrained markdown (## headings, - bullets).

    Escapes everything first, so model output can't inject HTML.
    """
    out: list[str] = []
    in_list = False
    for raw_line in text.splitlines():
        line = html_lib.escape(raw_line.strip())
        if line.startswith("- ") and (out or line):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{line[2:]}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if line.startswith("## "):
            out.append(f"<h3>{line[3:]}</h3>")
        elif line:
            out.append(f"<p>{line}</p>")
    if in_list:
        out.append("</ul>")
    return Markup("\n".join(out))


def why_line(notes: str | None) -> str:
    """Pull the 'Why: …' sentence out of a scout note for the board cards."""
    if not notes:
        return ""
    for line in notes.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("why:"):
            return stripped[4:].strip()
    for line in notes.splitlines()[1:]:
        if line.strip():
            return line.strip()
    return ""


def scout_card(notes: str | None) -> dict:
    """Parse jobscout note text into structured card fields for the board UI."""
    out = {
        "why": "",
        "likely": "",
        "early_career": False,
        "skills": None,
        "role": None,
        "get_it": None,
        "company": None,
        "product": None,
        "header": "",
    }
    if not notes:
        return out
    lines = [ln.strip() for ln in notes.splitlines() if ln.strip()]
    if lines:
        out["header"] = lines[0]
        if "early-career" in lines[0].lower():
            out["early_career"] = True
        m = re.search(r"likely:\s*([^·\n]+)", lines[0], re.IGNORECASE)
        if m:
            out["likely"] = m.group(1).strip()
    for line in lines:
        low = line.lower()
        if low.startswith("why:"):
            out["why"] = line[4:].strip()
        elif low.startswith("scores"):
            for key, pat in (
                ("skills", r"skills\s+([0-9.]+)"),
                ("role", r"role\s+([0-9.]+)"),
                ("get_it", r"get-it\s+([0-9.]+)"),
                ("company", r"company\s*\([^)]*\)\s*([0-9.]+)"),
                ("product", r"product\s+([0-9.]+)"),
            ):
                mm = re.search(pat, line, re.IGNORECASE)
                if mm:
                    out[key] = mm.group(1)
    if not out["why"] and len(lines) > 1:
        out["why"] = lines[1]
    return out


templates.env.filters["md_lite"] = md_lite
templates.env.filters["why_line"] = why_line
templates.env.filters["scout_card"] = scout_card


def _stage_panel(request: Request, db: Session, application_id: int, error: str | None = None):
    app_row = svc.get_application(db, application_id)
    return templates.TemplateResponse(
        request,
        "partials/_stage_panel.html",
        {"app_row": app_row, "error": error},
    )


def _ollama_bar(request: Request):
    return templates.TemplateResponse(
        request, "partials/_ollama_bar.html", {"ollama": ollama_ctl.status()}
    )


@router.get("/", response_class=HTMLResponse)
def suggested_board(request: Request, db: Session = Depends(get_db)):
    """Home = daily suggested job board (scouted wishlist), not the CRM."""
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "suggestions": svc.list_suggested(db),
            "suggested_count": svc.suggested_count(db),
            "stats": svc.compute_stats(db),
            "ollama": ollama_ctl.status(),
            "active_nav": "suggested",
        },
    )


@router.get("/pipeline", response_class=HTMLResponse)
def pipeline(request: Request, stage: Stage | None = None, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request,
        "pipeline.html",
        {
            "applications": svc.list_applications(db, stage=stage),
            "stats": svc.compute_stats(db),
            "overdue": svc.overdue_followups(db),
            "active_stage": stage,
            "ollama": ollama_ctl.status(),
            "active_nav": "pipeline",
        },
    )


@router.get("/applications/new", response_class=HTMLResponse)
def new_application_form(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request,
        "form.html",
        {
            "app_row": None,
            "companies": svc.list_companies(db),
            "ollama": ollama_ctl.status(),
            "active_nav": "new",
        },
    )


@router.post("/applications")
def create_application_form(
    company_name: str = Form(...),
    role_title: str = Form(...),
    job_url: str = Form(""),
    salary_min: str = Form(""),
    salary_max: str = Form(""),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    company = svc.get_or_create_company(db, company_name.strip())
    app_row = svc.create_application(
        db,
        ApplicationCreate(
            company_id=company.id,
            role_title=role_title.strip(),
            job_url=job_url.strip() or None,
            salary_min=int(salary_min) if salary_min.strip() else None,
            salary_max=int(salary_max) if salary_max.strip() else None,
            notes=notes.strip() or None,
            origin="manual",
        ),
    )
    return RedirectResponse(f"/applications/{app_row.id}", status_code=303)


@router.get("/applications/{application_id}", response_class=HTMLResponse)
def application_detail(request: Request, application_id: int, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request,
        "detail.html",
        {
            "app_row": svc.get_application(db, application_id),
            "ollama": ollama_ctl.status(),
            "active_nav": "pipeline",
        },
    )


@router.get("/applications/{application_id}/edit", response_class=HTMLResponse)
def edit_application_form(request: Request, application_id: int, db: Session = Depends(get_db)):
    return templates.TemplateResponse(
        request,
        "form.html",
        {
            "app_row": svc.get_application(db, application_id),
            "companies": svc.list_companies(db),
            "ollama": ollama_ctl.status(),
            "active_nav": "pipeline",
        },
    )


@router.post("/applications/{application_id}/edit")
def update_application_form(
    application_id: int,
    role_title: str = Form(...),
    job_url: str = Form(""),
    salary_min: str = Form(""),
    salary_max: str = Form(""),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    svc.update_application(
        db,
        application_id,
        ApplicationUpdate(
            role_title=role_title.strip(),
            job_url=job_url.strip() or None,
            salary_min=int(salary_min) if salary_min.strip() else None,
            salary_max=int(salary_max) if salary_max.strip() else None,
            notes=notes.strip() or None,
        ),
    )
    return RedirectResponse(f"/applications/{application_id}", status_code=303)


@router.post("/applications/{application_id}/delete")
def delete_application_form(application_id: int, db: Session = Depends(get_db)):
    svc.delete_application(db, application_id)
    return RedirectResponse("/", status_code=303)


@router.post("/applications/{application_id}/dismiss")
def dismiss_suggestion(application_id: int, db: Session = Depends(get_db)):
    """Pass on a scouted job — mark withdrawn so it leaves the board."""
    app_row = svc.get_application(db, application_id)
    if app_row.stage == Stage.WISHLIST:
        try:
            svc.transition_application(db, application_id, Stage.WITHDRAWN)
        except InvalidTransitionError:
            svc.delete_application(db, application_id)
    return RedirectResponse("/", status_code=303)


@router.post("/applications/{application_id}/apply")
def mark_applied(application_id: int, db: Session = Depends(get_db)):
    """Promote a suggestion into the tracked pipeline as Applied."""
    try:
        svc.transition_application(db, application_id, Stage.APPLIED)
    except InvalidTransitionError:
        pass
    return RedirectResponse(f"/applications/{application_id}", status_code=303)


# --- HTMX partial endpoints -----------------------------------------------------


@router.get("/ollama/bar", response_class=HTMLResponse)
def ollama_bar(request: Request):
    return _ollama_bar(request)


@router.post("/ollama/start", response_class=HTMLResponse)
def ollama_start(request: Request):
    ollama_ctl.start()
    return _ollama_bar(request)


@router.post("/ollama/stop", response_class=HTMLResponse)
def ollama_stop(request: Request):
    ollama_ctl.stop(quit_app=True)
    return _ollama_bar(request)


@router.post("/applications/{application_id}/stage", response_class=HTMLResponse)
def change_stage(
    request: Request,
    application_id: int,
    target: Stage = Form(...),
    db: Session = Depends(get_db),
):
    try:
        svc.transition_application(db, application_id, target)
        return _stage_panel(request, db, application_id)
    except InvalidTransitionError as exc:
        return _stage_panel(request, db, application_id, error=str(exc))


@router.post("/applications/{application_id}/followups", response_class=HTMLResponse)
def add_followup(
    request: Request,
    application_id: int,
    due_date: date = Form(...),
    note: str = Form(...),
    db: Session = Depends(get_db),
):
    svc.add_followup(db, application_id, due_date, note.strip())
    app_row = svc.get_application(db, application_id)
    return templates.TemplateResponse(
        request, "partials/_followups.html", {"app_row": app_row}
    )


@router.post("/followups/{followup_id}/complete", response_class=HTMLResponse)
def complete_followup(request: Request, followup_id: int, db: Session = Depends(get_db)):
    followup = svc.complete_followup(db, followup_id)
    app_row = svc.get_application(db, followup.application_id)
    return templates.TemplateResponse(
        request, "partials/_followups.html", {"app_row": app_row}
    )


@router.post("/applications/{application_id}/analyze", response_class=HTMLResponse)
def analyze(
    request: Request,
    application_id: int,
    job_description: str = Form(...),
    db: Session = Depends(get_db),
):
    app_row = svc.get_application(db, application_id)
    error = None
    if len(job_description.strip()) < 20:
        error = "Paste the full job description (at least a few sentences)."
    else:
        try:
            analyze_application(db, app_row, job_description)
            app_row = svc.get_application(db, application_id)
        except OllamaUnavailableError as exc:
            error = str(exc)
    return templates.TemplateResponse(
        request, "partials/_fit_panel.html", {"app_row": app_row, "error": error}
    )
