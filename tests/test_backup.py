"""Backup and restore tests.

These matter more than most: the whole point of the feature is that it works
on the one day you need it, so the tests check real row counts survive a
round trip rather than just that files appear.
"""

import sqlite3

import pytest

from app.services import backup


@pytest.fixture()
def live_db(tmp_path, monkeypatch):
    """A small database standing in for the real one."""
    db_path = tmp_path / "offertrail.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE applications (id INTEGER PRIMARY KEY, role_title TEXT)")
    conn.execute("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT)")
    conn.executemany(
        "INSERT INTO applications (role_title) VALUES (?)",
        [(f"Engineer {i}",) for i in range(7)],
    )
    conn.execute("INSERT INTO companies (name) VALUES ('Example Co')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(backup, "database_path", lambda: db_path)
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path / "backups")
    return db_path


def test_backup_preserves_every_row(live_db):
    snapshot = backup.create_backup()
    assert snapshot.exists()
    assert backup.summarize(snapshot)["applications"] == 7


def test_backup_refuses_when_there_is_no_database(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "database_path", lambda: tmp_path / "missing.db")
    with pytest.raises(backup.BackupError):
        backup.create_backup()


def test_old_snapshots_are_pruned(live_db, monkeypatch):
    from app.config import Settings, get_settings

    get_settings.cache_clear()
    monkeypatch.setattr("app.services.backup.get_settings", lambda: Settings(backup_keep=2))

    directory = live_db.parent / "backups"
    directory.mkdir(exist_ok=True)
    for n in range(5):
        (directory / f"offertrail-2026010{n}-000000.db").write_bytes(b"stale")

    backup.prune_backups(directory)
    assert len(list(directory.glob("offertrail-*.db"))) == 2


def test_restore_rejects_a_file_that_is_not_a_database(live_db, tmp_path):
    junk = tmp_path / "offertrail-broken.db"
    junk.write_text("this is not a database")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(junk)


def test_restore_brings_back_deleted_rows(live_db):
    snapshot = backup.create_backup()

    conn = sqlite3.connect(live_db)
    conn.execute("DELETE FROM applications")
    conn.commit()
    conn.close()
    assert backup.summarize(live_db)["applications"] == 0

    backup.restore_backup(snapshot)
    assert backup.summarize(live_db)["applications"] == 7


def test_summarize_of_a_missing_file_is_empty(tmp_path):
    assert backup.summarize(tmp_path / "nope.db") == {}
