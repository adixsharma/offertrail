"""Tests for the missed-run catch-up.

Scheduling in-process means nothing fires while the app is closed, so this
logic is what stops a closed laptop from silently skipping a morning. It is
worth testing precisely.
"""

from datetime import datetime, timedelta

import pytest

from app.services import scheduler


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "STATE_FILE", tmp_path / ".last_scout")


def _record(when: datetime) -> None:
    scheduler.STATE_FILE.write_text(when.isoformat(timespec="seconds"), encoding="utf-8")


def test_before_the_scheduled_time_nothing_is_missed():
    now = datetime(2026, 7, 30, 5, 0)
    assert scheduler._missed_todays_run(now, 6, 30) is False


def test_after_the_time_with_no_history_counts_as_missed():
    now = datetime(2026, 7, 30, 9, 0)
    assert scheduler._missed_todays_run(now, 6, 30) is True


def test_already_ran_today_is_not_missed():
    now = datetime(2026, 7, 30, 9, 0)
    _record(datetime(2026, 7, 30, 6, 30))
    assert scheduler._missed_todays_run(now, 6, 30) is False


def test_yesterdays_run_does_not_count_for_today():
    now = datetime(2026, 7, 30, 9, 0)
    _record(datetime(2026, 7, 29, 6, 30))
    assert scheduler._missed_todays_run(now, 6, 30) is True


def test_exactly_at_the_scheduled_minute_counts_as_due():
    now = datetime(2026, 7, 30, 6, 30)
    assert scheduler._missed_todays_run(now, 6, 30) is True


def test_unreadable_state_file_is_treated_as_no_history():
    scheduler.STATE_FILE.write_text("not a timestamp", encoding="utf-8")
    assert scheduler.last_run_at() is None
    assert scheduler._missed_todays_run(datetime(2026, 7, 30, 9, 0), 6, 30) is True


def test_catch_up_does_nothing_when_disabled(monkeypatch):
    import asyncio

    from app.config import Settings

    monkeypatch.setattr(scheduler, "get_settings", lambda: Settings(scout_catch_up=False))
    called = False

    async def fail():
        nonlocal called
        called = True

    monkeypatch.setattr(scheduler, "_scheduled_scout", fail)
    asyncio.run(scheduler.catch_up_if_missed())
    assert called is False


def test_start_scheduler_returns_nothing_when_scouting_is_off(monkeypatch):
    from app.config import Settings

    monkeypatch.setattr(scheduler, "get_settings", lambda: Settings(scout_enabled=False))
    assert scheduler.start_scheduler() is None


def test_in_process_cron_skipped_when_launchd_owns_the_morning(monkeypatch):
    from app.config import Settings

    monkeypatch.setattr(
        scheduler, "get_settings", lambda: Settings(scout_enabled=True)
    )
    monkeypatch.setattr(scheduler, "launchd_schedule_installed", lambda: True)
    assert scheduler.start_scheduler() is None


def test_catch_up_still_runs_when_launchd_owns_the_morning(monkeypatch):
    """launchd skips the cron, but a missed morning still catches up on start."""
    import asyncio

    from app.config import Settings

    monkeypatch.setattr(
        scheduler,
        "get_settings",
        lambda: Settings(scout_enabled=True, scout_catch_up=True, scout_hour=6, scout_minute=30),
    )
    monkeypatch.setattr(scheduler, "launchd_schedule_installed", lambda: True)
    monkeypatch.setattr(scheduler, "_missed_todays_run", lambda now, h, m: True)

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(scheduler.asyncio, "sleep", no_wait)
    called = False

    async def mark():
        nonlocal called
        called = True

    monkeypatch.setattr(scheduler, "_scheduled_scout", mark)
    asyncio.run(scheduler.catch_up_if_missed())
    assert called is True


def test_scheduled_job_is_registered_for_the_configured_time(monkeypatch):
    """AsyncIOScheduler needs a running loop, same as it has in the lifespan."""
    import asyncio

    from app.config import Settings

    # conftest disables scouting for every test, so opt back in explicitly.
    monkeypatch.setattr(
        scheduler,
        "get_settings",
        lambda: Settings(scout_enabled=True, scout_hour=7, scout_minute=15),
    )
    monkeypatch.setattr(scheduler, "launchd_schedule_installed", lambda: False)

    async def check():
        sched = scheduler.start_scheduler()
        try:
            job = sched.get_job("daily_scout")
            assert job is not None
            assert job.next_run_time.hour == 7
            assert job.next_run_time.minute == 15
            # A brief outage shouldn't skip the day entirely.
            assert job.misfire_grace_time == int(timedelta(hours=1).total_seconds())
        finally:
            scheduler.shutdown_scheduler()

    asyncio.run(check())
