"""Resume-fit gate — delegates to the app's Ollama endpoint, then parses the
report into a tier, a one-line reason, and per-dimension scores used by ranking.

We call POST /api/fit/preview rather than talking to Ollama directly so the fit
prompt stays a single source of truth (shared with the web UI's Analyze button).

Results are cached in a tiny local SQLite file (jobscout/fit_cache.db) keyed by
JD hash so re-runs / re-scrapes of the same posting skip Ollama entirely.
Cache entries self-delete after ~45 days.
"""

from __future__ import annotations

import re

import httpx

from jobscout import fit_cache

# tier -> (role_fit, skills, likelihood) fallback if the model omits the numbers
_TIER_DEFAULTS = {
    "strong": (4.5, 4.5, 4.0),
    "moderate": (3.0, 3.0, 3.0),
    "stretch": (1.5, 2.0, 1.5),
    "unknown": (2.5, 2.5, 2.5),
}
_SCORE_RE = re.compile(
    r"role_fit:\s*([0-5](?:\.\d)?)\s*\|\s*skills:\s*([0-5](?:\.\d)?)\s*\|\s*"
    r"likelihood:\s*([0-5](?:\.\d)?)",
    re.IGNORECASE,
)
_REASON_RE = re.compile(
    r"##\s*fit\s*score\s*\n+\s*[*_>\s-]*\**\s*(?:strong|moderate|stretch)\b[\s—:-]*([^\n]+)",
    re.IGNORECASE,
)

_pruned_this_process = False


class FitResult:
    def __init__(self, tier="unknown", analysis="", available=True, cached=False):
        self.tier = tier
        self.analysis = analysis
        self.available = available
        self.cached = cached
        role, skills, like = _TIER_DEFAULTS.get(tier, _TIER_DEFAULTS["unknown"])
        self.role_fit = role
        self.skills = skills
        self.likelihood = like
        self.reason = ""

    def _parse(self):
        """Pull the reason sentence + numeric scores out of the report text."""
        m = _SCORE_RE.search(self.analysis or "")
        if m:
            self.role_fit = float(m.group(1))
            self.skills = float(m.group(2))
            self.likelihood = float(m.group(3))
        rm = _REASON_RE.search(self.analysis or "")
        if rm:
            self.reason = rm.group(1).strip().rstrip(".") + "."
        return self


def _from_cache_row(row: dict) -> FitResult:
    result = FitResult(
        tier=(row.get("tier") or "unknown").lower(),
        analysis=row.get("analysis") or "",
        cached=True,
    )
    if row.get("role_fit") is not None:
        result.role_fit = float(row["role_fit"])
    if row.get("skills") is not None:
        result.skills = float(row["skills"])
    if row.get("likelihood") is not None:
        result.likelihood = float(row["likelihood"])
    if row.get("reason"):
        result.reason = row["reason"]
    else:
        result._parse()
    return result


def score(
    api_base_url: str,
    job_description: str,
    timeout: float = 180.0,
    *,
    job_url: str | None = None,
    ttl_days: int = 45,
    cfg: dict | None = None,
) -> FitResult:
    """Return a FitResult for one JD. Never raises — a fit failure is data.

    Hits the local fit_cache first; only calls Ollama on a miss.
    Always applies deterministic YOE override after (cache or live).
    """
    from jobscout.yoe import apply_yoe_override, yoe_too_high

    global _pruned_this_process
    if not _pruned_this_process:
        try:
            fit_cache.prune(ttl_days)
        except Exception:
            pass
        _pruned_this_process = True

    jd = (job_description or "").strip()
    if len(jd) < 20:
        return FitResult("unknown", "job description too short to score")

    settings = cfg or {}

    # Skip Ollama entirely when the JD already states an out-of-reach YOE bar.
    if settings and yoe_too_high(jd, settings):
        result = FitResult(tier="stretch", analysis="")
        apply_yoe_override(result, jd, settings)
        return result

    try:
        cached = fit_cache.get(jd, job_url=job_url)
    except Exception:
        cached = None
    if cached:
        result = _from_cache_row(cached)
        if settings:
            apply_yoe_override(result, jd, settings)
        return result

    try:
        resp = httpx.post(
            f"{api_base_url.rstrip('/')}/api/fit/preview",
            json={"job_description": jd[:12000]},
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        return FitResult("unknown", f"request failed: {exc}", available=False)

    if resp.status_code == 503:
        return FitResult("unknown", resp.text, available=False)
    if resp.status_code >= 400:
        return FitResult("unknown", f"HTTP {resp.status_code}: {resp.text}", available=False)

    body = resp.json()
    result = FitResult(
        tier=(body.get("tier") or "unknown").lower(),
        analysis=body.get("analysis") or "",
    )._parse()

    if settings:
        apply_yoe_override(result, jd, settings)

    try:
        fit_cache.put(
            jd,
            tier=result.tier,
            analysis=result.analysis,
            role_fit=result.role_fit,
            skills=result.skills,
            likelihood=result.likelihood,
            reason=result.reason,
            job_url=job_url,
        )
    except Exception:
        pass  # cache write failures must never break the scout

    return result


def accepts(result: FitResult, cfg: dict) -> bool:
    """Decide whether a scored posting should be added, per config.

    Tier gate first, then a likelihood floor so prestige long-shots don't
    clutter the suggested board even if the model called them Moderate.
    """
    if not result.available:
        return bool(cfg.get("add_if_fit_unavailable", False))
    if result.tier not in [t.lower() for t in cfg.get("fit_accept_tiers", ["strong", "moderate"])]:
        return False
    min_like = cfg.get("min_likelihood")
    if min_like is not None and float(result.likelihood) < float(min_like):
        return False
    return True
