"""JD fit analysis via a local Ollama model.

To change how jobs are scored for *you*, edit `profile.toml` — not this file.
The candidate details below are interpolated from that profile at call time.
What lives here is the scoring rubric: how the model should weigh experience
requirements, role type, and realistic odds of getting hired.

The call is synchronous for the MVP but isolated behind this module boundary:
if analysis gets slow or multi-user, this is the seam where a task queue
(RQ/Celery) slots in without touching routes or the domain layer.
"""

from __future__ import annotations

import re

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Application, FitReport
from app.services.profile import get_profile

# The scoring rubric. Candidate specifics come from profile.toml at call time.
# Keep the "## Fit Score" heading exactly as-is — jobscout parses the first
# tier word out of it to decide whether a scraped posting is worth adding.
FIT_PROMPT_TEMPLATE = """\
You are a practical career coach for an early-career candidate whose #1 goal is
getting hired into a software role in a tight market. Do NOT over-filter by
industry — fintech, SaaS, consumer, education, defense, robotics, logistics,
devtools, etc. are all fine if the day job is software work they can be
considered for. Prefer breadth: growth-stage and mid-size companies that still
hire juniors often beat prestige long-shots.

Candidate reality check (honest, not optimistic):
{candidate}

How to score:

FIRST — scan the job description for stated experience requirements
("N+ years", "at least N years", "N-M years of experience", etc.):
- If the JD clearly requires MORE THAN {max_yoe:g} years professional
  experience, Fit Score MUST be Stretch, likelihood <= 1.0. Do NOT call it
  junior or a practical apply. Titles without "Senior" can still be mid-level.
- Vague / unspecified experience: score normally. Growth companies often omit
  the word "Junior" from roles they will still hire a new grad into.
- New-grad or early-career language: Strong/Moderate as below.

Fit Score = (right kind of role) AND (realistic chance of getting in).

HARD RULE — keep it software:
- Stretch (likelihood <= 1, role_fit <= 1) when the PRIMARY job is Electrical,
  Mechanical, Manufacturing, Aerospace, non-software Avionics, Structures,
  Flight Test, RF/PCB/ASIC. This candidate is not that hire.
- Strong/Moderate for roles that hire software grads: SWE, backend, frontend,
  full-stack, embedded/firmware software, QA/SDET, test automation, DevOps,
  platform/tools/build, support/solutions/application/customer engineer,
  forward-deployed or field support that is software-heavy. Hardware adjacency
  is fine as long as the work itself is software.

- Strong: junior / new-grad / early-career / associate / Engineer I software
  roles, especially at growth-stage or mid-size companies. Explicit
  early-career programs score Strong when the work is software.
- Moderate: generic "Software Engineer" or "Product Engineer" at mid-size or
  growth firms when experience requirements are vague or only slightly above
  the candidate's level. QA, support, and tools roles that still need a
  software background. Interviews matter more than a perfect title match.
- Stretch: wrong discipline; OR a clear bar well above the candidate's
  experience (even when the title omits "Senior"); OR ultra-selective brands
  and frontier AI labs without a new-grad track. Still list these with an
  honest low likelihood rather than hiding them.

likelihood (MOST IMPORTANT) — judged against roughly {yoe:g} years of
professional experience:
- 4-5: junior / new-grad / early-career software (or QA, support, tools) at
  companies that actually hire at that level, in any sector.
- 2.5-3.5: mid-tier generic or product software roles where the experience bar
  is unspecified or light. Competitive but worth applying — prefer Moderate
  over Stretch here.
- 0-2: prestige long-shots with no junior track; roles explicitly asking for
  several years more experience than the candidate has; wrong discipline.
  NEVER score likelihood >= 3 when the JD states a bar well above their level.

role_fit: how suited the role type is to this candidate's degree and training.
skills: overlap with their REAL stack, listed above. Do not invent experience.

Bias toward GET HIRED across sectors. Prefer Strong/Moderate for reachable
junior and bare-title software doors. Do not reject a company because it is
not in a glamorous industry. Keep dream companies visible, but only with an
honest low likelihood.

Job description:
---
{job_description}
---

Respond in exactly this format:

## Fit Score
<one of: Strong / Moderate / Stretch> — one sentence on why this is (or isn't) \
a practical apply for THIS candidate.

## Scores
role_fit: <0-5> | skills: <0-5> | likelihood: <0-5>
(role_fit = how well the role type suits them; skills = JD vs their real \
skills; likelihood = realistic chance they land it. One decimal each.)

## Matching Strengths
- 3-5 bullets mapping the candidate's real experience to the JD.

## Gaps to Address
- 2-4 bullets naming skills/keywords in the JD the candidate lacks, each with \
a quick way to mitigate it (project, course, or honest framing).

## Tailored Resume Bullets
- 3 rewritten resume bullets targeted at this JD, using the candidate's real \
experience only. Quantify where plausible. Do not invent experience.
"""


def build_prompt(job_description: str) -> str:
    """Fill the rubric with the active profile and the job description."""
    profile = get_profile()
    return FIT_PROMPT_TEMPLATE.format(
        candidate=profile.describe(),
        max_yoe=profile.max_years_required,
        yoe=profile.years_experience,
        job_description=job_description.strip(),
    )

# Matches the "## Fit Score\nStrong — ..." line the prompt asks the model to emit.
_TIER_RE = re.compile(
    r"##\s*fit\s*score\s*\n+\s*[*_>\s-]*\**\s*(strong|moderate|stretch)",
    re.IGNORECASE,
)


class OllamaUnavailableError(RuntimeError):
    """Raised when the local Ollama server can't be reached or errors out."""


def parse_fit_tier(analysis: str) -> str:
    """Pull the coarse tier (strong/moderate/stretch) out of the model's text.

    Used by callers that need a machine-decision (e.g. the jobscout auto-adder)
    rather than the full prose report. Returns 'unknown' if it can't be found.
    """
    if not analysis:
        return "unknown"
    match = _TIER_RE.search(analysis)
    if match:
        return match.group(1).lower()
    # Fallback: first mention of a tier word near the top of the response.
    head = analysis[:300].lower()
    for tier in ("strong", "moderate", "stretch"):
        if tier in head:
            return tier
    return "unknown"


def run_fit_analysis(job_description: str) -> tuple[str, str]:
    """Return (analysis_text, model_name). Raises OllamaUnavailableError."""
    settings = get_settings()
    prompt = build_prompt(job_description)
    try:
        response = httpx.post(
            f"{settings.ollama_base_url}/api/generate",
            json={"model": settings.ollama_model, "prompt": prompt, "stream": False},
            timeout=settings.ollama_timeout_seconds,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise OllamaUnavailableError(
            f"Ollama is not reachable at {settings.ollama_base_url} "
            f"(model '{settings.ollama_model}'). Use the Ollama On button in "
            f"OfferTrail, or start it with `ollama serve` and "
            f"`ollama pull {settings.ollama_model}`."
        ) from exc

    text = response.json().get("response", "").strip()
    if not text:
        raise OllamaUnavailableError("Ollama returned an empty response.")
    return text, settings.ollama_model


def preview_fit(job_description: str) -> tuple[str, str, str]:
    """Score a JD without persisting anything.

    Returns (tier, analysis, model_name). This is the seam the jobscout
    companion uses to decide whether a scraped posting is worth adding, so the
    fit prompt stays a single source of truth shared with the web UI.
    Raises OllamaUnavailableError.
    """
    analysis, model_name = run_fit_analysis(job_description)
    return parse_fit_tier(analysis), analysis, model_name


def analyze_application(db: Session, application: Application, job_description: str) -> FitReport:
    analysis, model_name = run_fit_analysis(job_description)
    report = FitReport(
        application_id=application.id,
        job_description=job_description,
        analysis=analysis,
        model_name=model_name,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report
