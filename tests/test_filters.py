"""Prefilter tests, built from location strings that really appeared on the board.

The location cases below are not hypothetical. Before this filter was fixed,
every string in NON_US_LOCATIONS passed and put a job I could not take onto my
Suggested list — 37 of 224 rows, mostly Canadian.
"""

from datetime import datetime, timedelta, timezone

import pytest

from jobscout import filters

CFG = {
    "title_include": ["software engineer", "backend", "qa engineer", "firmware"],
    "title_exclude": ["senior", "staff", "intern", "electrical engineer"],
    "primary_locations": ["san francisco", "bay area", "new york", "nyc"],
    "secondary_locations": ["seattle", "austin", "dallas"],
    "non_cs_disciplines": ["electrical", "mechanical", "aerospace"],
    "software_override": ["software", "firmware"],
    "require_location_match": False,
    "salary_floor": 70000,
    "max_posting_age_days": 45,
    "max_stated_yoe": 2.0,
}

# Real values pulled from the companies table after the scout had been running
# for weeks. Every one of these used to pass.
NON_US_LOCATIONS = [
    "Remote Canada",
    "Remote, Canada",
    "Toronto, Canada",
    "Calgary, Alberta, Canada",
    "Vancouver, BC",
    "London, UK",
    "Dublin, Ireland",
    "Berlin, Germany",
    "Remote (Poland)",
    "Bangalore, India",
    "Tokyo, Japan",
    "Singapore",
    "Sydney, Australia",
    "Sao Paulo, Brazil",
    "Mexico City, Mexico",
    "Tel Aviv, Israel",
    "Remote - EMEA",
    "Remote - APAC",
    "Remote - LATAM",
]

US_LOCATIONS = [
    "San Francisco, CA",
    "Foster City, CA",
    "Costa Mesa, CA",
    "San Francisco, California",
    "Redwood City, California",
    "San Francisco HQ",
    "SF Bay Area",
    "Hybrid - San Francisco, New York City",
    "New York, NY",
    "NYC",
    "Dallas, Texas",
    "Seattle, Washington, United States",
    "Chicago, IL, USA; New York, NY, USA",
    "San Francisco, CA • New York, NY • United States",
    "California; Oregon; Washington",
    "Boston, MA",
    "Denver, CO",
    "Austin, TX",
    "United States",
    "Remote - US",
    "US Remote",
    "Remote (United States)",
    # A posting open to both countries is still a job I can take.
    "Remote - US, Canada",
]


@pytest.mark.parametrize("location", NON_US_LOCATIONS)
def test_rejects_locations_outside_the_us(location):
    assert filters.location_ok(location, CFG) is False


@pytest.mark.parametrize("location", US_LOCATIONS)
def test_accepts_us_locations(location):
    assert filters.location_ok(location, CFG) is True


def test_california_abbreviation_does_not_match_canada():
    """The original bug: ", ca" matched ", Canada" as a substring."""
    assert filters.location_ok("San Jose, CA", CFG) is True
    assert filters.location_ok("Toronto, Canada", CFG) is False


def test_bare_remote_is_allowed():
    """Ambiguous, but rejecting it would lose real US remote roles."""
    assert filters.location_ok("Remote", CFG) is True


def test_blank_location_follows_profile_setting():
    assert filters.location_ok("", CFG) is True
    strict = {**CFG, "require_location_match": True}
    assert filters.location_ok("", strict) is False


def test_non_us_gets_its_own_reject_reason():
    job = {"role_title": "Software Engineer", "location": "Toronto, Canada"}
    assert filters.reject_reason(job, CFG) == "non_us"


def test_unreadable_location_reason_is_not_non_us():
    job = {"role_title": "Software Engineer", "location": "Planet Zorb"}
    assert filters.reject_reason(job, CFG) == "loc"


# --- titles -----------------------------------------------------------------


def test_seniority_is_excluded():
    assert filters.title_ok("Senior Software Engineer", CFG) is False
    assert filters.title_ok("Software Engineer", CFG) is True


def test_engineer_two_survives_because_it_is_often_early_career():
    assert filters.title_ok("Software Engineer II", CFG) is True


def test_hardware_disciplines_rejected_unless_the_work_is_software():
    assert filters.title_ok("Electrical Engineer", CFG) is False
    assert filters.title_ok("Firmware Engineer", CFG) is True


# --- freshness --------------------------------------------------------------


def test_stale_postings_are_dropped():
    old = datetime.now(timezone.utc) - timedelta(days=120)
    assert filters.posting_is_fresh({"posted_at": old}, CFG) is False


def test_recent_postings_pass():
    recent = datetime.now(timezone.utc) - timedelta(days=3)
    assert filters.posting_is_fresh({"posted_at": recent}, CFG) is True


def test_missing_date_is_not_held_against_a_posting():
    assert filters.posting_is_fresh({}, CFG) is True


# --- salary -----------------------------------------------------------------


def test_salary_below_floor_rejected_but_unknown_salary_passes():
    assert filters.salary_ok({"salary_max": 45000}, CFG) is False
    assert filters.salary_ok({"salary_max": 150000}, CFG) is True
    assert filters.salary_ok({}, CFG) is True
