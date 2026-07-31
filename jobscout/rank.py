"""Ranking — turns a fit report into one practical 0-10 score.

Likelihood, early-career signals, and skill overlap dominate. Growth-stage
companies get a small boost because they still hire juniors. Prestige without
a realistic chance of getting in is taxed rather than rewarded.

Selection prefers variety when scores are close, but never drops a great fit
just because that company already has other jobs on the list.
"""

from __future__ import annotations

import re

_EARLY_CAREER_RE = re.compile(
    r"\b(junior|jr\.?|new\s*grad|new\s*graduate|entry[\s-]?level|early[\s-]?career|"
    r"associate|university|recent\s*grad|engineer\s*i\b|engineer\s*1\b|co[\s-]?op)\b",
    re.IGNORECASE,
)


def _lookup(table: dict, name: str, default: float) -> float:
    return float({k.lower(): v for k, v in (table or {}).items()}.get(name.strip().lower(), default))


def early_career_boost(title: str) -> float:
    return 5.0 if title and _EARLY_CAREER_RE.search(title) else 0.0


def remote_boost(location: str) -> float:
    loc = (location or "").lower()
    return 5.0 if "remote" in loc else 0.0


def preferred_location_boost(location: str, cfg: dict | None = None) -> float:
    """Nudge jobs toward the cities listed in profile.toml.

    A soft ranking signal only — `filters.location_ok` already decided whether
    the job is somewhere workable at all.
    """
    loc = (location or "").lower()
    if not loc:
        return 2.5  # Unknown location shouldn't be punished.
    cfg = cfg or {}
    if any(h in loc for h in cfg.get("primary_locations", [])):
        return 5.0
    if "remote" in loc:
        return 4.0
    if any(h in loc for h in cfg.get("secondary_locations", [])):
        return 3.5
    return 2.0


def score_job(job: dict, fit, cfg: dict) -> tuple[float, dict]:
    name = job.get("company_name", "")
    title = job.get("role_title", "")
    dims = {
        "skills": float(fit.skills),
        "role": float(fit.role_fit),
        "likelihood": float(fit.likelihood),
        "reputation": _lookup(cfg.get("company_reputation"), name, cfg.get("default_reputation", 3)),
        "product": _lookup(cfg.get("product_interest"), name, cfg.get("default_product_interest", 3)),
        "early_career": early_career_boost(title),
        "remote": remote_boost(job.get("location", "")),
        "location": preferred_location_boost(job.get("location", ""), cfg),
        "growth": _lookup(cfg.get("company_growth"), name, cfg.get("default_growth", 3)),
    }

    # Prestige tax — dream cos without junior signal shouldn't top the list.
    if dims["likelihood"] < 2.5 and dims["reputation"] >= 4:
        dims["reputation"] = min(dims["reputation"], 2.0)

    weights = cfg.get("score_weights", {
        "skills": 0.22, "role": 0.18, "likelihood": 0.38,
        "reputation": 0.03, "product": 0.03, "early_career": 0.08,
        "remote": 0.02, "location": 0.04, "growth": 0.06,
    })
    keys = [k for k in dims if weights.get(k, 0)]
    total_w = sum(weights.get(k, 0) for k in keys) or 1.0
    overall = sum(weights.get(k, 0) * (dims[k] / 5.0) for k in keys) / total_w * 10.0
    return round(overall, 1), dims


def likelihood_label(value: float) -> str:
    return "Good" if value >= 4 else "Fair" if value >= 2.5 else "Long shot"


def _is_great(c: dict, great_score: float, great_likelihood: float) -> bool:
    dims = c.get("dims") or {}
    return (
        float(c.get("overall", 0)) >= great_score
        or float(dims.get("likelihood", 0)) >= great_likelihood
        or str(getattr(c.get("fit"), "tier", "")).lower() == "strong"
    )


def diversify(
    scored: list[dict],
    max_new: int,
    max_per_company: int | None = None,
    *,
    soft_per_company: int = 5,
    hard_per_company: int = 12,
    score_margin: float = 0.5,
    great_fit_score: float = 7.0,
    great_fit_likelihood: float = 3.5,
) -> list[dict]:
    """Pick top jobs with soft variety — never drop a great fit for company count.

    Rules (in order):
    1. Great fits (high score / likelihood / Strong tier) always eligible
       until a very high hard safety cap.
    2. When two remaining jobs are within ``score_margin``, prefer the one
       from a less-represented company (mix the daily list).
    3. Soft over-representation only nudges mid-tier picks; it does not cull
       great fits.
    4. ``max_per_company`` (legacy) maps to soft_per_company if passed.
    """
    if max_per_company is not None:
        soft_per_company = max(soft_per_company, int(max_per_company))

    remaining = sorted(scored, key=lambda c: c["overall"], reverse=True)
    out: list[dict] = []
    counts: dict[str, int] = {}

    def company_key(c: dict) -> str:
        return (c["job"].get("company_name") or "").strip().lower()

    while remaining and len(out) < max_new:
        eligible = [c for c in remaining if counts.get(company_key(c), 0) < hard_per_company]
        if not eligible:
            break

        eligible.sort(key=lambda c: c["overall"], reverse=True)
        best_score = eligible[0]["overall"]
        band = [c for c in eligible if best_score - c["overall"] <= score_margin]

        def pick_key(c: dict) -> tuple:
            n = counts.get(company_key(c), 0)
            if _is_great(c, great_fit_score, great_fit_likelihood):
                return (0, 0, -c["overall"])  # No diversity penalty on great fits.
            over_soft = max(0, n - soft_per_company + 1) if n >= soft_per_company else 0
            unseen_bonus = 0 if n == 0 else 1
            return (over_soft, unseen_bonus, -c["overall"])

        chosen = sorted(band, key=pick_key)[0]
        remaining = [c for c in remaining if c is not chosen]
        counts[company_key(chosen)] = counts.get(company_key(chosen), 0) + 1
        out.append(chosen)

    # Present by score, not by the order variety happened to pick them.
    out.sort(key=lambda c: c["overall"], reverse=True)
    return out


def build_note(job: dict, fit, overall: float, dims: dict, source: str) -> str:
    reason = fit.reason or "matches an entry-level software role a CS grad qualifies for"
    tags = []
    if dims.get("early_career", 0) >= 5:
        tags.append("early-career title")
    if dims.get("remote", 0) >= 5:
        tags.append("remote")
    if dims.get("location", 0) >= 5:
        tags.append("primary market")
    if dims.get("growth", 0) >= 4:
        tags.append("growth-stage")
    tag_s = (" · " + " · ".join(tags)) if tags else ""
    return (
        f"★ {overall:.1f}/10 · {fit.tier} fit · likely: {likelihood_label(dims['likelihood'])}{tag_s}\n"
        f"Why: {reason}\n"
        f"Scores — skills {dims['skills']:.1f}/5 · role {dims['role']:.1f}/5 · "
        f"get-it {dims['likelihood']:.1f}/5 · growth {dims['growth']:.0f}/5 · "
        f"company ({job['company_name']}) {dims['reputation']:.0f}/5 · "
        f"product {dims['product']:.0f}/5\n"
        f"source: {source}"
    )
