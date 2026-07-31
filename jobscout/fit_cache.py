"""Lightweight SQLite cache of Ollama fit results.

Avoids re-scoring the same job description on later runs (big CPU/heat saver).
Rows older than `ttl_days` are deleted automatically on open.

DB lives next to the scout: jobscout/fit_cache.db (not the app CRM DB).
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

_DB_PATH = Path(__file__).resolve().parent / "fit_cache.db"
_DEFAULT_TTL_DAYS = 45  # middle of the 30–60 day window
# Bump when fit gates/prompt change so stale optimistic scores aren't reused.
CACHE_VERSION = "yoe-gate-v1"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fit_cache (
            jd_hash     TEXT PRIMARY KEY,
            job_url     TEXT,
            tier        TEXT NOT NULL,
            analysis    TEXT NOT NULL,
            role_fit    REAL,
            skills      REAL,
            likelihood  REAL,
            reason      TEXT,
            created_at  TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_fit_cache_url ON fit_cache(job_url)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_fit_cache_created ON fit_cache(created_at)"
    )
    return conn


def jd_hash(job_description: str) -> str:
    """Stable key — same 12k truncate the API uses.

    Prefix with CACHE_VERSION so prompt/gate changes bust stale optimistic
    scores (e.g. llama calling a 7+ YOE role 'junior').
    """
    text = (job_description or "").strip()[:12000]
    return hashlib.sha256(f"{CACHE_VERSION}\n{text}".encode("utf-8")).hexdigest()


def prune(ttl_days: int = _DEFAULT_TTL_DAYS) -> int:
    """Delete expired rows. Returns how many were removed."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=ttl_days)).isoformat()
    with _connect() as conn:
        cur = conn.execute("DELETE FROM fit_cache WHERE created_at < ?", (cutoff,))
        conn.commit()
        return cur.rowcount or 0


def get(job_description: str, job_url: str | None = None) -> dict | None:
    """Return a cached row dict, or None on miss/expired.

    Keyed only by versioned JD hash (not URL) so gate/prompt bumps bust
    stale optimistic scores even when the posting URL is unchanged.
    """
    _ = job_url  # call-site compat; do not URL-fallback across cache versions
    h = jd_hash(job_description)
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM fit_cache WHERE jd_hash = ?", (h,)
        ).fetchone()
        return dict(row) if row else None


def put(
    job_description: str,
    *,
    tier: str,
    analysis: str,
    role_fit: float,
    skills: float,
    likelihood: float,
    reason: str = "",
    job_url: str | None = None,
) -> None:
    """Upsert a fit result. Analysis is kept so reasons survive re-runs."""
    h = jd_hash(job_description)
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO fit_cache
                (jd_hash, job_url, tier, analysis, role_fit, skills, likelihood, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(jd_hash) DO UPDATE SET
                job_url=excluded.job_url,
                tier=excluded.tier,
                analysis=excluded.analysis,
                role_fit=excluded.role_fit,
                skills=excluded.skills,
                likelihood=excluded.likelihood,
                reason=excluded.reason,
                created_at=excluded.created_at
            """,
            (
                h,
                (job_url or "").strip() or None,
                tier,
                analysis,
                role_fit,
                skills,
                likelihood,
                reason,
                now,
            ),
        )
        conn.commit()
