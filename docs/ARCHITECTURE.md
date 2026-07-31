# Architecture

## Components

```mermaid
flowchart LR
  Browser -->|HTML + HTMX partials| Web[web.py routes]
  Client[API client] -->|JSON| Api[api.py routes]
  Scheduler[services/scheduler.py] -->|thread| Scout[jobscout]
  Scout -->|HTTP only| Api
  Web --> Services
  Api --> Services
  Services[services/applications.py] --> Domain[domain/stages.py]
  Services --> DB[(SQLite via SQLAlchemy)]
  Api --> Fit[services/fit_agent.py]
  Web --> Fit
  Fit --> Profile[services/profile.py]
  Scout --> Profile
  Fit -->|HTTP| Ollama[Ollama local model]
```

Three layers with a strict dependency direction:

| Layer | Files | Rule |
|---|---|---|
| Routes | `app/routers/api.py`, `app/routers/web.py` | Parse input, call a service, serialize. No business logic. |
| Services | `app/services/*.py` | All business rules, transactions, queries. |
| Domain | `app/domain/stages.py` | Pure Python, zero dependencies on FastAPI or SQLAlchemy. |

The same service functions power both the JSON API and the server-rendered UI,
so behavior can't drift between them.

## The scout boundary

`jobscout/` is a separate package that finds jobs. The rule that keeps it
honest: **it talks to the app over HTTP and never opens the database.** Stage
changes, dedupe, and the audit trail therefore always go through one code
path, whether a human or the scout triggered them.

The one thing both sides import is `app/services/profile.py`, which reads
`profile.toml`. That is deliberate. Before it existed, the candidate's
background lived in the LLM prompt and their preferred cities lived in the
scout's config, and the two drifted — the prompt would call a job a good fit
while the filter had already thrown out that whole region.

```mermaid
flowchart TD
  Toml["profile.toml (gitignored)"] --> Loader[services/profile.py]
  Loader --> Prompt[fit_agent prompt]
  Loader --> Filters[jobscout filters and ranking]
```

## Scheduling

Two paths, one preferred:

**macOS calendar LaunchAgent (recommended).** `python offertrail.py
install-schedule` writes `~/Library/LaunchAgents/com.offertrail.scout.plist`.
It fires at 6:30, does not start at login, and does not keep the app running.
Detection lives in `services/launchd_schedule.py`. When that plist is present,
the in-process 6:30 cron is skipped so the scout never runs twice.

**In-process APScheduler (fallback).** On Linux/Windows, or on macOS when the
LaunchAgent is not installed, `services/scheduler.py` owns 6:30 inside the web
process. Nothing fires while the app is closed. Mitigations: APScheduler's
misfire grace window covers brief unavailability, and `catch_up_if_missed`
compares a `.last_scout` timestamp against today's scheduled time on startup
and runs the scout if the slot was missed. The scout itself is blocking and
slow, so it runs via `asyncio.to_thread` and never occupies the event loop.

## Data model

```mermaid
erDiagram
  Company ||--o{ Application : has
  Application ||--o{ FollowUp : has
  Application ||--o{ StageEvent : logs
  Application ||--o{ FitReport : caches

  Application {
    int id
    string role_title
    enum stage
    int salary_min
    int salary_max
    datetime updated_at
  }
  StageEvent {
    enum from_stage
    enum to_stage
    datetime created_at
  }
  FollowUp {
    date due_date
    string note
    bool done
  }
  FitReport {
    text job_description
    text analysis
    string model_name
  }
```

- `applications.stage` is denormalized for cheap filtering; `stage_events` is
  the source of truth for history. An index on `(stage, updated_at)` serves
  the two hottest queries: filter-by-stage and staleness.
- `fit_reports` caches every analysis. Re-rendering a page never re-runs the
  model; re-analyzing appends a new report rather than overwriting.

## Stage state machine

```mermaid
stateDiagram-v2
  [*] --> wishlist
  wishlist --> applied
  applied --> oa
  applied --> phone
  oa --> phone
  phone --> onsite
  phone --> offer
  onsite --> offer
  applied --> rejected
  oa --> rejected
  phone --> rejected
  onsite --> rejected
  wishlist --> withdrawn
  applied --> withdrawn
  oa --> withdrawn
  phone --> withdrawn
  onsite --> withdrawn
```

Transitions are a `dict[Stage, frozenset[Stage]]` allow-list. Design choices:

- `applied → phone` exists because many companies skip online assessments.
- `phone → offer` exists because small companies sometimes offer after one call.
- No backward moves, no self-moves. `offer`, `rejected`, `withdrawn` are terminal.
- Every non-terminal stage can be `withdrawn` — you can always walk away.

Violations raise `InvalidTransitionError` (domain) → HTTP 409 (API) → inline
error banner (UI).

## Fit agent boundary

`services/fit_agent.py` is the only module that knows Ollama exists. The
prompt is a versioned constant with a fixed output contract (fit score /
strengths / gaps / tailored bullets). Failure mode: `OllamaUnavailableError`
→ 503 with instructions, everything else keeps working.

**Scaling path (deliberately not built):** if this were multi-user, the
synchronous call becomes a queued job — `POST /analyze` enqueues, a worker
writes the `FitReport`, the UI polls or gets pushed the partial. The seam
already exists; nothing above the service layer would change.

## Durability

`services/backup.py` snapshots the database through SQLite's online backup
API rather than copying the file. A copy taken mid-write can capture a torn
page and produce a database that will not open; the backup API takes a
consistent snapshot while the app keeps serving.

A snapshot runs before every scheduled scout, since that is the only
unattended writer. The last 14 are kept. `restore` takes its own snapshot of
what it is about to replace, so a mistaken restore is reversible.

JSON export exists for the failure a `.db` snapshot handles badly: if a schema
migration corrupts something, an old binary file is awkward to merge, while
JSON can always be read and re-imported.

## Persistence choices

- **SQLite** because this is single-user and local-first.
  `check_same_thread=False` because FastAPI may resume a request on a
  different thread.
- **Alembic** owns schema evolution (`alembic upgrade head`);
  `Base.metadata.create_all` also runs at startup so a fresh clone works with
  zero setup. Postgres swap = change `OFFERTRAIL_DATABASE_URL`, run migrations.
- Weekly-application aggregation happens in Python instead of SQL date
  functions — the dataset is personal-scale and it keeps queries portable
  between SQLite and Postgres.

## At 10k+ applications (interview thought experiment)

Not needed for one job hunt, but the levers are:

1. Pagination on the list endpoints (offset now, keyset if it ever hurts).
2. The `(stage, updated_at)` composite index already covers the hot paths;
   add `(company_id, created_at)` if per-company timelines become a view.
3. Move weekly aggregation into SQL `GROUP BY` once rows stop fitting in memory.
4. Postgres + connection pooling once there's more than one writer.
