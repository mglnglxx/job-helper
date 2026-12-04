import dataclasses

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
from job_helper.domain.exclusion import Exclusion, find_exclusion
from job_helper.domain.job_offer import JobOffer, Modality, SalaryRange, Seniority

EXAMPLE_EXCLUSIONS = Exclusions(
    title_keywords=("Becario", "Comercial", "Preventa"),
    description_keywords=("guardias 24/7", "disponibilidad para viajar"),
    technologies=("COBOL", "SAP ABAP"),
    required_languages=("Alemán", "Neerlandés"),
    seniority=("Prácticas", "Sin experiencia", "Director"),
    companies=("Acme Outsourcing", "Ficticia Consulting"),
    sectors=("Apuestas y juegos de azar",),
    contract_types=("Media jornada", "Temporal", "Voluntario"),
)

TEXT_RULE_FIELDS = (
    "seniority",
    "companies",
    "sectors",
    "contract_types",
    "title_keywords",
    "technologies",
    "description_keywords",
)


def criteria(
    exclusions=EXAMPLE_EXCLUSIONS,
    accepted_languages=("Español", "Inglés", "Alemán"),
    locations=("Valencia", "España"),
):
    return Criteria(
        searches=Searches(
            titles=("Backend Developer", "Backend Engineer", "Python Developer"),
            locations=("España",),
            modality=(Modality.REMOTE, Modality.HYBRID),
        ),
        daily_limits=DailyLimits(
            max_searches=3, max_offers_opened=30, max_profiles_visited=3
        ),
        scoring=Scoring(
            fit_threshold=70,
            rubric=Rubric(
                stack_fit=30,
                seniority=15,
                modality_and_location=15,
                salary=15,
                company_trust=15,
                company_size=10,
            ),
        ),
        preferences=Preferences(
            locations=locations,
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
        exclusions=exclusions,
        rules=Rules(
            missing_salary_does_not_penalize=True,
            trust_signals=tuple(TrustSignal),
        ),
        accepted_languages=accepted_languages,
    )


# Remota y sin salario, para que solo las reglas de texto puedan descartarla.
def offer(**fields):
    defaults = {
        "linkedin_id": "4012345678",
        "title": "Backend Developer",
        "company": "Acme Software",
        "modality": Modality.REMOTE,
        "description": "Python, Django y PostgreSQL en un equipo de producto.",
        "url": "https://www.linkedin.com/jobs/view/4012345678/",
    }
    return JobOffer(**{**defaults, **fields})


@pytest.mark.parametrize(
    ("fields", "rule", "term"),
    [
        ({"seniority": "sin experiencia"}, "seniority", "Sin experiencia"),
        ({"company": "Ficticia Consulting S.L."}, "companies", "Ficticia Consulting"),
        (
            {"sector": "Apuestas y juegos de azar"},
            "sectors",
            "Apuestas y juegos de azar",
        ),
        ({"contract_type": "temporal"}, "contract_types", "Temporal"),
        ({"title": "Comercial técnico de software"}, "title_keywords", "Comercial"),
        ({"description": "Mantenimiento de COBOL."}, "technologies", "COBOL"),
        (
            {"description": "Se pide disponibilidad para viajar."},
            "description_keywords",
            "disponibilidad para viajar",
        ),
    ],
    ids=TEXT_RULE_FIELDS,
)
def test_text_rule_excludes(fields, rule, term):
    exclusion = find_exclusion(offer(**fields), criteria())

    assert exclusion == Exclusion(rule=rule, term=term)
    assert exclusion.rule.value == rule
    with pytest.raises(dataclasses.FrozenInstanceError):
        exclusion.term = "otro"


@pytest.mark.parametrize(
    "fields",
    [
        {"title": "Desarrollador COBOL"},
        {"description": "Migración de SAP ABAP a Python."},
    ],
    ids=["title", "description"],
)
def test_technology_in_title_or_description(fields):
    exclusion = find_exclusion(offer(**fields), criteria())

    assert exclusion is not None
    assert exclusion.rule == "technologies"


@pytest.mark.parametrize(
    ("fields", "rule", "term"),
    [
        ({"seniority": "PRACTICAS"}, "seniority", "Prácticas"),
        ({"title": "becario de backend"}, "title_keywords", "Becario"),
    ],
    ids=["seniority", "title"],
)
def test_ignores_case_and_accents(fields, rule, term):
    exclusion = find_exclusion(offer(**fields), criteria())

    assert exclusion == Exclusion(rule=rule, term=term)


@pytest.mark.parametrize(
    ("exclusion_field", "term", "fields", "excluded"),
    [
        (
            "title_keywords",
            "intern",
            {"title": "Internal Tools Backend Developer"},
            False,
        ),
        ("technologies", "PHP", {"description": "Tests con PHPUnit."}, False),
        (
            "technologies",
            ".NET",
            {"description": "Experiencia en .NET y SQL"},
            True,
        ),
    ],
    ids=["intern-internal", "PHP-PHPUnit", ".NET"],
)
def test_whole_word_match(exclusion_field, term, fields, excluded):
    exclusions = dataclasses.replace(EXAMPLE_EXCLUSIONS, **{exclusion_field: (term,)})

    exclusion = find_exclusion(offer(**fields), criteria(exclusions))

    if excluded:
        assert exclusion == Exclusion(rule=exclusion_field, term=term)
    else:
        assert exclusion is None


@pytest.mark.parametrize(
    ("term", "description"),
    [
        ("guardias 24/7", "Hay guardias    24/7 cada mes."),
        ("guardias 24/7", "Hay guardias\n24/7 cada mes."),
        ("guardias 24/7", "Hay guardias \t\n 24/7 cada mes."),
        ("guardias  24/7", "Hay guardias 24/7 cada mes."),
    ],
    ids=["spaces", "newline", "mixed", "spaces-in-term"],
)
def test_collapses_whitespace(term, description):
    exclusions = dataclasses.replace(EXAMPLE_EXCLUSIONS, description_keywords=(term,))

    exclusion = find_exclusion(offer(description=description), criteria(exclusions))

    assert exclusion == Exclusion(rule="description_keywords", term=term)


@pytest.mark.parametrize("blank", ["", " \t\n "], ids=["empty", "whitespace"])
def test_missing_fields_and_blank_terms_do_not_exclude(blank):
    exclusions = dataclasses.replace(
        EXAMPLE_EXCLUSIONS,
        **{
            field: (blank, *getattr(EXAMPLE_EXCLUSIONS, field))
            for field in TEXT_RULE_FIELDS
        },
    )
    bare_offer = offer()

    assert bare_offer.seniority is None
    assert bare_offer.sector is None
    assert bare_offer.contract_type is None
    assert find_exclusion(bare_offer, criteria(exclusions)) is None


def test_matching_offer_passes():
    passing_offer = offer(
        title="Backend Engineer",
        company="Acme Software",
        description="APIs en Python y PostgreSQL con despliegue continuo.",
        location="Valencia",
        salary=SalaryRange(min_eur_year=40000, max_eur_year=50000),
        seniority="Intermedio",
        contract_type="Jornada completa",
        sector="Desarrollo de software",
    )

    assert find_exclusion(passing_offer, criteria()) is None


@pytest.mark.parametrize(
    "description",
    ["Se requiere alemán fluido.", "Fluent German is a must."],
    ids=["aleman", "German"],
)
def test_unaccepted_language_excludes(description):
    exclusion = find_exclusion(
        offer(description=description),
        criteria(accepted_languages=("Español", "Inglés")),
    )

    assert exclusion == Exclusion(rule="language", term="aleman")


@pytest.mark.parametrize(
    ("accepted_languages", "description"),
    [
        (("Español", "Inglés", "Alemán"), "Se requiere alemán fluido."),
        (("Español", "Inglés", "Alemán"), "Fluent German and English."),
        (("Español", "Inglés"), "Oficina central en Germany."),
    ],
    ids=["accepted-aleman", "accepted-German", "Germany"],
)
def test_accepted_or_partial_language_passes(accepted_languages, description):
    exclusion = find_exclusion(
        offer(description=description),
        criteria(accepted_languages=accepted_languages),
    )

    assert exclusion is None


def test_required_languages_do_not_exclude():
    exclusions = dataclasses.replace(EXAMPLE_EXCLUSIONS, required_languages=("Alemán",))

    exclusion = find_exclusion(
        offer(description="Se requiere alemán"),
        criteria(exclusions, accepted_languages=("Español", "Inglés", "Alemán")),
    )

    assert exclusion is None


@pytest.mark.parametrize(
    ("modality", "location", "excluded"),
    [
        (Modality.ON_SITE, "Valencia", False),
        (Modality.HYBRID, "Valencia", False),
        (Modality.ON_SITE, "Madrid", True),
        (Modality.HYBRID, "Madrid", True),
        (Modality.REMOTE, "Madrid", False),
        (Modality.UNKNOWN, "Madrid", False),
        (Modality.HYBRID, None, False),
    ],
    ids=[
        "on_site-Valencia",
        "hybrid-Valencia",
        "on_site-Madrid",
        "hybrid-Madrid",
        "remote-Madrid",
        "unknown-Madrid",
        "hybrid-no-location",
    ],
)
def test_modality_and_location(modality, location, excluded):
    exclusion = find_exclusion(
        offer(modality=modality, location=location),
        criteria(locations=("Valencia",)),
    )

    if excluded:
        assert exclusion == Exclusion(rule="modality", term=None)
    else:
        assert exclusion is None


@pytest.mark.parametrize(
    "location", ["   ", "\t", "\n"], ids=["spaces", "tab", "newline"]
)
@pytest.mark.parametrize(
    "modality", [Modality.ON_SITE, Modality.HYBRID], ids=["on_site", "hybrid"]
)
def test_blank_location_counts_as_missing(modality, location):
    exclusion = find_exclusion(
        offer(modality=modality, location=location),
        criteria(locations=("Valencia",)),
    )

    assert exclusion is None


@pytest.mark.parametrize(
    ("modality", "location", "excluded"),
    [
        (Modality.ON_SITE, "Valencia", True),
        (Modality.HYBRID, "Madrid", True),
        (Modality.REMOTE, "Madrid", False),
        (Modality.ON_SITE, None, False),
    ],
    ids=["on_site-Valencia", "hybrid-Madrid", "remote-Madrid", "on_site-no-location"],
)
def test_empty_preferred_locations(modality, location, excluded):
    exclusion = find_exclusion(
        offer(modality=modality, location=location),
        criteria(locations=()),
    )

    if excluded:
        assert exclusion == Exclusion(rule="modality", term=None)
    else:
        assert exclusion is None


@pytest.mark.parametrize(
    ("salary", "excluded"),
    [
        (SalaryRange(min_eur_year=30000, max_eur_year=37999), True),
        (SalaryRange(min_eur_year=30000, max_eur_year=38000), False),
        (SalaryRange(min_eur_year=40000, max_eur_year=50000), False),
        (None, False),
    ],
    ids=["37999", "38000", "50000", "no-salary"],
)
def test_salary_rule(salary, excluded):
    salary_criteria = criteria()
    assert salary_criteria.preferences.salary_min_eur_year == 38000

    exclusion = find_exclusion(offer(salary=salary), salary_criteria)

    if excluded:
        assert exclusion == Exclusion(rule="salary", term=None)
    else:
        assert exclusion is None


def test_rule_order():
    low_salary = SalaryRange(min_eur_year=25000, max_eur_year=30000)
    title = "Becario backend"

    assert find_exclusion(offer(title=title), criteria()) == Exclusion(
        rule="title_keywords", term="Becario"
    )
    assert find_exclusion(offer(title=title, salary=low_salary), criteria()) == (
        Exclusion(rule="salary", term=None)
    )
