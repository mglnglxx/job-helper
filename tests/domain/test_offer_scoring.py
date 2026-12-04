import dataclasses
from datetime import date
from fractions import Fraction

import pytest

from job_helper.domain.criteria import (
    CompanyTrust,
    Criteria,
    DailyLimits,
    Exclusions,
    Preferences,
    Rubric,
    Rules,
    Scoring,
    Searches,
    TrustSignal,
)
from job_helper.domain.job_offer import JobOffer, Modality, SalaryRange, Seniority
from job_helper.domain.offer_scoring import (
    OfferScore,
    company_size_score,
    company_trust_score,
    modality_and_location_score,
    offer_seniorities,
    round_half_up,
    salary_score,
    score_offer,
    seniority_score,
    stack_fit_score,
    total_score,
)
from job_helper.domain.profile_terms import StackTerms

TODAY = date(2026, 12, 4)
ALL_SIGNALS = tuple(TrustSignal)
DEFAULT_RUBRIC = Rubric(30, 15, 15, 15, 15, 10)


def make_criteria(
    *,
    modality=(Modality.REMOTE, Modality.HYBRID),
    locations=("Valencia",),
    company_size=("51-200", "10001+"),
    trust_signals=ALL_SIGNALS,
    missing_salary_does_not_penalize=True,
    accepts_staffing_agencies=False,
    accepts_reposts=False,
    desired_seniority=Seniority.MID,
    rubric=DEFAULT_RUBRIC,
):
    return Criteria(
        searches=Searches(
            titles=("Backend",), locations=("España",), modality=(Modality.REMOTE,)
        ),
        daily_limits=DailyLimits(3, 30, 3),
        scoring=Scoring(fit_threshold=70, rubric=rubric),
        preferences=Preferences(
            locations=locations,
            salary_min_eur_year=38000,
            salary_desired_eur_year=48000,
            modality=modality,
            company_size=company_size,
            company_trust=CompanyTrust(
                requires_verified_page=True,
                min_employees=50,
                min_company_age_years=3,
                accepts_staffing_agencies=accepts_staffing_agencies,
                accepts_reposts=accepts_reposts,
            ),
            desired_seniority=desired_seniority,
        ),
        exclusions=Exclusions((), (), (), (), (), (), (), ()),
        rules=Rules(
            missing_salary_does_not_penalize=missing_salary_does_not_penalize,
            trust_signals=trust_signals,
        ),
        accepted_languages=("Español",),
    )


def make_offer(**overrides):
    base = {
        "linkedin_id": "1",
        "title": "Backend Engineer",
        "company": "Acme",
        "modality": Modality.REMOTE,
        "description": "",
        "url": "https://example.test/1",
    }
    base.update(overrides)
    return JobOffer(**base)


def test_round_half_up_rounds_halves_up():
    assert round_half_up(Fraction(1, 2)) == 1
    assert round_half_up(Fraction(3, 2)) == 2
    assert round_half_up(Fraction(49, 100)) == 0
    assert round_half_up(Fraction(0)) == 0


# Escenario 1

TERMS = StackTerms(mastered=("Python", "FastAPI"), learning=("Go",))


def test_stack_fit_weights_mastered_and_learning():
    offer = make_offer(description="Buscamos Python y Go.")
    assert stack_fit_score(offer, TERMS) == 63


def test_stack_fit_all_terms_is_100_and_none_is_0():
    all_terms = make_offer(description="Python, FastAPI y Go")
    assert stack_fit_score(all_terms, TERMS) == 100
    assert stack_fit_score(make_offer(description="Java"), TERMS) == 0


def test_stack_fit_without_terms_is_0():
    offer = make_offer(description="Python")
    assert stack_fit_score(offer, StackTerms((), ())) == 0


def test_stack_fit_does_not_match_inside_other_word():
    terms = StackTerms(mastered=("PHP",), learning=())
    assert stack_fit_score(make_offer(description="Usamos PHPUnit"), terms) == 0
    assert stack_fit_score(make_offer(description="Usamos PHP"), terms) == 100


def test_stack_fit_ignores_case_and_reads_title():
    offer = make_offer(title="PYTHON developer", description="")
    assert stack_fit_score(offer, TERMS) == 37


# Escenario 3


@pytest.mark.parametrize(
    ("level", "expected"), [("Mid-level", 100), (None, 50), ("Senior", 0)]
)
def test_seniority_from_offer_field(level, expected):
    assert seniority_score(make_offer(seniority=level), Seniority.MID) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [("Mid Backend Engineer", 100), ("Backend Engineer", 50), ("Senior Dev", 0)],
)
def test_seniority_from_title_when_field_missing(title, expected):
    assert seniority_score(make_offer(title=title), Seniority.MID) == expected


def test_seniority_sr_abbreviation_is_senior():
    offer = make_offer(title="Sr. Backend Engineer")
    assert offer_seniorities(offer) == {Seniority.SENIOR}
    assert seniority_score(offer, Seniority.MID) == 0
    assert seniority_score(offer, Seniority.SENIOR) == 100


def test_seniority_text_naming_mid_and_senior_gives_100_for_mid():
    offer = make_offer(seniority="Mid-Senior level")
    assert offer_seniorities(offer) == {Seniority.MID, Seniority.SENIOR}
    assert seniority_score(offer, Seniority.MID) == 100


def test_seniority_field_without_level_falls_back_to_title():
    offer = make_offer(seniority="Algo raro", title="Junior Dev")
    assert offer_seniorities(offer) == {Seniority.JUNIOR}


def test_seniority_field_wins_over_title():
    offer = make_offer(seniority="Senior", title="Junior Dev")
    assert offer_seniorities(offer) == {Seniority.SENIOR}


# Escenario 4


@pytest.mark.parametrize(
    ("modality", "location", "expected"),
    [
        (Modality.REMOTE, "Valencia, España", 100),
        (Modality.HYBRID, "Valencia", 100),
        (Modality.UNKNOWN, "Valencia", 75),
        (Modality.ON_SITE, "Valencia", 50),
        (Modality.REMOTE, "Madrid", 50),
        (Modality.REMOTE, None, 50),
        (Modality.UNKNOWN, "Madrid", 25),
        (Modality.UNKNOWN, None, 25),
        (Modality.ON_SITE, "Madrid", 0),
        (Modality.ON_SITE, None, 0),
    ],
)
def test_modality_and_location_combinations(modality, location, expected):
    offer = make_offer(modality=modality, location=location)
    assert modality_and_location_score(offer, make_criteria()) == expected


# Escenario 5

SALARY_CRITERIA = make_criteria()


@pytest.mark.parametrize(("flag", "expected"), [(True, 100), (False, 0)])
def test_salary_missing_depends_on_rule(flag, expected):
    criteria = make_criteria(missing_salary_does_not_penalize=flag)
    assert salary_score(make_offer(), criteria) == expected


@pytest.mark.parametrize(
    ("maximum", "expected"),
    [
        (30000, 0),
        (37999, 0),
        (38000, 0),
        (43000, 50),
        (43050, 51),
        (47999, 100),
        (48000, 100),
        (60000, 100),
    ],
)
def test_salary_by_maximum(maximum, expected):
    offer = make_offer(salary=SalaryRange(min_eur_year=30000, max_eur_year=maximum))
    assert salary_score(offer, SALARY_CRITERIA) == expected


def test_salary_uses_maximum_not_minimum():
    offer = make_offer(salary=SalaryRange(min_eur_year=20000, max_eur_year=60000))
    assert salary_score(offer, SALARY_CRITERIA) == 100


def test_salary_minimum_equal_to_desired_does_not_divide_by_zero():
    criteria = make_criteria()
    preferences = dataclasses.replace(
        criteria.preferences,
        salary_min_eur_year=40000,
        salary_desired_eur_year=40000,
    )
    criteria = dataclasses.replace(criteria, preferences=preferences)
    below = make_offer(salary=SalaryRange(30000, 39999))
    at = make_offer(salary=SalaryRange(30000, 40000))
    assert salary_score(below, criteria) == 0
    assert salary_score(at, criteria) == 100


# Escenario 6

FULL_TRUST = {
    "verified_page": True,
    "employee_range": (51, 200),
    "founded_year": 2015,
}


def test_company_trust_all_signals_met():
    offer = make_offer(**FULL_TRUST)
    assert company_trust_score(offer, make_criteria(), TODAY) == 100


def test_company_trust_partial_fraction_rounded():
    offer = make_offer(**FULL_TRUST, staffing_agency_or_consultancy=True, repost=True)
    assert company_trust_score(offer, make_criteria(), TODAY) == 60
    one_met = make_offer(staffing_agency_or_consultancy=True, repost=True)
    one = company_trust_score(
        one_met,
        make_criteria(trust_signals=(TrustSignal.VERIFIED_PAGE, TrustSignal.REPOST)),
        TODAY,
    )
    assert one == 0
    third = company_trust_score(
        make_offer(verified_page=True),
        make_criteria(
            trust_signals=(
                TrustSignal.VERIFIED_PAGE,
                TrustSignal.EMPLOYEE_COUNT,
                TrustSignal.COMPANY_AGE,
            )
        ),
        TODAY,
    )
    assert third == 33


def test_company_trust_missing_size_and_founding_do_not_count():
    offer = make_offer(verified_page=True)
    assert company_trust_score(offer, make_criteria(), TODAY) == 60


def test_company_trust_empty_signals_is_0():
    offer = make_offer(**FULL_TRUST)
    assert company_trust_score(offer, make_criteria(trust_signals=()), TODAY) == 0


def test_company_trust_accepting_agencies_and_reposts_meets_those_signals():
    offer = make_offer(**FULL_TRUST, staffing_agency_or_consultancy=True, repost=True)
    criteria = make_criteria(accepts_staffing_agencies=True, accepts_reposts=True)
    assert company_trust_score(offer, criteria, TODAY) == 100


def test_company_trust_thresholds():
    criteria = make_criteria(
        trust_signals=(TrustSignal.EMPLOYEE_COUNT, TrustSignal.COMPANY_AGE)
    )
    small_young = make_offer(employee_range=(10, 49), founded_year=2025)
    edge = make_offer(employee_range=(50, 100), founded_year=2023)
    assert company_trust_score(small_young, criteria, TODAY) == 0
    assert company_trust_score(edge, criteria, TODAY) == 100


def test_company_trust_unverified_page_fails_signal():
    criteria = make_criteria(trust_signals=(TrustSignal.VERIFIED_PAGE,))
    assert company_trust_score(make_offer(), criteria, TODAY) == 0


# Escenario 7


@pytest.mark.parametrize(
    ("employees", "expected"),
    [
        ((51, 200), 100),
        ((150, 150), 100),
        ((10001, 10001), 100),
        ((201, 500), 0),
        ((50, 200), 0),
        (None, 0),
    ],
)
def test_company_size_ranges(employees, expected):
    offer = make_offer(employee_range=employees)
    assert company_size_score(offer, make_criteria()) == expected


def test_company_size_unparseable_preference_never_matches():
    criteria = make_criteria(company_size=("grande", "51 a 200", ""))
    assert company_size_score(make_offer(employee_range=(51, 200)), criteria) == 0


def test_company_size_without_preferences_is_0():
    criteria = make_criteria(company_size=())
    assert company_size_score(make_offer(employee_range=(51, 200)), criteria) == 0


def test_company_size_thousands_separators():
    criteria = make_criteria(company_size=("1,001-5,000",))
    assert company_size_score(make_offer(employee_range=(1001, 5000)), criteria) == 100


# Escenario 8

RUBRIC = Rubric(30, 15, 15, 15, 15, 10)


def total(**scores):
    values = {
        "stack_fit": 0,
        "seniority": 0,
        "modality_and_location": 0,
        "salary": 0,
        "company_trust": 0,
        "company_size": 0,
    }
    values.update(scores)
    return total_score(**values, rubric=RUBRIC)


def test_total_weighted_sum():
    assert (
        total(
            stack_fit=100,
            seniority=100,
            modality_and_location=100,
            salary=100,
            company_trust=100,
            company_size=100,
        )
        == 100
    )
    assert total() == 0


def test_total_rounds_half_up():
    # 15 * 1 = 15 -> 0,15 -> 0; 10 * 5 = 50 -> 0,5 -> 1
    assert total(company_size=5) == 1
    assert total(seniority=1) == 0
    # 30 * 5 = 150 -> 1,5 -> 2
    assert total(stack_fit=5) == 2
    # 15 * 3 = 45 -> 0,45 -> 0 ; 15 * 3 + 10 * 1 = 55 -> 1
    assert total(seniority=3, company_size=1) == 1


def test_score_offer_combines_subscores():
    offer = make_offer(
        description="Python y Go",
        seniority="Mid",
        location="Valencia",
        salary=SalaryRange(40000, 50000),
        **FULL_TRUST,
    )
    result = score_offer(offer, make_criteria(), TERMS, TODAY)
    assert result == OfferScore(
        stack_fit=63,
        seniority=100,
        modality_and_location=100,
        salary=100,
        company_trust=100,
        company_size=100,
        total=89,
    )


def test_score_offer_is_deterministic():
    offer = make_offer(description="Python", location="Valencia", **FULL_TRUST)
    first = score_offer(offer, make_criteria(), TERMS, TODAY)
    second = score_offer(offer, make_criteria(), TERMS, TODAY)
    assert first == second


def test_score_offer_subscores_are_integers_between_0_and_100():
    offer = make_offer(
        description="Python", location="Valencia", salary=SalaryRange(1, 43050)
    )
    result = score_offer(offer, make_criteria(), TERMS, TODAY)
    for value in dataclasses.astuple(result):
        assert isinstance(value, int)
        assert 0 <= value <= 100
