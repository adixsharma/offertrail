"""Cheap, deterministic prefilter — runs before the LLM.

Prefilter = relevance (software/CS-adjacent + geography you might take).
Fit/rank = landability. Keep this gate wide enough that real eng roles reach
Ollama; Senior/Staff still die on title_exclude.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone

from jobscout import locations


def _title_has_exclude(title: str, excludes: list[str]) -> bool:
    """Phrases (with a space) match as substrings; single tokens match as whole
    words, so 'staff' kills 'Staff Engineer' but not 'staffing'."""
    for tok in excludes:
        tok = tok.lower().strip()
        if not tok:
            continue
        if " " in tok or "." in tok:
            if tok in title:
                return True
        elif re.search(rf"\b{re.escape(tok)}\b", title):
            return True
    return False


def _has_any(title: str, tokens: list[str]) -> bool:
    return any(tok.lower().strip() and tok.lower().strip() in title for tok in tokens)


def cs_discipline_ok(title: str, cfg: dict) -> bool:
    """Reject EE/ME/manufacturing/etc. unless the title is clearly software.

    'Early Career Mechanical Engineer' → False
    'Embedded Software Engineer' → True (software override)
    'Electrical Engineer I' → False
    """
    t = (title or "").lower()
    disciplines = cfg.get("non_cs_disciplines") or []
    if not disciplines:
        return True
    if not _has_any(t, disciplines):
        return True
    # Discipline word present — only OK if software signal is also present.
    return _has_any(t, cfg.get("software_override") or ["software", "firmware", "swe"])


def title_ok(title: str, cfg: dict) -> bool:
    t = (title or "").lower()
    if not t:
        return False
    includes = [s.lower() for s in cfg.get("title_include", [])]
    if includes and not any(inc.strip() and inc in t for inc in includes):
        return False
    if _title_has_exclude(t, cfg.get("title_exclude", [])):
        return False
    if not cs_discipline_ok(t, cfg):
        return False
    return True


def _profile_cities(cfg: dict) -> list[str]:
    return [*cfg.get("primary_locations", []), *cfg.get("secondary_locations", [])]


def location_ok(location: str, cfg: dict) -> bool:
    """Pass locations in a country from the profile; reject everything else.

    Preferred cities are only a ranking nudge later, so this gate stays wide
    enough to accept any US location — it just refuses to call Toronto or
    Warsaw a commutable job.
    """
    return locations.is_workable(
        location,
        _profile_cities(cfg),
        allow_blank=not cfg.get("require_location_match", False),
    )


def salary_ok(job: dict, cfg: dict) -> bool:
    floor = cfg.get("salary_floor")
    if not floor:
        return True
    smax = job.get("salary_max")
    if smax is None:
        return True  # unknown comp shouldn't be auto-rejected
    return smax >= floor


def posting_is_fresh(job: dict, cfg: dict) -> bool:
    """Reject listings that have been open long enough to be a ghost posting.

    Boards keep evergreen reqs open for months to build a candidate pipeline.
    They rarely convert, and they crowd out genuinely new openings.
    """
    max_age = cfg.get("max_posting_age_days")
    if not max_age:
        return True
    posted = job.get("posted_at")
    if not posted:
        return True  # No date published — don't punish the posting for it.
    return (datetime.now(timezone.utc) - posted).days <= int(max_age)


def prefilter(job: dict, cfg: dict) -> bool:
    """True if the posting survives the cheap gate, before any LLM call."""
    from jobscout.yoe import yoe_too_high

    return (
        title_ok(job.get("role_title", ""), cfg)
        and location_ok(job.get("location", ""), cfg)
        and salary_ok(job, cfg)
        and posting_is_fresh(job, cfg)
        and not yoe_too_high(job.get("description", "") or "", cfg)
    )


def reject_reason(job: dict, cfg: dict) -> str:
    """Single primary reason a job failed prefilter (for diagnostics)."""
    from jobscout.yoe import yoe_too_high

    title = job.get("role_title", "") or ""
    t = title.lower()
    if not t:
        return "empty_title"
    includes = [s.lower() for s in cfg.get("title_include", [])]
    if includes and not any(inc.strip() and inc in t for inc in includes):
        return "title_miss"
    if _title_has_exclude(t, cfg.get("title_exclude", [])):
        return "exclude"
    if not cs_discipline_ok(title, cfg):
        return "non_cs"
    if not location_ok(job.get("location", ""), cfg):
        # Separate the two so the dry-run log distinguishes "wrong country"
        # from "no location we could read".
        loc = job.get("location", "") or ""
        return "non_us" if locations.has_non_us_marker(loc.lower()) else "loc"
    if not salary_ok(job, cfg):
        return "salary"
    if not posting_is_fresh(job, cfg):
        return "stale"
    if yoe_too_high(job.get("description", "") or "", cfg):
        return "yoe"
    return "ok"


def diagnose_rejects(jobs: list[dict], cfg: dict, examples: int = 3) -> str:
    """One-line breakdown when a board yields 0 plausible survivors."""
    counts: Counter[str] = Counter()
    samples: dict[str, list[str]] = {}
    for j in jobs:
        reason = reject_reason(j, cfg)
        if reason == "ok":
            continue
        counts[reason] += 1
        bucket = samples.setdefault(reason, [])
        if len(bucket) < examples:
            title = (j.get("role_title") or "?")[:48]
            loc = (j.get("location") or "?")[:24]
            bucket.append(f"{title} [{loc}]")
    if not counts:
        return "no rejects?"
    parts = [f"{k}={v}" for k, v in counts.most_common()]
    ex = []
    for reason, _ in counts.most_common(2):
        for s in samples.get(reason, [])[:2]:
            ex.append(f"{reason}: {s}")
    detail = f" — e.g. {'; '.join(ex)}" if ex else ""
    return ", ".join(parts) + detail
