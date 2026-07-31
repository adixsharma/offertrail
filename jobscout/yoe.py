"""Deterministic years-of-experience (YOE) extraction from job descriptions.

Ollama (llama3.2) often ignores "7+ years" and invents a junior narrative.
This module is the hard safety net: parse stated min YOE from the JD text and
reject / force Stretch when the bar is clearly above a ~0–1 YOE new grad.
"""

from __future__ import annotations

import re

# Prefer the *highest* explicit min-years requirement we find (e.g. "3+" and "7+" → 7).
# Single-number patterns use a negative lookbehind so "3-5 years" isn't read as 5.
_PATTERNS: list[re.Pattern[str]] = [
    # "3-5 years of experience" → capture lower bound
    re.compile(
        r"(\d+)\s*[-–—]\s*(\d+)\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience|exp\.?)",
        re.IGNORECASE,
    ),
    # "7+ years of experience", "5 years experience in"
    re.compile(
        r"(?<!\d[-–—])(?<!\d)\b(\d+)\s*\+\s*(?:years?|yrs?)\s+(?:of\s+)?"
        r"(?:professional\s+)?(?:experience|exp\.?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\d[-–—\s])(?<!\d)\b(\d+)\s*(?:years?|yrs?)\s+(?:of\s+)?"
        r"(?:professional\s+)?(?:experience|exp\.?)\b",
        re.IGNORECASE,
    ),
    # "at least 5 years", "minimum of 4 years"
    re.compile(
        r"(?:at\s+least|minimum(?:\s+of)?|min\.?)\s+(\d+)\s*\+?\s*(?:years?|yrs?)",
        re.IGNORECASE,
    ),
    # "5+ years in identity / security / …"
    re.compile(
        r"(?<!\d[-–—])(?<!\d)\b(\d+)\s*\+\s*(?:years?|yrs?)\s+(?:in|with|building|working)\b",
        re.IGNORECASE,
    ),
]

# Noise that looks like YOE but isn't a candidate requirement.
_FALSE_POS = re.compile(
    r"(?:founded|established|over|for)\s+\d+\s*\+?\s*(?:years?|yrs?)"
    r"|company.{0,40}\d+\s*(?:years?|yrs?)\s+(?:ago|old)"
    r"|\d+\s*(?:years?|yrs?)\s+(?:ago|old|warranty)",
    re.IGNORECASE,
)


def extract_min_yoe(text: str) -> float | None:
    """Return the highest explicit min-years requirement in the JD, or None."""
    if not text:
        return None
    # Drop obvious company-history noise lines before scanning.
    cleaned = _FALSE_POS.sub(" ", text)
    found: list[float] = []
    for pat in _PATTERNS:
        for m in pat.finditer(cleaned):
            groups = [g for g in m.groups() if g is not None]
            if not groups:
                continue
            # Range → lower bound; single → that number.
            try:
                nums = [float(g) for g in groups]
            except ValueError:
                continue
            found.append(min(nums))
    if not found:
        return None
    return max(found)


def yoe_too_high(text: str, cfg: dict) -> bool:
    """True when the JD states a YOE bar above what this candidate can clear."""
    ceiling = float(cfg.get("max_stated_yoe", 2.0))
    min_yoe = extract_min_yoe(text)
    if min_yoe is None:
        return False
    return min_yoe > ceiling


def apply_yoe_override(result, description: str, cfg: dict):
    """If JD states high YOE, force Stretch + low likelihood (ignore optimistic LLM).

    Mutates ``result`` in place and returns it.
    """
    min_yoe = extract_min_yoe(description or "")
    if min_yoe is None:
        return result
    ceiling = float(cfg.get("max_stated_yoe", 2.0))
    if min_yoe <= ceiling:
        return result

    # Hard override — model often says Moderate/Good get-it for 5–7+ YOE roles.
    result.tier = "stretch"
    result.likelihood = min(float(result.likelihood), 0.5)
    result.role_fit = min(float(result.role_fit), 1.5)
    reason = (
        f"JD requires ~{min_yoe:g}+ years experience — out of reach for a "
        f"~0–1 YOE new grad (deterministic YOE gate)."
    )
    # Prefer our reason so the UI doesn't show the model's junior fantasy.
    result.reason = reason
    if result.analysis:
        result.analysis = (
            f"## Fit Score\nStretch — {reason}\n\n" + result.analysis
        )
    else:
        result.analysis = f"## Fit Score\nStretch — {reason}\n"
    return result
