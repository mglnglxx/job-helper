from collections.abc import Mapping
from dataclasses import dataclass

from job_helper.domain.criteria import Searches
from job_helper.domain.job_offer import Modality
from job_helper.domain.volume_budget import VolumeBudget

MODALITY_TEXT: Mapping[Modality, str] = {
    Modality.REMOTE: "remote",
    Modality.HYBRID: "hybrid",
    Modality.ON_SITE: "on-site",
}


@dataclass(frozen=True, slots=True)
class SearchQuery:
    title: str
    location: str | None
    text: str


def _query_text(title: str, modality: tuple[Modality, ...]) -> str:
    words = tuple(
        dict.fromkeys(MODALITY_TEXT[item] for item in modality if item in MODALITY_TEXT)
    )
    if not words:
        return title
    return f"{title} {' or '.join(words)}"


def plan_searches(searches: Searches, budget: VolumeBudget) -> tuple[SearchQuery, ...]:
    remaining = max(budget.max_searches - budget.searches, 0)
    locations: tuple[str | None, ...] = searches.locations or (None,)
    queries = tuple(
        SearchQuery(title, location, _query_text(title, searches.modality))
        for title in searches.titles
        for location in locations
    )
    return queries[:remaining]
