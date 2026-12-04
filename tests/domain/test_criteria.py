import dataclasses
import re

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
from job_helper.domain.job_offer import Modality, Seniority
from job_helper.shared.errors import DomainError, ErrorKind

EXAMPLE_RUBRIC = {
    "stack_fit": 30,
    "seniority": 15,
    "modality_and_location": 15,
    "salary": 15,
    "company_trust": 15,
    "company_size": 10,
}


def criteria(rubric=None, accepted_languages=("Español", "Inglés", "Alemán")):
    return Criteria(
        searches=Searches(
            titles=("Backend Developer", "Backend Engineer", "Python Developer"),
            locations=("España",),
            modality=(Modality.REMOTE, Modality.HYBRID),
        ),
        daily_limits=DailyLimits(
            max_searches=3, max_offers_opened=30, max_profiles_visited=3
        ),
        scoring=Scoring(fit_threshold=70, rubric=Rubric(**(rubric or EXAMPLE_RUBRIC))),
        preferences=Preferences(
            locations=("Valencia", "España"),
            salary_min_eur_year=38000,
            salary_desired_eur_year=48000,
            modality=(Modality.REMOTE, Modality.HYBRID),
            company_size=("51-200", "201-500"),
            company_trust=CompanyTrust(
                requires_verified_page=True,
                min_employees=20,
                min_company_age_years=2,
                accepts_staffing_agencies=False,
                accepts_reposts=False,
            ),
            desired_seniority=Seniority.MID,
        ),
        exclusions=Exclusions(
            title_keywords=("Becario", "Comercial", "Preventa"),
            description_keywords=("guardias 24/7", "disponibilidad para viajar"),
            technologies=("COBOL", "SAP ABAP"),
            required_languages=("Alemán", "Neerlandés"),
            seniority=("Prácticas", "Sin experiencia", "Director"),
            companies=("Acme Outsourcing", "Ficticia Consulting"),
            sectors=("Apuestas y juegos de azar",),
            contract_types=("Media jornada", "Temporal", "Voluntario"),
        ),
        rules=Rules(
            missing_salary_does_not_penalize=True,
            trust_signals=tuple(TrustSignal),
        ),
        accepted_languages=accepted_languages,
    )


def sections(value):
    yield value
    for field in dataclasses.fields(value):
        child = getattr(value, field.name)
        if dataclasses.is_dataclass(child):
            yield from sections(child)


def test_valid_criteria_are_immutable():
    created = criteria()

    assert [f.name for f in dataclasses.fields(Criteria)] == [
        "searches",
        "daily_limits",
        "scoring",
        "preferences",
        "exclusions",
        "rules",
        "accepted_languages",
    ]
    assert created.daily_limits.max_searches == 3
    assert created.searches.modality == (Modality.REMOTE, Modality.HYBRID)
    assert created.accepted_languages == ("Español", "Inglés", "Alemán")
    assert [signal.value for signal in created.rules.trust_signals] == [
        "verified_page",
        "employee_count",
        "company_age",
        "staffing_agency_or_consultancy",
        "repost",
    ]

    tuple_fields = set()
    for section in sections(created):
        for field in dataclasses.fields(section):
            value = getattr(section, field.name)
            assert not isinstance(value, (list, set, dict)), field.name
            if isinstance(value, tuple):
                tuple_fields.add(f"{type(section).__name__}.{field.name}")
            with pytest.raises(dataclasses.FrozenInstanceError):
                setattr(section, field.name, value)
    assert tuple_fields == {
        "Searches.titles",
        "Searches.locations",
        "Searches.modality",
        "Preferences.locations",
        "Preferences.modality",
        "Preferences.company_size",
        "Exclusions.title_keywords",
        "Exclusions.description_keywords",
        "Exclusions.technologies",
        "Exclusions.required_languages",
        "Exclusions.seniority",
        "Exclusions.companies",
        "Exclusions.sectors",
        "Exclusions.contract_types",
        "Rules.trust_signals",
        "Criteria.accepted_languages",
    }


@pytest.mark.parametrize(
    "rubric",
    [
        {**EXAMPLE_RUBRIC, "stack_fit": 29},
        {**EXAMPLE_RUBRIC, "company_size": 11},
    ],
    ids=["99", "101"],
)
def test_rubric_not_100_fails(rubric):
    with pytest.raises(DomainError) as raised:
        criteria(rubric=rubric)

    error = raised.value
    assert error.kind is ErrorKind.VALIDATION
    assert error.code == "scoring.rubric.sum"
    numbers_in_message = set(re.findall(r"\d+", error.message))
    assert str(sum(rubric.values())) not in numbers_in_message
    for weight in rubric.values():
        assert str(weight) not in numbers_in_message


def test_unknown_accepted_language_fails():
    with pytest.raises(DomainError) as raised:
        criteria(accepted_languages=("Español", "Klingon"))

    error = raised.value
    assert error.kind is ErrorKind.VALIDATION
    assert error.code == "criteria.accepted_languages.unknown"
    assert "klingon" not in error.message.casefold()
