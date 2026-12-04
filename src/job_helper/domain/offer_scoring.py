import math
import re
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from job_helper.domain.criteria import Criteria, Rubric, TrustSignal
from job_helper.domain.job_offer import JobOffer, Modality, Seniority
from job_helper.domain.profile_terms import StackTerms
from job_helper.domain.text_matching import contains_term

MASTERED_WEIGHT = 10
LEARNING_WEIGHT = 7

_SENIORITY_WORDS = (
    (Seniority.JUNIOR, ("junior", "jr", "júnior")),
    (Seniority.MID, ("mid",)),
    (Seniority.SENIOR, ("senior", "sr", "sénior")),
)
_SIZE_RANGE = re.compile(r"(\d[\d.,]*)(?:-(\d[\d.,]*)|(\+))")


@dataclass(frozen=True, slots=True)
class OfferScore:
    stack_fit: int
    seniority: int
    modality_and_location: int
    salary: int
    company_trust: int
    company_size: int
    total: int


def round_half_up(value: Fraction) -> int:
    return math.floor(value + Fraction(1, 2))


def stack_fit_score(offer: JobOffer, stack_terms: StackTerms) -> int:
    text = f"{offer.title} {offer.description}"
    weighted = [(term, MASTERED_WEIGHT) for term in stack_terms.mastered]
    weighted += [(term, LEARNING_WEIGHT) for term in stack_terms.learning]
    total = sum(weight for _, weight in weighted)
    if total == 0:
        return 0
    found = sum(weight for term, weight in weighted if contains_term(text, term))
    return round_half_up(Fraction(100 * found, total))


def _named_seniorities(text: str) -> frozenset[Seniority]:
    return frozenset(
        level
        for level, words in _SENIORITY_WORDS
        if any(contains_term(text, word) for word in words)
    )


def offer_seniorities(offer: JobOffer) -> frozenset[Seniority]:
    if offer.seniority is not None:
        named = _named_seniorities(offer.seniority)
        if named:
            return named
    return _named_seniorities(offer.title)


def seniority_score(offer: JobOffer, desired: Seniority) -> int:
    named = offer_seniorities(offer)
    if not named:
        return 50
    return 100 if desired in named else 0


def modality_and_location_score(offer: JobOffer, criteria: Criteria) -> int:
    preferences = criteria.preferences
    if offer.modality in preferences.modality:
        modality = 100
    elif offer.modality is Modality.UNKNOWN:
        modality = 50
    else:
        modality = 0
    location = offer.location
    located = location is not None and any(
        contains_term(location, wanted) for wanted in preferences.locations
    )
    return round_half_up(Fraction(modality + (100 if located else 0), 2))


def salary_score(offer: JobOffer, criteria: Criteria) -> int:
    if offer.salary is None:
        return 100 if criteria.rules.missing_salary_does_not_penalize else 0
    maximum = offer.salary.max_eur_year
    minimum = criteria.preferences.salary_min_eur_year
    desired = criteria.preferences.salary_desired_eur_year
    if maximum < minimum:
        return 0
    if maximum >= desired:
        return 100
    return round_half_up(Fraction(100 * (maximum - minimum), desired - minimum))


def _signal_met(
    signal: TrustSignal, offer: JobOffer, criteria: Criteria, today: date
) -> bool:
    trust = criteria.preferences.company_trust
    match signal:
        case TrustSignal.VERIFIED_PAGE:
            return offer.verified_page or not trust.requires_verified_page
        case TrustSignal.EMPLOYEE_COUNT:
            return (
                offer.employee_range is not None
                and offer.employee_range[0] >= trust.min_employees
            )
        case TrustSignal.COMPANY_AGE:
            return (
                offer.founded_year is not None
                and today.year - offer.founded_year >= trust.min_company_age_years
            )
        case TrustSignal.STAFFING_AGENCY_OR_CONSULTANCY:
            return (
                not offer.staffing_agency_or_consultancy
                or trust.accepts_staffing_agencies
            )
        case TrustSignal.REPOST:
            return not offer.repost or trust.accepts_reposts


def company_trust_score(offer: JobOffer, criteria: Criteria, today: date) -> int:
    signals = criteria.rules.trust_signals
    if not signals:
        return 0
    met = sum(1 for signal in signals if _signal_met(signal, offer, criteria, today))
    return round_half_up(Fraction(100 * met, len(signals)))


def _parse_count(text: str) -> int:
    return int(text.replace(",", "").replace(".", ""))


def _preferred_range(text: str) -> tuple[int, int | None] | None:
    match = _SIZE_RANGE.fullmatch(text.strip())
    if match is None:
        return None
    minimum = _parse_count(match.group(1))
    if match.group(3):
        return minimum, None
    return minimum, _parse_count(match.group(2))


def company_size_score(offer: JobOffer, criteria: Criteria) -> int:
    if offer.employee_range is None:
        return 0
    low, high = offer.employee_range
    for text in criteria.preferences.company_size:
        preferred = _preferred_range(text)
        if preferred is None:
            continue
        minimum, maximum = preferred
        if minimum <= low and (maximum is None or high <= maximum):
            return 100
    return 0


def total_score(
    *,
    stack_fit: int,
    seniority: int,
    modality_and_location: int,
    salary: int,
    company_trust: int,
    company_size: int,
    rubric: Rubric,
) -> int:
    weighted = (
        stack_fit * rubric.stack_fit
        + seniority * rubric.seniority
        + modality_and_location * rubric.modality_and_location
        + salary * rubric.salary
        + company_trust * rubric.company_trust
        + company_size * rubric.company_size
    )
    return round_half_up(Fraction(weighted, 100))


def score_offer(
    offer: JobOffer, criteria: Criteria, stack_terms: StackTerms, today: date
) -> OfferScore:
    stack_fit = stack_fit_score(offer, stack_terms)
    seniority = seniority_score(offer, criteria.preferences.desired_seniority)
    modality_and_location = modality_and_location_score(offer, criteria)
    salary = salary_score(offer, criteria)
    company_trust = company_trust_score(offer, criteria, today)
    company_size = company_size_score(offer, criteria)
    total = total_score(
        stack_fit=stack_fit,
        seniority=seniority,
        modality_and_location=modality_and_location,
        salary=salary,
        company_trust=company_trust,
        company_size=company_size,
        rubric=criteria.scoring.rubric,
    )
    return OfferScore(
        stack_fit=stack_fit,
        seniority=seniority,
        modality_and_location=modality_and_location,
        salary=salary,
        company_trust=company_trust,
        company_size=company_size,
        total=total,
    )
