import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / "profile.example.md"
CRITERIA = ROOT / "criteria.example.yaml"

PROFILE_HEADINGS = [
    "## Resumen",
    "## Experiencia",
    "## Stack",
    "### Lo que domino",
    "### Lo que estoy aprendiendo",
    "## Idiomas",
    "## Qué busco",
    "## Qué no quiero",
    "## Ofertas ideales",
    "## Ofertas que descartaría",
]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
URL = re.compile(r"https?://|www\.|\b[\w-]+\.(com|es|org|net|io|dev)\b", re.IGNORECASE)

TEXT_LIST = "lista de texto"
EMPTY_LIST = "lista vacía"
SECTION_KEYS = {
    "searches": {"titles": TEXT_LIST, "locations": TEXT_LIST, "modality": TEXT_LIST},
    "daily_limits": {
        "max_searches": int,
        "max_offers_opened": int,
        "max_profiles_visited": int,
    },
    "scoring": {"fit_threshold": int, "rubric": dict},
    "scoring.rubric": {
        "stack_fit": int,
        "seniority": int,
        "modality_and_location": int,
        "salary": int,
        "company_trust": int,
        "company_size": int,
    },
    "preferences": {
        "locations": TEXT_LIST,
        "salary_min_eur_year": int,
        "salary_desired_eur_year": int,
        "modality": TEXT_LIST,
        "company_size": TEXT_LIST,
        "company_trust": dict,
        "desired_seniority": str,
    },
    "preferences.company_trust": {
        "requires_verified_page": bool,
        "min_employees": int,
        "min_company_age_years": int,
        "accepts_staffing_agencies": bool,
        "accepts_reposts": bool,
    },
    "exclusions": {
        "title_keywords": TEXT_LIST,
        "description_keywords": TEXT_LIST,
        "technologies": TEXT_LIST,
        "required_languages": EMPTY_LIST,
        "seniority": TEXT_LIST,
        "companies": TEXT_LIST,
        "sectors": TEXT_LIST,
        "contract_types": TEXT_LIST,
    },
    "rules": {"missing_salary_does_not_penalize": bool, "trust_signals": TEXT_LIST},
}
SECTIONS = {"searches", "daily_limits", "scoring", "preferences", "exclusions", "rules"}
ROOT_KEYS = SECTIONS | {"accepted_languages"}
MODALITIES = {"remote", "hybrid", "on_site"}
COMPANY_SIZES = {
    "1-10",
    "11-50",
    "51-200",
    "201-500",
    "501-1000",
    "1001-5000",
    "5001-10000",
    "10001+",
}
RUBRIC = {
    "stack_fit": 30,
    "seniority": 15,
    "modality_and_location": 15,
    "salary": 15,
    "company_trust": 15,
    "company_size": 10,
}
TRUST_SIGNALS = [
    "verified_page",
    "employee_count",
    "company_age",
    "staffing_agency_or_consultancy",
    "repost",
]
SNAKE_CASE = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)*")
KEY_LINE = re.compile(r"(\s*)[^\s#-][^:]*:(\s|$)")
OFFER_AGE = re.compile(r"age|posted|date|day|hour|time|recent|since|old", re.IGNORECASE)


def load_criteria():
    return yaml.safe_load(CRITERIA.read_text())


def section(criteria, path):
    for part in path.split("."):
        criteria = criteria[part]
    return criteria


def keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from keys(item)


def has_kind(value, kind):
    if kind is TEXT_LIST:
        return (
            isinstance(value, list)
            and bool(value)
            and all(isinstance(item, str) and item.strip() for item in value)
        )
    if kind is EMPTY_LIST:
        return value == []
    return type(value) is kind


def test_profile_example_sections():
    lines = PROFILE.read_text().splitlines()
    headings = [line.rstrip() for line in lines if line.startswith("#")]
    assert headings == PROFILE_HEADINGS


def test_profile_example_has_no_contact_data():
    text = PROFILE.read_text()
    assert not EMAIL.search(text)
    assert not URL.search(text)


def test_criteria_example_is_valid_yaml():
    criteria = load_criteria()
    assert isinstance(criteria, dict)
    assert set(criteria) == ROOT_KEYS


@pytest.mark.parametrize("path", SECTION_KEYS)
def test_criteria_example_section_keys(path):
    node = section(load_criteria(), path)
    expected = SECTION_KEYS[path]
    assert set(node) == set(expected)
    for key, kind in expected.items():
        assert has_kind(node[key], kind), f"{path}.{key}"


def test_preferences_values():
    preferences = load_criteria()["preferences"]
    assert set(preferences["modality"]) <= MODALITIES
    assert set(preferences["company_size"]) <= COMPANY_SIZES
    assert preferences["desired_seniority"] == "mid"
    salary_min = preferences["salary_min_eur_year"]
    assert 0 < salary_min <= preferences["salary_desired_eur_year"]
    trust = preferences["company_trust"]
    assert trust["min_employees"] >= 0
    assert trust["min_company_age_years"] >= 0


def test_searches_modality():
    modality = load_criteria()["searches"]["modality"]
    assert modality == ["remote"]
    assert set(modality) <= MODALITIES


def test_accepted_languages():
    languages = load_criteria()["accepted_languages"]
    assert has_kind(languages, TEXT_LIST)
    assert languages == ["Español", "Inglés"]


def test_criteria_example_keys_are_snake_case():
    for key in keys(load_criteria()):
        assert isinstance(key, str) and SNAKE_CASE.fullmatch(key), key


def test_criteria_example_keys_have_comments():
    lines = CRITERIA.read_text().splitlines()
    key_lines = [i for i, line in enumerate(lines) if KEY_LINE.match(line)]
    assert len(key_lines) == len(list(keys(load_criteria())))
    for i in key_lines:
        indent = re.escape(KEY_LINE.match(lines[i]).group(1))
        above = lines[i - 1] if i else ""
        assert re.fullmatch(rf"{indent}#\s*\S.*", above), lines[i]


def test_rubric_weights_sum_100():
    rubric = load_criteria()["scoring"]["rubric"]
    assert rubric == RUBRIC
    assert sum(rubric.values()) == 100


def test_fit_threshold():
    threshold = load_criteria()["scoring"]["fit_threshold"]
    assert type(threshold) is int and threshold == 70


def test_daily_limits_are_positive():
    limits = load_criteria()["daily_limits"]
    assert limits == {
        "max_searches": 3,
        "max_offers_opened": 30,
        "max_profiles_visited": 3,
    }
    assert all(type(value) is int and value > 0 for value in limits.values())


def test_criteria_example_has_no_offer_age():
    searches = load_criteria()["searches"]
    assert not [key for key in keys(searches) if OFFER_AGE.search(key)]


def test_rules():
    rules = load_criteria()["rules"]
    assert rules["missing_salary_does_not_penalize"] is True
    assert sorted(rules["trust_signals"]) == sorted(TRUST_SIGNALS)
