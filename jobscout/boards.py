"""Public job-board fetchers.

Greenhouse, Lever, and Ashby all expose read-only JSON board APIs that need no
auth and are meant for exactly this (powering a company's own careers page).
That keeps us off login-walled scraping (LinkedIn/Indeed) and on stable,
documented endpoints.

Every fetcher returns a list of normalized dicts:

    {
      "source": "greenhouse",
      "company_name": "Stripe",
      "role_title": "Software Engineer, New Grad",
      "location": "San Francisco, CA",
      "job_url": "https://...",
      "description": "plain-text JD",
      "salary_min": None,
      "salary_max": None,
      "external_id": "1234567",
      "posted_at": datetime(2026, 7, 1, tzinfo=timezone.utc),  # or None
    }
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone

import httpx

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t]*\n[ \t]*")


def _parse_date(value: str | int | None) -> datetime | None:
    """Parse the assorted date formats the three boards return.

    Greenhouse sends ISO 8601, Lever sends epoch milliseconds, Ashby sends ISO
    with a trailing Z. Anything unrecognised becomes None, which the freshness
    filter treats as "no opinion" rather than "stale".
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        # Lever uses milliseconds; anything smaller is already seconds.
        seconds = value / 1000 if value > 1e11 else value
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _plain(text: str | None) -> str:
    """Strip HTML tags + unescape entities so the JD is clean LLM input."""
    if not text:
        return ""
    text = html.unescape(text)
    text = _TAG_RE.sub(" ", text)
    text = _WS_RE.sub("\n", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _get(url: str, timeout: float, **kwargs) -> httpx.Response:
    resp = httpx.get(url, timeout=timeout, follow_redirects=True, **kwargs)
    resp.raise_for_status()
    return resp


def fetch_greenhouse(slug: str, company_name: str, timeout: float = 20.0) -> list[dict]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    data = _get(url, timeout).json()
    jobs = []
    for j in data.get("jobs", []):
        jobs.append({
            "source": "greenhouse",
            "company_name": company_name,
            "role_title": (j.get("title") or "").strip(),
            "location": ((j.get("location") or {}).get("name") or "").strip(),
            "job_url": j.get("absolute_url") or "",
            "description": _plain(j.get("content")),
            "salary_min": None,
            "salary_max": None,
            "external_id": str(j.get("id") or ""),
            "posted_at": _parse_date(j.get("updated_at") or j.get("first_published")),
        })
    return jobs


def fetch_lever(slug: str, company_name: str, timeout: float = 20.0) -> list[dict]:
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    data = _get(url, timeout).json()
    if not isinstance(data, list):
        raise ValueError(f"Lever returned non-list for '{slug}': {type(data).__name__}")
    jobs = []
    for j in data:
        cats = j.get("categories") or {}
        desc = j.get("descriptionPlain") or _plain(j.get("description"))
        jobs.append({
            "source": "lever",
            "company_name": company_name,
            "role_title": (j.get("text") or "").strip(),
            "location": (cats.get("location") or "").strip(),
            "job_url": j.get("hostedUrl") or j.get("applyUrl") or "",
            "description": desc.strip(),
            "salary_min": None,
            "salary_max": None,
            "external_id": str(j.get("id") or ""),
            "posted_at": _parse_date(j.get("createdAt")),
        })
    return jobs


def fetch_ashby(slug: str, company_name: str, timeout: float = 20.0) -> list[dict]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    data = _get(url, timeout).json()
    jobs = []
    for j in data.get("jobs", []):
        comp = j.get("compensation") or {}
        smin = smax = None
        # Ashby sometimes exposes a compensation summary with a salary range.
        summary = (comp.get("compensationTierSummary") or "")
        nums = [int(n.replace(",", "")) for n in re.findall(r"\$?([\d,]{4,})", summary)]
        if len(nums) >= 2:
            smin, smax = min(nums), max(nums)
        jobs.append({
            "source": "ashby",
            "company_name": company_name,
            "role_title": (j.get("title") or "").strip(),
            "location": (j.get("location") or j.get("locationName") or "").strip(),
            "job_url": j.get("jobUrl") or j.get("applyUrl") or "",
            "description": (j.get("descriptionPlain") or _plain(j.get("descriptionHtml"))).strip(),
            "salary_min": smin,
            "salary_max": smax,
            "external_id": str(j.get("id") or ""),
            "posted_at": _parse_date(j.get("publishedAt") or j.get("updatedAt")),
        })
    return jobs


_FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
}


def fetch_source(source: dict, timeout: float = 20.0) -> list[dict]:
    """Dispatch one config source entry to the right board fetcher.

    Raises on bad slug / network errors — run.py catches and counts dead_sources.
    """
    board = source.get("board", "").lower()
    fetcher = _FETCHERS.get(board)
    if not fetcher:
        raise ValueError(f"Unknown board '{board}' (use greenhouse/lever/ashby)")
    return fetcher(source["slug"], source["company_name"], timeout=timeout)
