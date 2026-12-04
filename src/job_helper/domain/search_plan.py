from dataclasses import dataclass

from job_helper.domain.criteria import Searches
from job_helper.domain.volume_budget import VolumeBudget


@dataclass(frozen=True, slots=True)
class SearchQuery:
    title: str
    location: str | None


def plan_searches(searches: Searches, budget: VolumeBudget) -> tuple[SearchQuery, ...]:
    remaining = max(budget.max_searches - budget.searches, 0)
    locations: tuple[str | None, ...] = searches.locations or (None,)
    queries = tuple(
        SearchQuery(title, location)
        for title in searches.titles
        for location in locations
    )
    return queries[:remaining]
