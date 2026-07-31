# OfferTrail

A job hunt tracker that goes looking for the jobs itself.

Every morning at 6:30 it reads the public job boards of companies you care
about, scores each posting against your background using a language model
running on your own machine, and drops the ones worth your time onto a
Suggested board. You wake up, review the list, and move the good ones into a
pipeline that tracks them through to an offer.

Nothing leaves your computer. Your resume goes into a local model, not an API.

I built this because I was job hunting as a recent CS grad and doing the same
three things every morning: refreshing career pages, deciding whether a
posting was realistic for someone with my experience, and losing track of what
I had already applied to. This does all three.

---

## What it does

**Suggested** is the morning list. Each card shows a 0–10 score, the tier
(Strong, Moderate, or Stretch), your realistic odds, and one sentence on why
it was picked. Apply moves it into the pipeline; Pass makes it go away.

![The Suggested board: ranked jobs with fit scores, tiers, and a one-line reason for each](docs/screenshots/suggested-board.png)

That is a real morning. The scout read about 9,500 postings across 63 company
boards overnight, threw out everything that wasn't plausible, and left 159
worth looking at — each with a score, a tier, and one line explaining why it
made the cut.

**Pipeline** tracks everything you're chasing, with stages, notes, salary, and
follow-up reminders. The counters at the top are the ones that actually matter
when you're deep in a search: how many are live, how many have gone stale, and
which follow-ups you're late on.

![The Pipeline: every application with stage, score, and last activity, plus overdue follow-ups](docs/screenshots/pipeline.png)

**Tracker detail** is one application in full: score, why it surfaced, the
breakdown bars, the stage track with legal next moves, follow-ups, and a
quieter fit-analysis slab underneath. Open it from a Suggested title or a
Pipeline row.

![Tracker detail: one job with score, why it surfaced, subcategory bars, and the stage track](docs/screenshots/tracker-detail.png)

**Fit Agent** scores any job description against your background and rewrites
three resume bullets to target it. It runs entirely on your machine.

The analysis below is real output from `llama3.2` on an Anduril early-career
posting. Note that it scored skills 2/5 and called the fit Moderate rather
than telling me what I wanted to hear — an honest read on a job I'd already
applied to is worth more than an encouraging one.

![Fit analysis: score breakdown, matching strengths, gaps with mitigations, and tailored resume bullets](docs/screenshots/fit-analysis.png)

**Ollama On/Off** sits in the top bar. The model is off by default and only
wakes for the few minutes it is needed, because it is hard on the CPU.

### Stage machine

Applications move through an explicit state machine rather than a free-text
status field:

```text
wishlist -> applied -> oa -> phone -> onsite -> offer
                    -> rejected / withdrawn (terminal)
```

Invalid moves are rejected at the domain layer with a 409, so an application
can never jump from `wishlist` straight to `offer`. Every transition is
recorded, which is what makes "how long am I sitting in phone screens"
answerable. The rules live in one place,
[`app/domain/stages.py`](app/domain/stages.py), and are covered by tests.

---

## Quick start

Requires Python 3.12+ and [Ollama](https://ollama.com).

```bash
git clone https://github.com/adixsharma/offertrail && cd offertrail
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp profile.example.toml profile.toml   # then edit it — this is the only setup
ollama pull llama3.2

python offertrail.py start
```

Open <http://localhost:8000>.

```bash
python offertrail.py doctor   # check profile, database, Ollama, schedule
```

### Profile

`profile.toml` is the one file you edit. It holds your background, the job
titles you want, and where you are willing to work. Both halves of the system
read it, so the model scoring your fit and the filter deciding what is too far
away can never disagree. It is gitignored, so your resume never ends up in a
commit.

```toml
[candidate]
degree = "BS Computer Science"
years_experience = 0.5
comp_floor = 70000

[locations]
primary = ["san francisco", "bay area", "new york"]
countries = ["united states"]

[roles]
target = ["software engineer", "backend", "qa engineer"]
avoid = ["senior", "staff", "electrical engineer"]
```

The more specific your `[background]` section is, the better the fit scores
get. Vague input produces vague output.

### Optional: Docker

```bash
cp profile.example.toml profile.toml   # edit it first
docker compose up --build
```

Compose expects a real `profile.toml`. Without it the image falls back to the
example profile and scores jobs for a fictional person.

---

## Commands

| Command | What it does |
|---|---|
| `python offertrail.py start` | Web app plus the daily scout. The usual one. |
| `python offertrail.py doctor` | Check profile, database, Ollama, and schedule |
| `python offertrail.py scout --dry-run` | Show what the scout would add, write nothing |
| `python offertrail.py scout --no-fit` | Skip the model — fast check of titles and places |
| `python offertrail.py scout --limit 10` | Cap how many get added |
| `python offertrail.py backup` | Snapshot the database |
| `python offertrail.py backups` | List snapshots |
| `python offertrail.py restore <file>` | Roll back to a snapshot |
| `python offertrail.py export` | Dump everything to JSON |
| `python offertrail.py prune` | List suggested jobs outside your countries |
| `python offertrail.py install-schedule` | macOS: fire the scout at 6:30 via launchd |
| `python offertrail.py uninstall-schedule` | macOS: remove that calendar job |

API docs while the app is running: <http://localhost:8000/docs>.

### Keeping the scout running

**macOS (recommended):** install a calendar LaunchAgent once. It fires at 6:30,
does **not** start at login, and does **not** keep the app running all day.

```bash
python offertrail.py install-schedule
```

Turn it off with `python offertrail.py uninstall-schedule`. When that job is
installed, the in-process 6:30 cron is skipped so the scout never runs twice.
Open the UI whenever you want with `python offertrail.py start`.

If macOS prompts to allow a background item the first time, choose Allow.
Logs go to `~/Library/Logs/OfferTrail/` (not the repo — launchd cannot write
under Documents).

**Manual / Linux / Windows:** keep `python offertrail.py start` running and
the scout fires in-process at 6:30. If the machine was asleep at that time,
the scout runs shortly after you next start the app.

### Your data

The database is a single SQLite file, `offertrail.db`, in the project
directory. A snapshot is taken automatically before every scheduled scout, and
the last 14 are kept in `backups/`. `export` writes JSON — use that to survive
a schema change or move to another machine.

---

## Configuration

Once it is running, two files control what shows up:

- **`profile.toml`** — who you are, what titles you want, where you will work.
- **[`jobscout/config.py`](jobscout/config.py)** — which companies to watch,
  and how much each ranking signal counts.

```bash
python offertrail.py scout --dry-run   # read the picks and the reasons
# edit profile.toml or jobscout/config.py
python offertrail.py scout --dry-run   # again
python offertrail.py scout             # when the list looks right
```

Dry runs also print why postings were rejected, in buckets like `title_miss`,
`non_us`, `stale`, and `yoe`. If a company shows `skipped`, its board slug has
moved — check the careers page and fix it in `config.py`. Dead sources are
skipped rather than aborting the run.

Optional settings, all prefixed `OFFERTRAIL_`:

| Variable | Default |
|---|---|
| `OFFERTRAIL_SCOUT_HOUR` / `_MINUTE` | `6` / `30` |
| `OFFERTRAIL_SCOUT_ENABLED` | `true` |
| `OFFERTRAIL_OLLAMA_MODEL` | `llama3.2` |
| `OFFERTRAIL_DATABASE_URL` | `sqlite:///./offertrail.db` |
| `OFFERTRAIL_BACKUP_KEEP` | `14` |
| `OFFERTRAIL_STALE_AFTER_DAYS` | `14` |

---

## How it fits together

```mermaid
flowchart TB
  Boards[Greenhouse / Lever / Ashby] --> Scout[jobscout]
  Clock[Daily schedule] --> Scout
  Scout -->|HTTP| App[OfferTrail app]
  Browser[Browser] -->|HTMX| App
  App --> DB[(SQLite)]
  App --> Ollama[Ollama]
```

`profile.toml` (gitignored) configures both the scout’s filters and the fit
prompt, so those never drift apart.

1. **Morning path** — the schedule starts `jobscout`. It pulls public board
   JSON, filters and ranks postings, then POSTs into the app over HTTP. The
   scout never opens SQLite.
2. **Your path** — the browser uses the HTMX UI (Suggested, Pipeline, detail)
   against the same app.
3. **Inside the app** — JSON API and web routes share one services layer and
   the stage-machine domain. That layer is what writes SQLite.
4. **Fit scoring** — scout previews and the Analyze button both call the same
   fit agent → local Ollama. Scores are cached for 45 days in
   `jobscout/fit_cache.db` so re-runs stay cheap.

Two boundaries that matter: the scout never writes the database, and the fit
prompt lives in one place — so a human click and a morning scout can’t disagree
about stages or scores.

### Project structure

```text
offertrail/
├── offertrail.py          # CLI: start, scout, schedule, backup, doctor
├── profile.example.toml   # copy → profile.toml (gitignored resume + prefs)
├── app/                   # the tracker (FastAPI + SQLite + Jinja/HTMX)
│   ├── domain/            # pure rules (stage machine) — no FastAPI/SQL
│   ├── services/          # business logic, fit agent, profile loader
│   ├── routers/           # thin HTTP: api.py (JSON) + web.py (HTML)
│   ├── templates/         # Suggested, Pipeline, detail, partials
│   └── static/            # CSS
├── jobscout/              # the morning finder (boards → filter → rank → fit)
│   ├── boards.py          # Greenhouse / Lever / Ashby clients
│   ├── filters.py         # title, location, YoE, freshness
│   ├── rank.py            # score signals from profile + config
│   ├── fit.py             # calls the app's fit API (never scores alone)
│   └── tracker.py         # POSTs companies/applications over HTTP
├── tests/                 # stage machine, API, filters, backup/restore
├── docs/                  # architecture, AI workflow, screenshots
├── alembic/               # schema migrations
└── Dockerfile             # optional; needs a real profile.toml mounted in
```

**Why two parts.** `jobscout/` finds jobs; `app/` tracks them. The scout only
talks to the app over HTTP, so every new row still goes through the same write
path as a manual add. Both read `profile.toml`, so location filters and fit
scoring stay on the same facts.

More detail in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Stack

| Area | What’s used |
|---|---|
| **Runtime** | Python 3.12, FastAPI |
| **UI** | Jinja2, HTMX (no frontend build) |
| **Data** | SQLAlchemy 2, Alembic, SQLite |
| **Scout schedule** | macOS LaunchAgent, or APScheduler in-process as fallback |
| **Fit analysis** | Ollama (`llama3.2`), local only |
| **Job sources** | Greenhouse, Lever, Ashby public JSON (not LinkedIn/Indeed) |
| **Tests** | pytest — 93 tests covering stages, API, filters, backup/restore |

```bash
python -m pytest
```

---

## Built with Cursor

I use Cursor while building OfferTrail. It speeds up scaffolding, tests, and
UI iteration, and it’s handy for exploring the codebase when something
breaks. More on the workflow in
[`docs/AI_WORKFLOW.md`](docs/AI_WORKFLOW.md).

---

## License

MIT. See [LICENSE](LICENSE).

Job data and resume context stay on your machine. `profile.toml`,
`offertrail.db`, and `backups/` are all gitignored.
