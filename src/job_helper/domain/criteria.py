from dataclasses import dataclass
from enum import StrEnum

from job_helper.domain.errors import fail
from job_helper.domain.job_offer import Modality, Seniority
from job_helper.domain.languages import resolve_language


@dataclass(frozen=True, slots=True)
class Searches:
    titles: tuple[str, ...]
    locations: tuple[str, ...]
    modality: tuple[Modality, ...]


@dataclass(frozen=True, slots=True)
class DailyLimits:
    max_searches: int
    max_offers_opened: int
    max_profiles_visited: int


@dataclass(frozen=True, slots=True)
class Rubric:
    stack_fit: int
    seniority: int
    modality_and_location: int
    salary: int
    company_trust: int
    company_size: int

    def __post_init__(self) -> None:
        weights = (
            self.stack_fit,
            self.seniority,
            self.modality_and_location,
            self.salary,
            self.company_trust,
            self.company_size,
        )
        if sum(weights) != 100:
            fail("scoring.rubric", "sum")


@dataclass(frozen=True, slots=True)
class Scoring:
    fit_threshold: int
    rubric: Rubric


@dataclass(frozen=True, slots=True)
class CompanyTrust:
    requires_verified_page: bool
    min_employees: int
    min_company_age_years: int
    accepts_staffing_agencies: bool
    accepts_reposts: bool


@dataclass(frozen=True, slots=True)
class Preferences:
    locations: tuple[str, ...]
    salary_min_eur_year: int
    salary_desired_eur_year: int
    modality: tuple[Modality, ...]
    company_size: tuple[str, ...]
    company_trust: CompanyTrust
    desired_seniority: Seniority


@dataclass(frozen=True, slots=True)
class Exclusions:
    title_keywords: tuple[str, ...]
    description_keywords: tuple[str, ...]
    technologies: tuple[str, ...]
    # Solo mantiene la forma de la plantilla: los idiomas que descartan son los
    # que no están en Criteria.accepted_languages.
    required_languages: tuple[str, ...]
    seniority: tuple[str, ...]
    companies: tuple[str, ...]
    sectors: tuple[str, ...]
    contract_types: tuple[str, ...]


class TrustSignal(StrEnum):
    VERIFIED_PAGE = "verified_page"
    EMPLOYEE_COUNT = "employee_count"
    COMPANY_AGE = "company_age"
    STAFFING_AGENCY_OR_CONSULTANCY = "staffing_agency_or_consultancy"
    REPOST = "repost"


@dataclass(frozen=True, slots=True)
class Rules:
    missing_salary_does_not_penalize: bool
    trust_signals: tuple[TrustSignal, ...]


@dataclass(frozen=True, slots=True)
class Criteria:
    searches: Searches
    daily_limits: DailyLimits
    scoring: Scoring
    preferences: Preferences
    exclusions: Exclusions
    rules: Rules
    accepted_languages: tuple[str, ...]

    def __post_init__(self) -> None:
        if any(resolve_language(name) is None for name in self.accepted_languages):
            fail("criteria.accepted_languages", "unknown")
