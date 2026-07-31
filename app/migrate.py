"""Adds missing columns to an existing SQLite file, which create_all won't do.

An Alembic revision ships for every change here, but this keeps `offertrail
start` working with zero setup on a database that predates the column. Every
statement is additive — nothing here drops or rewrites existing rows.
"""

from __future__ import annotations

from sqlalchemy import inspect, text

from app.database import engine


_APPLICATION_COLUMNS: dict[str, str] = {
    "origin": "VARCHAR(20) DEFAULT 'manual'",
    "fit_score": "FLOAT",
    "fit_tier": "VARCHAR(20)",
    "source_tag": "VARCHAR(100)",
    "location": "VARCHAR(200)",
}


def ensure_schema() -> None:
    """Add any missing Application columns on the live SQLite file."""
    if engine.dialect.name != "sqlite":
        return
    insp = inspect(engine)
    if "applications" not in insp.get_table_names():
        return
    existing = {c["name"] for c in insp.get_columns("applications")}
    with engine.begin() as conn:
        for name, ddl in _APPLICATION_COLUMNS.items():
            if name not in existing:
                conn.execute(text(f"ALTER TABLE applications ADD COLUMN {name} {ddl}"))
        # Backfill: anything whose notes start with the scout marker is a suggestion.
        if "origin" not in existing:
            conn.execute(
                text(
                    "UPDATE applications SET origin = 'scout' "
                    "WHERE notes LIKE '★%'"
                )
            )
            conn.execute(
                text("UPDATE applications SET origin = 'manual' WHERE origin IS NULL")
            )
        # Existing rows only knew the company's location. It's the best guess
        # available for jobs scouted before per-job locations were stored.
        if "location" not in existing:
            conn.execute(
                text(
                    "UPDATE applications SET location = ("
                    "  SELECT companies.location FROM companies"
                    "  WHERE companies.id = applications.company_id"
                    ") WHERE location IS NULL"
                )
            )
