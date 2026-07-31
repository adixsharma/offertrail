"""Loads the candidate profile that drives fit scoring and location filtering.

Reads `profile.toml` from the repo root, falling back to
`profile.example.toml` so a fresh clone runs without any setup. Everything
personal lives in that one file, which keeps resumes out of the source tree
and makes the project reusable by someone else.

Both halves of the system read this: the Ollama prompt in `fit_agent` and the
scout's geography filters in `jobscout.config`.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.config import get_settings

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PROFILE_FILE = "profile.toml"
EXAMPLE_FILE = "profile.example.toml"


class ProfileError(RuntimeError):
    """Raised when no profile file can be found or parsed."""


@dataclass(frozen=True)
class Profile:
    """Everything the app knows about the person it is finding jobs for."""

    name: str
    degree: str
    school: str
    graduated: str
    years_experience: float
    max_years_required: float
    comp_floor: int
    portfolio: str
    extras: str

    primary_locations: list[str] = field(default_factory=list)
    secondary_locations: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    require_location: bool = False

    target_roles: list[str] = field(default_factory=list)
    avoid_roles: list[str] = field(default_factory=list)

    summary: str = ""
    experience: str = ""
    projects: str = ""
    skills: str = ""

    is_example: bool = False
    source_path: Path | None = None

    def describe(self) -> str:
        """Render the candidate section injected into the Ollama fit prompt."""
        lines = [
            f"- {self.degree}, {self.school} ({self.graduated}). "
            f"About {self.years_experience:g} years of professional experience."
        ]
        if self.summary.strip():
            lines.append(f"- {_collapse(self.summary)}")
        if self.experience.strip():
            lines.append(f"- Experience:\n{_indent(self.experience)}")
        if self.projects.strip():
            lines.append(f"- Projects:\n{_indent(self.projects)}")
        if self.skills.strip():
            lines.append(f"- Skills:\n{_indent(self.skills)}")
        if self.portfolio.strip():
            lines.append(f"- Portfolio: {self.portfolio}")
        if self.extras.strip():
            lines.append(f"- {_collapse(self.extras)}")
        lines.append(
            f"- Comp only needs to clear ~${self.comp_floor:,} when listed; "
            f"unlisted comp is fine."
        )
        return "\n".join(lines)

    def all_locations(self) -> list[str]:
        return [*self.primary_locations, *self.secondary_locations]


def _collapse(text: str) -> str:
    """Flatten a TOML multi-line string into one paragraph."""
    return " ".join(text.split())


def _indent(text: str, prefix: str = "  ") -> str:
    body = "\n".join(prefix + line for line in text.strip().splitlines())
    return body


def _candidate_paths() -> list[Path]:
    configured = get_settings().profile_path
    if configured:
        return [Path(configured).expanduser()]
    return [REPO_ROOT / PROFILE_FILE, REPO_ROOT / EXAMPLE_FILE]


def _lower_list(values) -> list[str]:
    return [str(v).strip().lower() for v in (values or []) if str(v).strip()]


@lru_cache
def get_profile() -> Profile:
    """Return the active profile, preferring profile.toml over the example."""
    for path in _candidate_paths():
        if path.is_file():
            return _load(path)

    tried = ", ".join(str(p) for p in _candidate_paths())
    raise ProfileError(
        f"No profile found (looked for: {tried}). "
        f"Copy {EXAMPLE_FILE} to {PROFILE_FILE} and fill it in."
    )


def _load(path: Path) -> Profile:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ProfileError(f"{path.name} is not valid TOML: {exc}") from exc

    candidate = data.get("candidate", {})
    locations = data.get("locations", {})
    roles = data.get("roles", {})
    background = data.get("background", {})

    return Profile(
        name=str(candidate.get("name", "")).strip(),
        degree=str(candidate.get("degree", "")).strip(),
        school=str(candidate.get("school", "")).strip(),
        graduated=str(candidate.get("graduated", "")).strip(),
        years_experience=float(candidate.get("years_experience", 0)),
        max_years_required=float(candidate.get("max_years_required", 2.0)),
        comp_floor=int(candidate.get("comp_floor", 0)),
        portfolio=str(candidate.get("portfolio", "")).strip(),
        extras=str(candidate.get("extras", "")).strip(),
        primary_locations=_lower_list(locations.get("primary")),
        secondary_locations=_lower_list(locations.get("secondary")),
        countries=_lower_list(locations.get("countries")) or ["united states"],
        require_location=bool(locations.get("require_location", False)),
        target_roles=_lower_list(roles.get("target")),
        avoid_roles=_lower_list(roles.get("avoid")),
        summary=str(background.get("summary", "")),
        experience=str(background.get("experience", "")),
        projects=str(background.get("projects", "")),
        skills=str(background.get("skills", "")),
        is_example=path.name == EXAMPLE_FILE,
        source_path=path,
    )
