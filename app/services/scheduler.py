"""Runs the job scout on a schedule, or catches up when you open the app.

On macOS, prefer `python offertrail.py install-schedule` — a calendar
LaunchAgent that fires at 6:30 without starting at login or keeping the app
alive. When that agent is installed, this module skips the in-process cron so
the scout never runs twice.

Elsewhere (or when launchd is not installed), APScheduler owns 6:30 inside the
web process. If the laptop was asleep at that time, `catch_up_if_missed` still
runs the scout shortly after a manual `start`.

The scout is blocking and slow (it waits on a local LLM), so it runs in a
worker thread and never touches the event loop.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import get_settings
from app.services import backup, ollama_ctl
from app.services.launchd_schedule import launchd_schedule_installed

log = logging.getLogger("offertrail.scheduler")

# Survives restarts, so a missed run is detectable after a reboot.
STATE_FILE = Path(__file__).resolve().parent.parent.parent / ".last_scout"

_scheduler: AsyncIOScheduler | None = None


def last_run_at() -> datetime | None:
    if not STATE_FILE.is_file():
        return None
    try:
        return datetime.fromisoformat(STATE_FILE.read_text(encoding="utf-8").strip())
    except (ValueError, OSError):
        return None


def _mark_run() -> None:
    try:
        STATE_FILE.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    except OSError as exc:
        log.warning("could not record scout run time: %s", exc)


def run_scout_now(*, limit: int | None = None, manage_ollama: bool = True) -> int:
    """Back up, wake the model, scout, then put the model back to sleep.

    Returns the scout's exit code. Blocking — call it in a thread.
    """
    from jobscout.run import run as run_jobscout

    try:
        snapshot = backup.create_backup()
        log.info("backed up database to %s", snapshot.name)
    except backup.BackupError as exc:
        log.warning("skipping pre-scout backup: %s", exc)

    started_model = False
    if manage_ollama:
        state = ollama_ctl.start()
        started_model = state.get("action") == "started"
        if not state.get("running"):
            log.warning("Ollama unavailable (%s) — scout will skip fit scoring", state.get("error"))

    try:
        code = run_jobscout(limit=limit)
    except Exception:
        log.exception("scout failed")
        code = 1
    finally:
        _mark_run()
        if manage_ollama and started_model:
            # Only shut down a model this run turned on. Leaving someone
            # else's session running is ruder than wasting a little memory.
            ollama_ctl.stop()

    return code


async def _scheduled_scout() -> None:
    log.info("starting scheduled scout")
    code = await asyncio.to_thread(run_scout_now)
    log.info("scheduled scout finished with exit code %s", code)


def _missed_todays_run(now: datetime, hour: int, minute: int) -> bool:
    scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < scheduled:
        return False  # Today's slot hasn't come round yet.
    previous = last_run_at()
    return previous is None or previous < scheduled


async def catch_up_if_missed() -> None:
    """Run the scout on startup if the machine was off at the scheduled time."""
    settings = get_settings()
    if not (settings.scout_enabled and settings.scout_catch_up):
        return
    if not _missed_todays_run(datetime.now(), settings.scout_hour, settings.scout_minute):
        return

    log.info("missed today's %02d:%02d scout — running it now",
             settings.scout_hour, settings.scout_minute)
    # Let the app finish binding its port before starting heavy work.
    await asyncio.sleep(5)
    await _scheduled_scout()


def start_scheduler() -> AsyncIOScheduler | None:
    """Register the daily scout. Returns None when scheduling is disabled."""
    global _scheduler
    settings = get_settings()
    if not settings.scout_enabled:
        log.info("scout scheduling disabled (OFFERTRAIL_SCOUT_ENABLED=false)")
        return None

    if launchd_schedule_installed():
        # launchd owns 6:30 on this Mac — stay out of its way.
        log.info(
            "launchd schedule installed (%s) — in-process 6:30 cron skipped; "
            "missed-run catch-up still active",
            "com.offertrail.scout",
        )
        return None

    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        _scheduled_scout,
        CronTrigger(hour=settings.scout_hour, minute=settings.scout_minute),
        id="daily_scout",
        # If the app was busy or briefly asleep, still run up to an hour late.
        misfire_grace_time=int(timedelta(hours=1).total_seconds()),
        coalesce=True,
        max_instances=1,
    )
    _scheduler.start()
    log.info("scout scheduled daily at %02d:%02d", settings.scout_hour, settings.scout_minute)
    return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def next_run_at() -> datetime | None:
    if _scheduler is None:
        return None
    job = _scheduler.get_job("daily_scout")
    return job.next_run_time if job else None
