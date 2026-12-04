from dataclasses import dataclass
from enum import StrEnum

from job_helper.domain.criteria import Criteria, Preferences
from job_helper.domain.job_offer import JobOffer, Modality
from job_helper.domain.languages import mentioned_languages, resolve_language
from job_helper.domain.text_matching import contains_term


class ExclusionRule(StrEnum):
    SALARY = "salary"
    MODALITY = "modality"
    SENIORITY = "seniority"
    COMPANIES = "companies"
    SECTORS = "sectors"
    CONTRACT_TYPES = "contract_types"
    TITLE_KEYWORDS = "title_keywords"
    TECHNOLOGIES = "technologies"
    DESCRIPTION_KEYWORDS = "description_keywords"
    LANGUAGE = "language"


@dataclass(frozen=True, slots=True)
class Exclusion:
    rule: ExclusionRule
    term: str | None


def _first_matching_term(
    texts: tuple[str | None, ...], terms: tuple[str, ...]
) -> str | None:
    for term in terms:
        if any(text is not None and contains_term(text, term) for text in texts):
            return term
    return None


def _is_below_salary_min(offer: JobOffer, preferences: Preferences) -> bool:
    return (
        offer.salary is not None
        and offer.salary.max_eur_year < preferences.salary_min_eur_year
    )


def _is_outside_locations(offer: JobOffer, preferences: Preferences) -> bool:
    if offer.modality not in (Modality.ON_SITE, Modality.HYBRID):
        return False
    location = offer.location
    if location is None or not location.strip():
        return False
    return not any(contains_term(location, place) for place in preferences.locations)


def _first_unaccepted_language(
    offer: JobOffer, accepted_languages: tuple[str, ...]
) -> str | None:
    accepted = {resolve_language(name) for name in accepted_languages}
    for language in mentioned_languages(f"{offer.title} {offer.description}"):
        if language not in accepted:
            return language
    return None


def find_exclusion(offer: JobOffer, criteria: Criteria) -> Exclusion | None:
    if _is_below_salary_min(offer, criteria.preferences):
        return Exclusion(rule=ExclusionRule.SALARY, term=None)
    if _is_outside_locations(offer, criteria.preferences):
        return Exclusion(rule=ExclusionRule.MODALITY, term=None)
    exclusions = criteria.exclusions
    text_rules = (
        (ExclusionRule.SENIORITY, exclusions.seniority, (offer.seniority,)),
        (ExclusionRule.COMPANIES, exclusions.companies, (offer.company,)),
        (ExclusionRule.SECTORS, exclusions.sectors, (offer.sector,)),
        (
            ExclusionRule.CONTRACT_TYPES,
            exclusions.contract_types,
            (offer.contract_type,),
        ),
        (ExclusionRule.TITLE_KEYWORDS, exclusions.title_keywords, (offer.title,)),
        (
            ExclusionRule.TECHNOLOGIES,
            exclusions.technologies,
            (offer.title, offer.description),
        ),
        (
            ExclusionRule.DESCRIPTION_KEYWORDS,
            exclusions.description_keywords,
            (offer.description,),
        ),
    )
    for rule, terms, texts in text_rules:
        term = _first_matching_term(texts, terms)
        if term is not None:
            return Exclusion(rule=rule, term=term)
    language = _first_unaccepted_language(offer, criteria.accepted_languages)
    if language is not None:
        return Exclusion(rule=ExclusionRule.LANGUAGE, term=language)
    return None
