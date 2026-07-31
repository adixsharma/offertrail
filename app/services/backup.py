"""Snapshots of the job database, so a bad run can't cost you months of work.

Two formats, because they fail differently:

- A `.db` snapshot taken through SQLite's online backup API. Safe to run while
  the app is serving requests, which a plain file copy is not — copying a file
  mid-write can capture a torn page and produce a database that won't open.
- A JSON export, which survives things a `.db` restore can't. If a schema
  migration goes wrong, an old binary snapshot is awkward to recover from;
  JSON can always be read and re-imported.

A snapshot is taken automatically before every scheduled scout, since that is
the only thing that writes to the database unattended.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import inspect, text

from app.config import get_settings
from app.database import engine

BACKUP_DIR = Path(__file__).resolve().parent.parent.parent / "backups"


class BackupError(RuntimeError):
    """Raised when a backup or restore can't be completed."""


def database_path() -> Path:
    """Filesystem path behind the configured SQLite URL."""
    url = get_settings().database_url
    if not url.startswith("sqlite"):
        raise BackupError(f"Backups only support SQLite, not: {url}")
    raw = url.split("///", 1)[-1]
    return Path(raw).expanduser().resolve()


def create_backup(directory: Path | None = None, label: str = "") -> Path:
    """Write a timestamped snapshot and prune old ones. Returns the new file."""
    source = database_path()
    if not source.exists():
        raise BackupError(f"No database at {source} yet — nothing to back up.")

    target_dir = directory or BACKUP_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    destination = _unique_path(target_dir, label)

    src = sqlite3.connect(str(source))
    try:
        dst = sqlite3.connect(str(destination))
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()

    prune_backups(target_dir)
    return destination


def _unique_path(directory: Path, label: str = "") -> Path:
    """Never reuse a filename. Two backups in the same second must not collide.

    Restoring immediately after a backup used to overwrite the very snapshot
    being restored from, because the safety copy taken first landed on the
    same timestamp.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = f"-{label}" if label else ""
    candidate = directory / f"offertrail-{stamp}{suffix}.db"
    counter = 1
    while candidate.exists():
        candidate = directory / f"offertrail-{stamp}{suffix}-{counter}.db"
        counter += 1
    return candidate


def prune_backups(directory: Path | None = None) -> list[Path]:
    """Delete all but the newest `backup_keep` snapshots. Returns what went."""
    target_dir = directory or BACKUP_DIR
    keep = max(1, get_settings().backup_keep)
    snapshots = sorted(target_dir.glob("offertrail-*.db"), reverse=True)
    removed = []
    for stale in snapshots[keep:]:
        stale.unlink(missing_ok=True)
        removed.append(stale)
    return removed


def list_backups(directory: Path | None = None) -> list[Path]:
    """Newest first."""
    target_dir = directory or BACKUP_DIR
    if not target_dir.is_dir():
        return []
    return sorted(target_dir.glob("offertrail-*.db"), reverse=True)


def restore_backup(snapshot: Path) -> Path:
    """Replace the live database with a snapshot.

    The database being replaced is itself backed up first, so a mistaken
    restore is always reversible.
    """
    snapshot = Path(snapshot).expanduser().resolve()
    if not snapshot.is_file():
        raise BackupError(f"No such backup: {snapshot}")

    # Fail before touching anything if the snapshot is unreadable.
    try:
        probe = sqlite3.connect(f"file:{snapshot}?mode=ro", uri=True)
        probe.execute("SELECT count(*) FROM applications").fetchone()
        probe.close()
    except sqlite3.Error as exc:
        raise BackupError(f"{snapshot.name} is not a usable OfferTrail database: {exc}") from exc

    target = database_path()
    if target.exists():
        create_backup(label="pre-restore")
    engine.dispose()
    shutil.copy2(snapshot, target)
    return target


def export_json(destination: Path | None = None) -> Path:
    """Dump every table to JSON — the format that outlives schema changes."""
    target_dir = BACKUP_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    if destination is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        destination = target_dir / f"offertrail-{stamp}.json"

    inspector = inspect(engine)
    payload: dict[str, object] = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "tables": {},
    }
    with engine.connect() as conn:
        for table in inspector.get_table_names():
            if table == "alembic_version":
                continue
            rows = conn.execute(text(f"SELECT * FROM {table}")).mappings().all()
            payload["tables"][table] = [
                {k: _jsonable(v) for k, v in row.items()} for row in rows
            ]

    destination.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return destination


def _jsonable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def summarize(path: Path | None = None) -> dict[str, int]:
    """Row counts, used to prove a backup or restore did what it claimed."""
    target = Path(path) if path else database_path()
    if not target.exists():
        return {}
    conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    try:
        counts = {}
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
        ).fetchall()
        for (name,) in tables:
            counts[name] = conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        return counts
    finally:
        conn.close()
