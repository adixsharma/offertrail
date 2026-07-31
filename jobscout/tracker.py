"""Thin OfferTrail API client — dedupe, get-or-create company, add application.

Everything goes through the running localhost API so the app stays the single
writer of its own database (state machine, stage events, etc. stay intact).
"""

from __future__ import annotations

import httpx


class Tracker:
    def __init__(self, api_base_url: str, timeout: float = 20.0):
        self.base = api_base_url.rstrip("/")
        self.timeout = timeout
        self._company_ids: dict[str, int] = {}
        self._seen_urls: set[str] = set()
        self._seen_pairs: set[tuple[str, str]] = set()

    # --- health / existing state ------------------------------------------ #

    def ping(self) -> bool:
        try:
            r = httpx.get(f"{self.base}/api/stats", timeout=self.timeout)
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    def load_existing(self) -> None:
        """Cache existing companies + applications so we never add a dupe."""
        companies = httpx.get(f"{self.base}/api/companies", timeout=self.timeout).json()
        for c in companies:
            self._company_ids[c["name"].strip().lower()] = c["id"]

        apps = httpx.get(f"{self.base}/api/applications", timeout=self.timeout).json()
        for a in apps:
            if a.get("job_url"):
                self._seen_urls.add(a["job_url"].strip())
            company = (a.get("company") or {}).get("name", "")
            self._seen_pairs.add((company.strip().lower(), a["role_title"].strip().lower()))

    def is_duplicate(self, job: dict) -> bool:
        url = (job.get("job_url") or "").strip()
        if url and url in self._seen_urls:
            return True
        pair = (job["company_name"].strip().lower(), job["role_title"].strip().lower())
        return pair in self._seen_pairs

    # --- writes ----------------------------------------------------------- #

    def get_or_create_company(self, name: str, website: str | None, location: str | None) -> int:
        key = name.strip().lower()
        if key in self._company_ids:
            return self._company_ids[key]
        r = httpx.post(
            f"{self.base}/api/companies",
            json={"name": name, "website": website, "location": location},
            timeout=self.timeout,
        )
        # 201 created, or 200 if the API returns an existing row after a race.
        if r.status_code >= 400:
            # Refresh cache — company may already exist from a prior add.
            self.load_existing()
            if key in self._company_ids:
                return self._company_ids[key]
            r.raise_for_status()
        cid = r.json()["id"]
        self._company_ids[key] = cid
        return cid

    def add_application(
        self,
        job: dict,
        notes: str,
        *,
        fit_score: float | None = None,
        fit_tier: str | None = None,
        source_tag: str | None = None,
    ) -> dict:
        """Create the company (if needed) + a scouted WISHLIST application."""
        website = self._root_url(job.get("job_url"))
        company_id = self.get_or_create_company(job["company_name"], website, job.get("location"))
        payload = {
            "company_id": company_id,
            "role_title": job["role_title"][:200],
            "job_url": (job.get("job_url") or None),
            "salary_min": job.get("salary_min"),
            "salary_max": job.get("salary_max"),
            "notes": notes[:2000] if notes else None,
            "location": (job.get("location") or None),
            "origin": "scout",
            "fit_score": fit_score,
            "fit_tier": fit_tier,
            "source_tag": source_tag,
        }
        r = httpx.post(f"{self.base}/api/applications", json=payload, timeout=self.timeout)
        r.raise_for_status()
        created = r.json()
        # keep caches current so the same run can't double-add
        if job.get("job_url"):
            self._seen_urls.add(job["job_url"].strip())
        self._seen_pairs.add(
            (job["company_name"].strip().lower(), job["role_title"].strip().lower())
        )
        return created

    @staticmethod
    def _root_url(job_url: str | None) -> str | None:
        if not job_url:
            return None
        try:
            from urllib.parse import urlsplit
            parts = urlsplit(job_url)
            return f"{parts.scheme}://{parts.netloc}" if parts.netloc else None
        except ValueError:
            return None
