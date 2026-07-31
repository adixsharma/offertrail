"""Which companies to watch and how to rank what they post.

Edit this file to change WHERE the scout looks. Edit `profile.toml` to change
WHO it is looking for — job titles, locations, and salary floor all come from
the profile, so the LLM prompt and these filters can never drift apart.

All matching is case-insensitive.
"""

from __future__ import annotations

from app.services.profile import get_profile

_profile = get_profile()

CONFIG = {
    "api_base_url": "http://localhost:8000",

    # ------------------------------------------------------------------ #
    # SOURCES — interleaved sectors so the Ollama heat-cap doesn't burn
    # on one company. Growth / Series-A-ish first, then mid SaaS, then
    # autonomy/defense, then ultra-selective last.
    # ------------------------------------------------------------------ #
    "sources": [
        # --- Growth / Series A–B style (live-checked Jul 2026) ---
        {"board": "ashby", "slug": "linear", "company_name": "Linear"},
        {"board": "greenhouse", "slug": "vercel", "company_name": "Vercel"},
        {"board": "ashby", "slug": "supabase", "company_name": "Supabase"},
        # Clerk Ashby board is often empty — skip until it has postings.
        {"board": "ashby", "slug": "resend", "company_name": "Resend"},
        {"board": "ashby", "slug": "temporal", "company_name": "Temporal"},
        {"board": "ashby", "slug": "n8n", "company_name": "n8n"},
        {"board": "ashby", "slug": "hex", "company_name": "Hex"},
        {"board": "ashby", "slug": "hightouch", "company_name": "Hightouch"},
        {"board": "ashby", "slug": "mercury", "company_name": "Mercury"},
        {"board": "ashby", "slug": "ramp", "company_name": "Ramp"},
        {"board": "ashby", "slug": "plaid", "company_name": "Plaid"},
        {"board": "ashby", "slug": "notion", "company_name": "Notion"},
        {"board": "ashby", "slug": "airtable", "company_name": "Airtable"},
        {"board": "ashby", "slug": "webflow", "company_name": "Webflow"},
        {"board": "ashby", "slug": "miro", "company_name": "Miro"},
        {"board": "ashby", "slug": "benchling", "company_name": "Benchling"},
        {"board": "ashby", "slug": "loom", "company_name": "Loom"},
        {"board": "ashby", "slug": "cursor", "company_name": "Cursor"},
        {"board": "greenhouse", "slug": "brex", "company_name": "Brex"},
        {"board": "greenhouse", "slug": "gusto", "company_name": "Gusto"},
        {"board": "greenhouse", "slug": "affirm", "company_name": "Affirm"},
        {"board": "greenhouse", "slug": "chime", "company_name": "Chime"},
        # --- Mid SaaS / tools / edu / consumer ---
        {"board": "greenhouse", "slug": "gitlab", "company_name": "GitLab"},
        {"board": "ashby", "slug": "sentry", "company_name": "Sentry"},
        {"board": "greenhouse", "slug": "twilio", "company_name": "Twilio"},
        {"board": "greenhouse", "slug": "dropbox", "company_name": "Dropbox"},
        {"board": "greenhouse", "slug": "boxinc", "company_name": "Box"},
        {"board": "greenhouse", "slug": "okta", "company_name": "Okta"},
        {"board": "greenhouse", "slug": "asana", "company_name": "Asana"},
        {"board": "greenhouse", "slug": "mongodb", "company_name": "MongoDB"},
        {"board": "greenhouse", "slug": "elastic", "company_name": "Elastic"},
        {"board": "greenhouse", "slug": "postman", "company_name": "Postman"},
        {"board": "greenhouse", "slug": "warp", "company_name": "Warp"},
        {"board": "greenhouse", "slug": "coursera", "company_name": "Coursera"},
        {"board": "greenhouse", "slug": "khanacademy", "company_name": "Khan Academy"},
        {"board": "greenhouse", "slug": "duolingo", "company_name": "Duolingo"},
        {"board": "greenhouse", "slug": "toast", "company_name": "Toast"},
        {"board": "greenhouse", "slug": "discord", "company_name": "Discord"},
        {"board": "greenhouse", "slug": "nextdoor", "company_name": "Nextdoor"},
        {"board": "greenhouse", "slug": "lyft", "company_name": "Lyft"},
        {"board": "greenhouse", "slug": "instacart", "company_name": "Instacart"},
        {"board": "greenhouse", "slug": "roblox", "company_name": "Roblox"},
        {"board": "greenhouse", "slug": "samsara", "company_name": "Samsara"},
        {"board": "greenhouse", "slug": "datadog", "company_name": "Datadog"},
        {"board": "greenhouse", "slug": "cloudflare", "company_name": "Cloudflare"},
        {"board": "greenhouse", "slug": "figma", "company_name": "Figma"},
        {"board": "greenhouse", "slug": "block", "company_name": "Block"},
        {"board": "greenhouse", "slug": "robinhood", "company_name": "Robinhood"},
        {"board": "greenhouse", "slug": "coinbase", "company_name": "Coinbase"},
        # --- Autonomy / robotics / defense (included, not exclusive) ---
        {"board": "lever", "slug": "zoox", "company_name": "Zoox"},
        {"board": "greenhouse", "slug": "andurilindustries", "company_name": "Anduril"},
        {"board": "lever", "slug": "shieldai", "company_name": "Shield AI"},
        {"board": "ashby", "slug": "saronic", "company_name": "Saronic"},
        {"board": "ashby", "slug": "skydio", "company_name": "Skydio"},
        {"board": "greenhouse", "slug": "waymo", "company_name": "Waymo"},
        {"board": "lever", "slug": "palantir", "company_name": "Palantir"},
        # --- Ultra-selective last (likelihood gate usually drops these) ---
        {"board": "greenhouse", "slug": "stripe", "company_name": "Stripe"},
        {"board": "greenhouse", "slug": "databricks", "company_name": "Databricks"},
        {"board": "greenhouse", "slug": "airbnb", "company_name": "Airbnb"},
        {"board": "ashby", "slug": "openai", "company_name": "OpenAI"},
        {"board": "greenhouse", "slug": "anthropic", "company_name": "Anthropic"},
        {"board": "ashby", "slug": "perplexity", "company_name": "Perplexity"},
        {"board": "ashby", "slug": "elevenlabs", "company_name": "ElevenLabs"},
    ],

    # ------------------------------------------------------------------ #
    # WHO WE ARE LOOKING FOR — all of this comes from profile.toml.
    # ------------------------------------------------------------------ #
    "title_include": _profile.target_roles,
    "title_exclude": _profile.avoid_roles,
    "primary_locations": _profile.primary_locations,
    "secondary_locations": _profile.secondary_locations,
    "countries": _profile.countries,
    "require_location_match": _profile.require_location,
    "salary_floor": _profile.comp_floor,
    "max_stated_yoe": _profile.max_years_required,

    # Reject a posting whose title names a non-software discipline, unless it
    # also carries a software signal ("Embedded Software Engineer" survives,
    # "Electrical Engineer I" does not).
    "non_cs_disciplines": [
        "electrical", "mechanical", "manufacturing", "aerospace", "avionics",
        "structures", "structural", "civil", "chemical", "thermal", "optics",
        "rf ", "analog", "pcb", "asic", "fpga", "power electronics", "flight test",
    ],
    "software_override": [
        "software", "firmware", "swe", "developer", "programmer", "devops",
        "sdet", "qa ", "test automation", "backend", "frontend", "full stack",
        "full-stack", "python", "embedded software", "systems software",
    ],

    # Drop postings older than this. Boards keep evergreen listings open for
    # months; those are usually pipeline-building, not real openings.
    "max_posting_age_days": 45,

    # ------------------------------------------------------------------ #
    # FIT GATE — how picky the local LLM should be before a job is added.
    # ------------------------------------------------------------------ #
    "use_ollama_fit": True,
    "fit_accept_tiers": ["strong", "moderate"],
    "min_likelihood": 2.0,
    "add_if_fit_unavailable": False,

    "score_weights": {
        "skills": 0.20,
        "role": 0.16,
        "likelihood": 0.36,       # can I get this in a tight new-grad market?
        "reputation": 0.03,
        "product": 0.03,
        "early_career": 0.08,     # junior / new-grad / engineer I titles
        "remote": 0.02,
        "location": 0.04,         # SF/Bay, LA-OC, NYC preferred (soft)
        "growth": 0.08,           # Series A–B / growth cos that hire juniors
    },

    # Soft company judgment — unlisted = 3. FAANG-tier capped in ranking when
    # likelihood is low (prestige tax in rank.py).
    "company_reputation": {
        "stripe": 5, "databricks": 5, "openai": 5, "anthropic": 5, "airbnb": 5,
        "perplexity": 4, "elevenlabs": 4, "cursor": 4,
        "datadog": 4, "cloudflare": 4, "figma": 4, "zoox": 4, "anduril": 4,
        "waymo": 4, "palantir": 4,
    },
    "default_reputation": 3,

    # Growth / Series-A-adjacent boost (1–5). These still hire juniors more
    # often than FAANG in 2026. Unlisted → default_growth.
    "company_growth": {
        "linear": 5, "vercel": 5, "supabase": 5, "clerk": 5, "resend": 5,
        "temporal": 5, "n8n": 5, "hex": 5, "hightouch": 5, "mercury": 5,
        "ramp": 4, "plaid": 4, "notion": 4, "airtable": 4, "webflow": 4,
        "miro": 4, "benchling": 4, "loom": 4, "cursor": 5, "brex": 4,
        "gusto": 4, "affirm": 3, "chime": 3, "sentry": 4, "gitlab": 4,
        "samsara": 4, "warp": 4, "postman": 3, "toast": 3,
    },
    "default_growth": 3,

    "product_interest": {
        "linear": 4, "vercel": 4, "supabase": 4, "cursor": 5, "samsara": 4,
        "zoox": 4, "anduril": 4, "gitlab": 4, "sentry": 4, "notion": 3,
    },
    "default_product_interest": 3,

    "max_new_per_run": 20,
    # Let strong companies contribute several roles; soft variety mixes the list.
    # Great fits are NEVER dropped just because that company already appears.
    "max_titles_scored_per_company": 8,
    "max_per_company_soft": 5,       # after this, mid-tier yields to other cos when close
    "max_per_company_hard": 12,      # safety only — stops one board taking every slot
    "diversity_score_margin": 0.5,   # within this gap, prefer under-represented company
    "great_fit_score": 7.0,          # overall ≥ this → keep regardless of company count
    "great_fit_likelihood": 3.5,     # or get-it ≥ this → keep
    "score_pool_buffer": 15,         # score extras so soft-mix has room to choose
    "max_fresh_scores_per_run": 50,  # morning: OK to tax local Ollama when idle
    "fit_cache_ttl_days": 45,
    "request_timeout_seconds": 20,
}
