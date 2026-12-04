from dataclasses import dataclass, field
from enum import StrEnum


class Modality(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ON_SITE = "on_site"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class SalaryRange:
    min_eur_year: int
    max_eur_year: int


@dataclass(frozen=True, slots=True)
class JobOffer:
    linkedin_id: str
    title: str
    company: str
    modality: Modality
    description: str
    url: str
    location: str | None = None
    salary: SalaryRange | None = None
    seniority: str | None = None
    contract_type: str | None = None
    sector: str | None = None
    hiring_contact: str | None = field(default=None, repr=False)
