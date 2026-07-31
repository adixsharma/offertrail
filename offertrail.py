#!/usr/bin/env python3
"""OfferTrail's single entrypoint. Everything you need is a subcommand here.

    python offertrail.py start              # web UI (in-process scout unless launchd owns it)
    python offertrail.py install-schedule   # macOS: 6:30 calendar job, not at login
    python offertrail.py scout --dry-run    # see what the scout would add
    python offertrail.py backup             # snapshot the database
    python offertrail.py doctor             # check the setup is sane

Run it with no arguments to see the full list.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
# Lets `python offertrail.py` work without installing the package first.
sys.path.insert(0, str(REPO_ROOT))

DEFAULT_API_PORT = int(os.getenv("OFFERTRAIL_PORT", "8000"))


def _print_header(text: str) -> None:
    print(f"\n{text}\n{'-' * len(text)}")


# --- start ------------------------------------------------------------------


def cmd_start(args: argparse.Namespace) -> int:
    """Serve the web app; schedule the scout in-process unless launchd owns it."""
    import uvicorn

    from app.config import get_settings
    from app.services.launchd_schedule import launchd_schedule_installed

    settings = get_settings()
    _warn_if_example_profile()

    when = f"{settings.scout_hour:02d}:{settings.scout_minute:02d}"
    if not settings.scout_enabled:
        print(f"Scout scheduling disabled. Open http://{args.host}:{args.port}")
    elif launchd_schedule_installed():
        print(
            f"Scout is on the macOS calendar job at {when} "
            f"(not in this process). Open http://{args.host}:{args.port}"
        )
    else:
        print(f"Scout scheduled daily at {when}. Open http://{args.host}:{args.port}")

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level,
    )
    return 0


# --- scout ------------------------------------------------------------------


def cmd_scout(args: argparse.Namespace) -> int:
    """Run the scout once against a already-running app."""
    from jobscout.run import run as run_jobscout

    _warn_if_example_profile()
    return run_jobscout(
        dry_run=args.dry_run,
        use_fit=False if args.no_fit else None,
        limit=args.limit,
    )


# --- backup / restore / export ----------------------------------------------


def cmd_backup(args: argparse.Namespace) -> int:
    from app.services import backup

    try:
        path = backup.create_backup()
    except backup.BackupError as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1

    counts = backup.summarize(path)
    print(f"Saved {path.relative_to(REPO_ROOT)}")
    for table, n in sorted(counts.items()):
        print(f"  {table}: {n}")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    from app.services import backup

    snapshot = Path(args.snapshot)
    if not snapshot.is_absolute():
        snapshot = REPO_ROOT / snapshot

    before = backup.summarize()
    after = backup.summarize(snapshot)
    if not after:
        print(f"Cannot read {snapshot}", file=sys.stderr)
        return 1

    print("Current database:", _counts_line(before) or "empty")
    print("Restoring:       ", _counts_line(after))
    if not args.yes and input("Replace the current database? [y/N] ").strip().lower() != "y":
        print("Cancelled.")
        return 1

    try:
        target = backup.restore_backup(snapshot)
    except backup.BackupError as exc:
        print(f"Restore failed: {exc}", file=sys.stderr)
        return 1

    print(f"Restored into {target}. The previous database was backed up first.")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from app.services import backup

    destination = Path(args.output) if args.output else None
    path = backup.export_json(destination)
    print(f"Exported to {path}")
    return 0


def cmd_backups(args: argparse.Namespace) -> int:
    from app.services import backup

    snapshots = backup.list_backups()
    if not snapshots:
        print("No backups yet. Run: python offertrail.py backup")
        return 0
    for path in snapshots:
        size_kb = path.stat().st_size / 1024
        print(f"{path.name}  {size_kb:>8.0f} KB")
    return 0


def _counts_line(counts: dict[str, int]) -> str:
    interesting = ("applications", "companies", "stage_events")
    return ", ".join(f"{counts[k]} {k}" for k in interesting if k in counts)


# --- prune ------------------------------------------------------------------


def cmd_prune(args: argparse.Namespace) -> int:
    """Remove scouted jobs whose location is outside your allowed countries.

    Only touches wishlist rows that came from the scout — anything you have
    actually applied to is left alone regardless of where it is.
    """
    from app.database import SessionLocal
    from app.domain.stages import Stage
    from app.models import Application
    from app.services import backup
    from app.services.profile import get_profile
    from jobscout import locations

    profile = get_profile()
    cities = profile.all_locations()

    with SessionLocal() as db:
        rows = (
            db.query(Application)
            .filter(Application.origin == "scout", Application.stage == Stage.WISHLIST)
            .all()
        )
        doomed = [
            a for a in rows
            if (a.location or a.company.location)
            and not locations.is_workable(a.location or a.company.location, cities)
        ]

        if not doomed:
            print("Nothing to prune — every suggested job is somewhere you can work.")
            return 0

        _print_header(f"{len(doomed)} suggested jobs outside your allowed countries")
        for a in doomed:
            where = a.location or a.company.location
            print(f"  {a.company.name:<20} {a.role_title[:44]:<46} {where}")

        if not args.yes:
            print(f"\nDry run. Re-run with --yes to delete these {len(doomed)} rows.")
            return 0

        backup.create_backup()
        for a in doomed:
            db.delete(a)
        db.commit()
        print(f"\nDeleted {len(doomed)} rows. A backup was taken first.")
    return 0


# --- macOS calendar schedule (not login autostart) --------------------------


def cmd_scout_scheduled(args: argparse.Namespace) -> int:
    """Ensure the API is up, then run the morning scout. Used by launchd."""
    from app.config import get_settings
    from app.services.scheduler import run_scout_now

    settings = get_settings()
    port = DEFAULT_API_PORT
    _ensure_api_running(port)

    # Point the scout at whatever we just started / found.
    from jobscout import config as scout_config

    scout_config.CONFIG["api_base_url"] = f"http://127.0.0.1:{port}"

    when = f"{settings.scout_hour:02d}:{settings.scout_minute:02d}"
    print(f"Running scheduled scout ({when})")
    return run_scout_now(manage_ollama=True)


def _api_is_up(port: int) -> bool:
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/stats", timeout=2) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _ensure_api_running(port: int) -> None:
    """Start uvicorn in the background if nothing is serving the API yet."""
    import time

    if _api_is_up(port):
        print(f"API already up on port {port}")
        return

    logs = _launchd_log_dir()
    out = open(logs / "api.out.log", "a", encoding="utf-8")
    err = open(logs / "api.err.log", "a", encoding="utf-8")
    print(f"Starting API on port {port}…")
    subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            str(REPO_ROOT / "offertrail.py"),
            "start",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(REPO_ROOT),
        stdout=out,
        stderr=err,
        start_new_session=True,
        env={**os.environ, "OFFERTRAIL_SCOUT_CATCH_UP": "false"},
    )

    deadline = time.time() + 45
    while time.time() < deadline:
        if _api_is_up(port):
            print("API ready")
            return
        time.sleep(0.5)
    raise SystemExit(f"API did not become ready on port {port} within 45s")


def _gui_domain() -> str:
    return f"gui/{os.getuid()}"


def _launchd_log_dir() -> Path:
    """Logs outside Documents — launchd is sandboxed away from ~/Documents.

    Writing StandardOut under the repo (often in Documents) fails with
    Operation not permitted / exit 78 on modern macOS. ~/Library/Logs is fine.
    """
    path = Path.home() / "Library" / "Logs" / "OfferTrail"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _launchctl_bootout(label: str, plist_path: Path) -> None:
    """Unregister a LaunchAgent. Prefer bootout; fall back to unload."""
    domain = _gui_domain()
    subprocess.run(
        ["launchctl", "bootout", f"{domain}/{label}"],
        capture_output=True,
        check=False,
    )
    subprocess.run(["launchctl", "unload", str(plist_path)], capture_output=True, check=False)


def _launchctl_bootstrap(plist_path: Path) -> subprocess.CompletedProcess:
    """Register a LaunchAgent so calendar changes actually take effect.

    On modern macOS, `launchctl load` is a no-op when the job is already
    registered — rewriting the plist alone never updates the trigger. bootout
    + bootstrap is the reliable reload.
    """
    domain = _gui_domain()
    result = subprocess.run(
        ["launchctl", "bootstrap", domain, str(plist_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return result
    # Older macOS / edge cases.
    return subprocess.run(
        ["launchctl", "load", str(plist_path)],
        capture_output=True,
        text=True,
        check=False,
    )


def cmd_install_schedule(args: argparse.Namespace) -> int:
    """Install a macOS calendar LaunchAgent for the daily scout — not at login."""
    if sys.platform != "darwin":
        print(
            "install-schedule is macOS-only. On Linux/Windows, keep the app "
            "running with `python offertrail.py start` (in-process cron).",
            file=sys.stderr,
        )
        return 1

    from app.config import get_settings
    from app.services.launchd_schedule import LAUNCHD_LABEL, launchd_plist_path

    # Remove the old KeepAlive agent if a previous release left it behind.
    legacy = Path.home() / "Library" / "LaunchAgents" / "com.offertrail.app.plist"
    if legacy.exists():
        _launchctl_bootout("com.offertrail.app", legacy)
        legacy.unlink()
        print("Removed legacy KeepAlive agent com.offertrail.app.plist")

    settings = get_settings()
    agents_dir = Path.home() / "Library" / "LaunchAgents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    plist_path = launchd_plist_path()
    logs = _launchd_log_dir()

    _launchctl_bootout(LAUNCHD_LABEL, plist_path)
    plist_path.write_text(
        _schedule_plist(
            python=sys.executable,
            logs=logs,
            hour=settings.scout_hour,
            minute=settings.scout_minute,
            label=LAUNCHD_LABEL,
        ),
        encoding="utf-8",
    )
    result = _launchctl_bootstrap(plist_path)
    if result.returncode != 0:
        print(f"Wrote {plist_path} but launchctl failed: {result.stderr.strip()}")
        return 1

    when = f"{settings.scout_hour:02d}:{settings.scout_minute:02d}"
    print(f"Installed {plist_path.name}.")
    print(f"The scout will fire daily at {when} via launchd.")
    print("It does NOT start at login and does NOT keep the app running.")
    print(f"Logs: {logs}")
    print("If macOS prompts to allow a background item, choose Allow.")
    print("Remove it with: python offertrail.py uninstall-schedule")
    return 0


def cmd_uninstall_schedule(args: argparse.Namespace) -> int:
    from app.services.launchd_schedule import LAUNCHD_LABEL, launchd_plist_path

    plist_path = launchd_plist_path()
    legacy = Path.home() / "Library" / "LaunchAgents" / "com.offertrail.app.plist"
    removed = False
    for label, path in ((LAUNCHD_LABEL, plist_path), ("com.offertrail.app", legacy)):
        if not path.exists():
            continue
        _launchctl_bootout(label, path)
        path.unlink()
        print(f"Removed {path.name}.")
        removed = True
    if not removed:
        print("No OfferTrail schedule is installed.")
    return 0


def cmd_install_autostart(args: argparse.Namespace) -> int:
    """Deprecated alias — KeepAlive login autostart was the wrong model."""
    print(
        "`install-autostart` is gone (it started the app at login and kept it "
        "alive).\n"
        "Use this instead — calendar job only, nothing at login:\n"
        "  python offertrail.py install-schedule"
    )
    return 1


def cmd_uninstall_autostart(args: argparse.Namespace) -> int:
    """Deprecated alias that still cleans up either agent."""
    print("Redirecting to uninstall-schedule…")
    return cmd_uninstall_schedule(args)


def _schedule_plist(*, python: str, logs: Path, hour: int, minute: int, label: str) -> str:
    # launchd's default PATH is /usr/bin:/bin — too narrow for Homebrew Ollama.
    path = os.environ.get("PATH", "/usr/bin:/bin")
    for extra in ("/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local" / "bin")):
        if extra not in path.split(":"):
            path = f"{extra}:{path}"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{label}</string>
    <key>ProgramArguments</key>
    <array>
        <string>{python}</string>
        <string>{REPO_ROOT / "offertrail.py"}</string>
        <string>scout-scheduled</string>
    </array>
    <key>WorkingDirectory</key>
    <string>{REPO_ROOT}</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>{path}</string>
    </dict>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>{hour}</integer>
        <key>Minute</key>
        <integer>{minute}</integer>
    </dict>
    <key>RunAtLoad</key>
    <false/>
    <key>StandardOutPath</key>
    <string>{logs / "scout.out.log"}</string>
    <key>StandardErrorPath</key>
    <string>{logs / "scout.err.log"}</string>
</dict>
</plist>
"""


# --- doctor -----------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace) -> int:
    """Check the things that usually go wrong on a fresh install."""
    from app.config import get_settings
    from app.services import backup
    from app.services.profile import get_profile

    settings = get_settings()
    problems = 0

    _print_header("Profile")
    profile = get_profile()
    if profile.is_example:
        print("  ! Using profile.example.toml — results will be generic.")
        print("    Fix: cp profile.example.toml profile.toml, then edit it.")
        problems += 1
    else:
        print(f"  ok  {profile.source_path.name} ({profile.name or 'unnamed'})")
        print(f"      {len(profile.target_roles)} target titles, "
              f"{len(profile.all_locations())} preferred cities, "
              f"countries: {', '.join(profile.countries)}")

    _print_header("Database")
    counts = backup.summarize()
    if counts:
        print(f"  ok  {_counts_line(counts)}")
    else:
        print("  --  empty; it will be created on first start")
    snapshots = backup.list_backups()
    print(f"  {'ok' if snapshots else '--'}  {len(snapshots)} backups")

    _print_header("Ollama")
    if shutil.which("ollama") is None:
        print("  !   `ollama` not on PATH. Install from https://ollama.com")
        problems += 1
    else:
        from app.services import ollama_ctl

        state = ollama_ctl.status()
        if state["running"]:
            has_model = any(settings.ollama_model in m for m in state["models_available"])
            print(f"  ok  running; model {settings.ollama_model} "
                  f"{'present' if has_model else 'MISSING'}")
            if not has_model:
                print(f"      Fix: ollama pull {settings.ollama_model}")
                problems += 1
        else:
            print("  --  not running (fine — the app starts it when needed)")

    _print_header("Schedule")
    from app.services.launchd_schedule import launchd_schedule_installed

    when = f"{settings.scout_hour:02d}:{settings.scout_minute:02d}"
    if not settings.scout_enabled:
        print("  --  disabled via OFFERTRAIL_SCOUT_ENABLED")
    elif launchd_schedule_installed():
        print(f"  ok  launchd calendar job at {when} (not at login, not KeepAlive)")
        print("      in-process cron is skipped to avoid a double scout")
    elif sys.platform == "darwin":
        print(f"  --  in-process {when} while the app is running")
        print("      macOS recommended: python offertrail.py install-schedule")
    else:
        print(f"  ok  in-process daily at {when} (keep `start` running)")

    print()
    print("All good." if problems == 0 else f"{problems} thing(s) to fix above.")
    return 0 if problems == 0 else 1


def _warn_if_example_profile() -> None:
    from app.services.profile import get_profile

    if get_profile().is_example:
        print(
            "Note: no profile.toml found, so jobs are being scored for the example\n"
            "      persona. Copy profile.example.toml to profile.toml and edit it.\n"
        )


# --- wiring -----------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="offertrail",
        description="Local-first job hunt tracker with an automatic morning job scout.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command")

    start = sub.add_parser("start", help="run the web app and the daily scout")
    start.add_argument("--host", default="127.0.0.1")
    start.add_argument("--port", type=int, default=int(os.getenv("OFFERTRAIL_PORT", "8000")))
    start.add_argument("--reload", action="store_true", help="auto-reload on code changes")
    start.add_argument("--log-level", default="info")
    start.set_defaults(func=cmd_start)

    scout = sub.add_parser("scout", help="run the job scout once (app must be running)")
    scout.add_argument("--dry-run", action="store_true", help="print picks, write nothing")
    scout.add_argument("--no-fit", action="store_true", help="skip the LLM, titles only")
    scout.add_argument("--limit", type=int, default=None, help="cap jobs added this run")
    scout.set_defaults(func=cmd_scout)

    sub.add_parser(
        "scout-scheduled",
        help="ensure API is up, then scout (used by macOS launchd)",
    ).set_defaults(func=cmd_scout_scheduled)

    sub.add_parser("backup", help="snapshot the database").set_defaults(func=cmd_backup)
    sub.add_parser("backups", help="list saved snapshots").set_defaults(func=cmd_backups)

    restore = sub.add_parser("restore", help="replace the database with a snapshot")
    restore.add_argument("snapshot", help="path to a .db file from backups/")
    restore.add_argument("--yes", action="store_true", help="skip the confirmation")
    restore.set_defaults(func=cmd_restore)

    export = sub.add_parser("export", help="dump everything to JSON")
    export.add_argument("-o", "--output", default=None)
    export.set_defaults(func=cmd_export)

    prune = sub.add_parser("prune", help="drop suggested jobs outside your countries")
    prune.add_argument("--yes", action="store_true", help="actually delete (default: dry run)")
    prune.set_defaults(func=cmd_prune)

    sub.add_parser(
        "install-schedule",
        help="macOS: fire the scout at 6:30 via launchd (not at login)",
    ).set_defaults(func=cmd_install_schedule)
    sub.add_parser(
        "uninstall-schedule",
        help="macOS: remove the launchd calendar job",
    ).set_defaults(func=cmd_uninstall_schedule)
    # Deprecated aliases — KeepAlive login start is gone on purpose.
    sub.add_parser(
        "install-autostart", help=argparse.SUPPRESS
    ).set_defaults(func=cmd_install_autostart)
    sub.add_parser(
        "uninstall-autostart", help=argparse.SUPPRESS
    ).set_defaults(func=cmd_uninstall_autostart)

    sub.add_parser("doctor", help="check the setup").set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
