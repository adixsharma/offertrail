# jobscout

The half of OfferTrail that goes and finds jobs. It reads the public board
APIs of the companies in [`config.py`](config.py), throws out anything that
obviously does not fit, asks the local model to score what is left, ranks the
survivors, and posts the best ones to the app as wishlist rows.

Full setup and commands are in the root [`README.md`](../README.md).

## The pipeline

```text
fetch board -> title / location / salary / age / experience filters
            -> drop anything already tracked
            -> score with the local model
            -> rank and mix across companies
            -> POST to the OfferTrail API
```

The cheap deterministic filters run first on purpose. The model is the slow,
hot step, so it only ever sees postings that already passed everything else.

## Modules

| File | Job |
|---|---|
| [`boards.py`](boards.py) | Fetch and normalize Greenhouse, Lever, and Ashby |
| [`filters.py`](filters.py) | The cheap gate: title, location, salary, freshness |
| [`locations.py`](locations.py) | Whether a location is somewhere you can work |
| [`yoe.py`](yoe.py) | Pull the stated experience bar out of the description |
| [`fit.py`](fit.py) | Call the app's fit endpoint, parse the report |
| [`fit_cache.py`](fit_cache.py) | Cache scores for 45 days so re-runs stay cheap |
| [`rank.py`](rank.py) | Turn a fit report into one 0-10 score, then mix |
| [`tracker.py`](tracker.py) | The HTTP client, and dedupe |
| [`config.py`](config.py) | Which companies to watch, and ranking weights |

## Running it

The app must be up, since the scout talks to it over HTTP.

```bash
python offertrail.py scout --dry-run   # preview, writes nothing
python offertrail.py scout --no-fit    # skip the model entirely
python offertrail.py scout             # add to Suggested
```

Re-runs are safe. The tracker dedupes on job URL and on company plus title, so
nothing gets added twice.

## Two things to know

**It never writes the database.** Everything goes through the app's API, which
keeps the state machine and its audit trail intact. That is why the app has to
be running.

**Who it looks for comes from `profile.toml`**, not from this directory.
`config.py` controls *where* it looks; the profile controls *what counts as a
match*. Keeping them apart is what stops the model's idea of a good job from
drifting away from the filters'.
