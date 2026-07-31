"""Decides whether a posting's location is somewhere you can actually work.

This exists because naive substring matching gets geography badly wrong. The
original filter accepted `", ca"` for California, which also matches
`"Toronto, Canada"` — and accepted any string containing `"remote"`, which let
in `"Remote - EMEA"` and `"Remote (Poland)"`. Roughly one in seven jobs on the
board came from another country.

The rules, in order:

1. A posting listing several locations passes if ANY of them works. Boards
   write these as `"Chicago, IL, USA; New York, NY, USA"`.
2. An explicit signal for an allowed country wins immediately — a state code,
   a state name, a known city, or the country name itself.
3. Otherwise, a foreign marker rejects the posting.
4. Bare `"Remote"` with no country mentioned anywhere is ambiguous, so it
   passes. Rejecting it would lose real US remote roles.
5. Anything left over is rejected. An unrecognised city is far more likely to
   be foreign than a US city the profile forgot to list.
"""

from __future__ import annotations

import re

US_STATE_CODES = frozenset(
    """
    al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo
    mt ne nv nh nj nm ny nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy
    dc
    """.split()
)

US_STATE_NAMES = frozenset(
    [
        "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
        "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho",
        "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana",
        "maine", "maryland", "massachusetts", "michigan", "minnesota",
        "mississippi", "missouri", "montana", "nebraska", "nevada",
        "new hampshire", "new jersey", "new mexico", "new york",
        "north carolina", "north dakota", "ohio", "oklahoma", "oregon",
        "pennsylvania", "rhode island", "south carolina", "south dakota",
        "tennessee", "texas", "utah", "vermont", "virginia", "washington",
        "west virginia", "wisconsin", "wyoming", "district of columbia",
    ]
)

# Names for the United States as boards write them.
US_COUNTRY_WORDS = frozenset(
    ["united states", "usa", "us", "u.s.", "u.s.a.", "america",
     "north america", "americas", "united states of america"]
)

# Countries, regions, and territory codes that mean "not here". Deliberately
# broad: a false reject costs one job, a false accept wastes an application.
NON_US_MARKERS = frozenset(
    [
        # North America (non-US)
        "canada", "canadian", "ontario", "quebec", "alberta", "manitoba",
        "saskatchewan", "nova scotia", "british columbia", "toronto",
        "vancouver", "montreal", "calgary", "ottawa", "edmonton", "waterloo",
        "mexico", "guadalajara", "mexico city",
        # Europe
        "united kingdom", "england", "scotland", "wales", "london",
        "manchester", "edinburgh", "ireland", "dublin", "germany", "berlin",
        "munich", "hamburg", "france", "paris", "spain", "madrid",
        "barcelona", "portugal", "lisbon", "porto", "netherlands",
        "amsterdam", "belgium", "brussels", "switzerland", "zurich",
        "geneva", "austria", "vienna", "italy", "milan", "rome", "poland",
        "warsaw", "krakow", "czech", "prague", "romania", "bucharest",
        "hungary", "budapest", "bulgaria", "sofia", "greece", "athens",
        "sweden", "stockholm", "norway", "oslo", "denmark", "copenhagen",
        "finland", "helsinki", "estonia", "tallinn", "lithuania", "latvia",
        "ukraine", "kyiv", "serbia", "belgrade", "croatia", "cyprus",
        "turkey", "istanbul",
        # Asia-Pacific
        "india", "bangalore", "bengaluru", "hyderabad", "pune", "mumbai",
        "delhi", "gurgaon", "noida", "chennai", "china", "beijing",
        "shanghai", "shenzhen", "hong kong", "taiwan", "taipei", "japan",
        "tokyo", "osaka", "korea", "seoul", "singapore", "malaysia",
        "kuala lumpur", "indonesia", "jakarta", "thailand", "bangkok",
        "vietnam", "hanoi", "philippines", "manila", "australia", "sydney",
        "melbourne", "brisbane", "perth", "new zealand", "auckland",
        # Middle East / Africa
        "israel", "tel aviv", "jerusalem", "uae", "dubai", "abu dhabi",
        "saudi", "riyadh", "qatar", "doha", "egypt", "cairo", "nigeria",
        "lagos", "kenya", "nairobi", "south africa", "cape town",
        "johannesburg", "morocco",
        # Latin America
        "brazil", "brasil", "sao paulo", "rio de janeiro", "argentina",
        "buenos aires", "chile", "santiago", "colombia", "bogota",
        "medellin", "peru", "lima", "uruguay", "montevideo", "costa rica",
        # Region labels
        "emea", "apac", "latam", "anz", "dach", "benelux", "nordics",
        "middle east", "asia pacific", "asia-pacific", "latin america",
        "europe", "european", "eu remote", "uk remote", "india remote",
    ]
)

# Remote wording that says nothing about country.
AMBIGUOUS_REMOTE = frozenset(
    ["remote", "anywhere", "worldwide", "global", "distributed", "virtual"]
)

# Splits multi-location strings without breaking "San Francisco, CA" apart.
_SEGMENT_SPLIT = re.compile(r"[;•|/\n]| or | and |,?\s+&\s+", re.IGNORECASE)

# ", CA" matches California but not ", Canada" — the word boundary after the
# code is what the original substring check was missing.
_STATE_CODE_RE = re.compile(
    r"(?:,|\bin)\s*(" + "|".join(sorted(US_STATE_CODES)) + r")\b",
    re.IGNORECASE,
)

_US_COUNTRY_RE = re.compile(
    r"\b(united states of america|united states|u\.s\.a\.|u\.s\.|usa|us|"
    r"north america|americas|america)\b",
    re.IGNORECASE,
)


def _normalize(location: str) -> str:
    return " ".join((location or "").lower().split())


def _segments(location: str) -> list[str]:
    parts = [p.strip(" ,-–—()") for p in _SEGMENT_SPLIT.split(location)]
    return [p for p in parts if p]


def has_non_us_marker(text: str) -> bool:
    """True if the text names a country or region outside the United States."""
    return any(_contains(text, marker) for marker in NON_US_MARKERS)


def has_us_marker(text: str, cities: list[str] | None = None) -> bool:
    """True if the text names a US state, US city, or the country itself."""
    if _STATE_CODE_RE.search(text):
        return True
    if any(_contains(text, name) for name in US_STATE_NAMES):
        return True
    if _US_COUNTRY_RE.search(text):
        return True
    return any(_contains(text, city) for city in (cities or []))


def is_ambiguous_remote(text: str) -> bool:
    return any(_contains(text, word) for word in AMBIGUOUS_REMOTE)


def _contains(haystack: str, needle: str) -> bool:
    """Word-boundary-aware substring match, so 'us' never matches 'Aarhus'."""
    if not needle:
        return False
    pattern = r"\b" + re.escape(needle).replace(r"\ ", r"\s+") + r"\b"
    return re.search(pattern, haystack) is not None


def is_workable(location: str, cities: list[str], *, allow_blank: bool = True) -> bool:
    """Whether a posting's location is somewhere the candidate can work.

    `cities` is the combined primary and secondary list from profile.toml.
    Blank locations pass unless the profile demands an explicit match.
    """
    loc = _normalize(location)
    if not loc:
        return allow_blank

    # A US option anywhere in a multi-location posting is enough.
    for segment in _segments(loc):
        if has_us_marker(segment, cities) and not _segment_is_foreign_only(segment, cities):
            return True

    if has_non_us_marker(loc):
        return False
    return is_ambiguous_remote(loc)


def _segment_is_foreign_only(segment: str, cities: list[str]) -> bool:
    """Guards against a foreign city sharing a name with a US state word."""
    if not has_non_us_marker(segment):
        return False
    # "Remote - US, Canada" mentions both; the US half still counts.
    return not _US_COUNTRY_RE.search(segment) and not _STATE_CODE_RE.search(segment)
