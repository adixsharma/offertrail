"""Runs one pass of the scout: fetch, filter, score, rank, add.

    python offertrail.py scout --dry-run   # show the picks, write nothing
    python offertrail.py scout --no-fit    # skip the LLM, titles and places only
    python offertrail.py scout --limit 5   # cap how many get added
    python offertrail.py scout             # the real thing

The order matters for cost. Cheap deterministic checks (title, location,
salary, stated experience) run first so the local LLM only ever sees postings
that are already plausible — it is by far the slowest step.

Safe to run repeatedly: the tracker dedupes on job URL and company plus title,
so re-runs never double-add.
"""

from __future__ import annotations

import argparse
import sys

from jobscout import boards, fit, filters, rank
from jobscout.config import CONFIG
from jobscout.tracker import Tracker


def _log(msg: str) -> None:
    print(msg, flush=True)


def run(dry_run: bool = False, use_fit: bool | None = None, limit: int | None = None) -> int:
    cfg = CONFIG
    api = cfg["api_base_url"]
    do_fit = cfg.get("use_ollama_fit", True) if use_fit is None else use_fit
    max_new = limit if limit is not None else cfg.get("max_new_per_run", 20)
    timeout = cfg.get("request_timeout_seconds", 20)

    tracker = Tracker(api, timeout=timeout)
    if not tracker.ping():
        _log(f"✗ OfferTrail API not reachable at {api}. Start it, then re-run.")
        return 2
    tracker.load_existing()

    _log(f"jobscout — {'DRY RUN (no writes)' if dry_run else 'LIVE'} | fit gate: {do_fit}")
    _log(f"sources: {len(cfg['sources'])} | cap this run: {max_new}\n")

    # Keep the Ollama pool tight to limit CPU/heat.
    # - max_new: how many jobs we ADD
    # - max_fresh_scores: how many live Ollama calls (cache hits are free)
    pool_buffer = int(cfg.get("score_pool_buffer", 0))
    pool_cap = max_new + max(0, pool_buffer)
    max_fresh = int(cfg.get("max_fresh_scores_per_run", max_new))
    scored: list[dict] = []  # {job, fit, overall, dims, source}
    stats = {
        "fetched": 0, "plausible": 0, "dupes": 0, "scored": 0,
        "cache_hits": 0, "fresh": 0, "dead_sources": 0,
    }
    stop = False

    for src in cfg["sources"]:
        if stop:
            break
        label = f"{src['company_name']} ({src['board']}:{src['slug']})"
        try:
            jobs = boards.fetch_source(src, timeout=timeout)
        except Exception as exc:
            stats["dead_sources"] += 1
            _log(f"  · {label}: skipped ({type(exc).__name__}: {exc})")
            continue
        stats["fetched"] += len(jobs)

        survivors = [j for j in jobs if filters.prefilter(j, cfg)]
        stats["plausible"] += len(survivors)
        zero_diag = (
            filters.diagnose_rejects(jobs, cfg) if jobs and not survivors else None
        )
        survivors = survivors[: cfg.get("max_titles_scored_per_company", 5)]

        kept = 0
        for job in survivors:
            if tracker.is_duplicate(job):
                stats["dupes"] += 1
                continue
            if do_fit:
                # Don't start a new Ollama call once we've hit the fresh-call cap.
                # Cache hits still allowed (no heat).
                from jobscout import fit_cache as _fc
                peek = None
                try:
                    peek = _fc.get(job["description"], job_url=job.get("job_url"))
                except Exception:
                    peek = None
                if peek is None and stats["fresh"] >= max_fresh:
                    stop = True
                    _log(f"  (fresh Ollama cap of {max_fresh} reached — stopping to save CPU/heat)")
                    break
                result = fit.score(
                    api,
                    job["description"],
                    job_url=job.get("job_url"),
                    ttl_days=int(cfg.get("fit_cache_ttl_days", 45)),
                    cfg=cfg,
                )
                stats["scored"] += 1
                if getattr(result, "cached", False):
                    stats["cache_hits"] += 1
                else:
                    stats["fresh"] += 1
                if not fit.accepts(result, cfg):
                    continue
            else:
                result = fit.FitResult(tier="unknown", analysis="")  # neutral
            overall, dims = rank.score_job(job, result, cfg)
            src_tag = f"{src['board']}:{src['slug']}"
            scored.append({"job": job, "fit": result, "overall": overall, "dims": dims, "source": src_tag})
            kept += 1
            if len(scored) >= pool_cap:
                stop = True
                break
        if zero_diag:
            _log(f"  · {label}: {len(jobs)} jobs → 0 plausible ({zero_diag})")
        else:
            _log(f"  · {label}: {len(jobs)} jobs → {len(survivors)} plausible → {kept} qualifying")
        if stop and len(scored) >= pool_cap:
            _log(f"  (hit qualify cap of {pool_cap}; ranking top {max_new})")
            break

    if not scored:
        _log("\nNothing new qualifies. Adjust jobscout/config.py and try --dry-run again.")
        _summary(stats, 0)
        return 0

    # Ranked first; soft variety when scores are close. Great fits always kept.
    top = rank.diversify(
        scored,
        max_new=max_new,
        soft_per_company=int(cfg.get("max_per_company_soft", 5)),
        hard_per_company=int(cfg.get("max_per_company_hard", 12)),
        score_margin=float(cfg.get("diversity_score_margin", 0.5)),
        great_fit_score=float(cfg.get("great_fit_score", 7.0)),
        great_fit_likelihood=float(cfg.get("great_fit_likelihood", 3.5)),
    )

    _log("\n" + "=" * 78)
    _log(f"{'#':>2}  {'SCORE':>5}  {'COMPANY':<16} {'ROLE':<34} {'TIER':<8} LIKELY")
    _log("-" * 78)
    for i, c in enumerate(top, 1):
        _log(
            f"{i:>2}  {c['overall']:>5.1f}  {c['job']['company_name'][:16]:<16} "
            f"{c['job']['role_title'][:34]:<34} {c['fit'].tier:<8} "
            f"{rank.likelihood_label(c['dims']['likelihood'])}"
        )
    _log("-" * 78)
    # one-line reason per job so it's clear WHY each was picked
    for i, c in enumerate(top, 1):
        reason = c["fit"].reason or "entry-level software role a CS grad qualifies for"
        _log(f"{i:>2}. {c['job']['company_name']} — {c['job']['role_title']}\n     ↳ {reason}")
    _log("=" * 78 + "\n")
    companies = sorted({c["job"]["company_name"] for c in top})
    soft = int(cfg.get("max_per_company_soft", 5))
    _log(f"selection: {len(top)} jobs · {len(companies)} companies "
         f"(soft mix after {soft}/co; great fits never dropped for variety)")

    if dry_run:
        _log("Dry run — nothing was written. Re-run without --dry-run to add these ranked jobs.")
        _summary(stats, len(top))
        return 0

    # write worst-first so the BEST ends up most-recently-updated (top of the
    # OfferTrail list, which sorts by updated_at desc)
    added = 0
    for c in reversed(top):
        note = rank.build_note(c["job"], c["fit"], c["overall"], c["dims"], c["source"])
        try:
            tracker.add_application(
                c["job"],
                note,
                fit_score=c["overall"],
                fit_tier=c["fit"].tier,
                source_tag=c["source"],
            )
            added += 1
            _log(f"ADDED  {c['overall']:>4.1f}  {c['job']['company_name']} — {c['job']['role_title'][:44]}")
        except Exception as exc:
            _log(f"FAILED {c['job']['company_name']} — {c['job']['role_title']}: {exc}")

    _log(f"\nAdded {added} ranked jobs to OfferTrail (wishlist stage).")
    _summary(stats, added)
    return 0


def _summary(stats: dict, added: int) -> None:
    cache = stats.get("cache_hits", 0)
    fresh = stats.get("fresh", 0)
    scored = stats.get("scored", 0)
    print(
        "\nsummary: "
        f"{stats['fetched']} fetched · {stats['plausible']} plausible · "
        f"{stats['dupes']} dupes · {scored} scored ({fresh} fresh / {cache} cached) · "
        f"{added} ranked/added · {stats['dead_sources']} dead sources",
        flush=True,
    )


def main() -> int:
    p = argparse.ArgumentParser(description="Scrape boards, score fit, rank, add jobs to OfferTrail.")
    p.add_argument("--dry-run", action="store_true", help="print the ranked list; write nothing")
    p.add_argument("--no-fit", action="store_true", help="skip the Ollama fit gate")
    p.add_argument("--limit", type=int, default=None, help="max jobs to add this run")
    args = p.parse_args()
    return run(dry_run=args.dry_run, use_fit=False if args.no_fit else None, limit=args.limit)


if __name__ == "__main__":
    sys.exit(main())
