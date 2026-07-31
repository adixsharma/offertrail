# AI Workflow

How I use Cursor on this project — process that worked, review habits, and
bugs that only showed up from daily use.

## Process

1. **Plan mode first.** Before any code, I had the agent read my resume and my
   job-hunt schedule, propose project directions, and write a scoped plan:
   stack, data model, MVP cut lines, and an explicit "out of scope" list.
   The plan file lives in version history; the build followed it.
2. **Domain before framework.** The first real code was the stage state
   machine as pure Python with unit tests — no FastAPI, no database. That
   forced the transition rules to be decided (can you skip OA? is rejected
   terminal?) before any plumbing existed.
3. **Layered build with checkpoints.** Models → services → API → UI → fit
   agent, running the test suite after each layer. The agent verified the UI
   in a real browser and exercised the Ollama-offline path before the happy
   path. The screenshots in `docs/screenshots/` are from my own running
   instance, not mockups — the fit analysis in them is live `llama3.2` output.
4. **Rules as guardrails.** `.cursor/rules/offertrail.mdc` encodes the
   conventions (no business logic in routes, transitions only via the domain
   layer) so later agent sessions can't erode the architecture.

## How the agent fits in

The agent is useful for scaffolding, repetitive wiring, first drafts of tests
and docs, and quick searches when I’m fixing something. Architecture
constraints live in `.cursor/rules/` so sessions stay consistent; I still
review diffs and run the app against a real board and Ollama.

## Prompt patterns that worked

- **Constraint-first prompts.** "Routes must not contain business logic;
  the state machine must be testable without a database" produced a
  better-shaped codebase than "build a job tracker" ever would.
- **Fail the sad path first.** Asking the agent to demo the Ollama-offline
  error before running a real analysis caught the UX for the most common
  real-world state (Ollama not running) instead of treating it as an
  afterthought.
- **Plan → confirm → execute.** Locking scope in a written plan before
  generation kept the MVP an MVP. Every "wouldn't it be cool if" went to the
  plan's out-of-scope list instead of the codebase.

## What I'd flag in code review (and did)

- Timezone consistency: overdue follow-ups compared UTC datetimes against
  local dates in one spot; the fix standardizes on local dates for anything
  the user perceives as "today."
- Rendering model output: the fit report is markdown-ish text from an LLM.
  It gets HTML-escaped before the lightweight heading/bullet rendering, so a
  malicious job description can't inject markup.

## Bugs that only running it found

Two of these came from using the thing daily rather than from reading the
code, which is the honest argument for building tools you actually need.

- **The Canada bug.** The location filter listed `", ca"` to catch California.
  It also matches `", Canada"`. Combined with a bare `"remote"` keyword that
  passed any remote job anywhere on Earth, 37 of my 224 tracked jobs were in
  countries I cannot work in — Toronto, Calgary, Poland, India. I only noticed
  because the same Canadian roles kept showing up. The rewrite in
  `jobscout/locations.py` uses word boundaries and an explicit country list,
  and the tests are built from the exact strings that leaked through.
- **Backups eating themselves.** `restore` takes a safety snapshot of the
  current database before overwriting it. Both filenames were timestamped to
  the second, so restoring right after a backup overwrote the snapshot being
  restored from — then restored the file it had just clobbered. A test caught
  it before I ever needed the feature, which is the whole point of testing the
  recovery path rather than assuming it works.

- **Company location standing in for job location.** Cards showed the
  company's location, which was whatever the first scouted posting happened to
  say. Every Zoox role claimed Foster City. Jobs now carry their own location.
