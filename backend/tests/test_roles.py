"""Role-family classifier on real public job titles (tests/fixtures/board_titles.tsv)."""

from __future__ import annotations

import pytest

from ia.opportunities import roles
from tests.conftest import FIXTURES


def _rows() -> list[tuple[str, str]]:
    rows = []
    for line in (FIXTURES / "board_titles.tsv").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            title, family = line.split("\t")
            rows.append((title, family))
    return rows


ROWS = _rows()


def test_fixture_is_large_and_covers_every_family():
    assert len(ROWS) >= 500
    seen = {f for _, f in ROWS}
    assert roles.EXCLUDED_FAMILIES <= seen
    assert {"ml", "genai", "ml_systems", "data_science", "backend", "sde"} <= seen


def test_every_fixture_title_gets_its_expected_family():
    wrong = [(t, f, roles.classify(t)) for t, f in ROWS if roles.classify(t) != f]
    assert wrong == []


@pytest.mark.parametrize(
    ("title", "family"),
    [
        # owner's exclusions: sales, account, customer success, solutions, customer-facing
        # architects, recruiting, HR, marketing
        ("Sales Engineering Intern (London), Summer 2027", "customer_facing"),
        ("Account Executive, Product Sales (Data)", "customer_facing"),
        ("Customer Success Engineer, India", "customer_facing"),
        ("Solutions Engineer Intern 2027 (USA)", "customer_facing"),
        ("Specialist Solutions Architect - AI/ML", "customer_facing"),
        ("Forward Deployed Engineer, India", "customer_facing"),
        ("Intern - People Partner", "recruiting_hr"),
        ("Engineering Compensation Partner", "recruiting_hr"),
        ("Internal Communications Intern (Summer 2027)", "marketing"),
        ("Product Management Intern", "non_engineering"),
        # a team word does not exclude an engineering role
        ("Software Engineer, Stripe Tax", "sde"),
        ("Data Scientist, Marketing", "data_science"),
        ("Software Engineer, Backend, Accounting", "backend"),
        # "AI" alone does not make a non-engineering role ML
        ("AI Success Manager (US East Customer Hours)", "customer_facing"),
        ("AI Deployment Strategist", "other"),
        # engineering that is not software
        ("Mechanical Engineering Intern (Summer 2027)", "other_eng"),
        ("FPGA Engineering Intern (Summer 2027)", "other_eng"),
        ("Content Research Intern- Summer 2027", "other_eng"),
        ("Robot Software Engineer Intern", "sde"),
        ("Machine Learning Intern, Chemistry", "ml"),
        # target families
        ("Software Engineer Intern AI/ML - Warsaw (2027)", "ml"),
        ("Software Engineering Intern, Backend", "backend"),
        ("Machine Learning Intern 2027 (Dublin)", "ml"),
        ("Data Science Intern (2027 Start)", "data_science"),
        ("PhD GenAI Research Scientist Intern", "genai"),
    ],
)
def test_named_cases(title, family):
    assert roles.classify(title) == family


def test_intern_india_degree_helpers():
    assert roles.is_intern("Machine Learning Intern/Co-op  (Winter 2027)")
    assert roles.is_intern("Software Engineer", "Intern")
    assert not roles.is_intern("Internal Audit Manager")
    assert roles.is_india("Bengaluru, Karnataka, India")
    assert roles.is_india("Remote - India")
    assert not roles.is_india("Indianapolis, IN")
    for city in ("Delhi", "NEW DELHI", "NCR", "Delhi-NCR", "gurgaon", "Gurugram", "Noida",
                 "Bangalore", "Bengaluru", "Mumbai", "Pune", "Hyderabad", "Chennai", "Kolkata",
                 "Ahmedabad", "Jaipur", "Chandigarh", "Kochi", "Cochin", "Bombay"):  # fmt: skip
        assert roles.is_india(city) and roles.is_india(f"{city.lower()} / Remote"), city
    assert not roles.is_india("Makati, NCR, Philippines")
    assert roles.is_remote_unspecified("Remote")
    assert not roles.is_remote_unspecified("Remote - India")
    assert roles.degree_only_title("PhD Machine Learning Engineer, Intern") == "PhD"
    assert roles.degree_only_title("Software Engineer, Intern") is None
