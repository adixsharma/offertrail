"""macOS calendar LaunchAgent for the 6:30 scout — not login autostart.

The agent fires once a day. It does not start at login and does not KeepAlive
the app. Detection lives here so the in-process APScheduler can step aside
when launchd already owns the morning run.
"""

from __future__ import annotations

import sys
from pathlib import Path

LAUNCHD_LABEL = "com.offertrail.scout"


def launchd_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"


def launchd_schedule_installed() -> bool:
    """True when the calendar LaunchAgent plist is present on this Mac."""
    return sys.platform == "darwin" and launchd_plist_path().is_file()
