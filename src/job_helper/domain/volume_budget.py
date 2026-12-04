from dataclasses import dataclass, replace
from typing import Self

from job_helper.domain.criteria import DailyLimits

# Acotan lo que la persona configure en daily_limits, también las visitas a
# perfiles de terceros.
SEARCHES_CAP = 3
OFFERS_OPENED_CAP = 30
PROFILES_VISITED_CAP = 3


def _effective_limit(configured: int, cap: int) -> int:
    return min(max(configured, 0), cap)


@dataclass(frozen=True, slots=True)
class VolumeBudget:
    limits: DailyLimits
    searches: int = 0
    offers_opened: int = 0
    profiles_visited: int = 0

    @property
    def max_searches(self) -> int:
        return _effective_limit(self.limits.max_searches, SEARCHES_CAP)

    @property
    def max_offers_opened(self) -> int:
        return _effective_limit(self.limits.max_offers_opened, OFFERS_OPENED_CAP)

    @property
    def max_profiles_visited(self) -> int:
        return _effective_limit(self.limits.max_profiles_visited, PROFILES_VISITED_CAP)

    @property
    def searches_limit_reached(self) -> bool:
        return self.searches >= self.max_searches

    @property
    def offers_limit_reached(self) -> bool:
        return self.offers_opened >= self.max_offers_opened

    @property
    def profiles_limit_reached(self) -> bool:
        return self.profiles_visited >= self.max_profiles_visited

    def record_search(self) -> Self:
        return replace(self, searches=self.searches + 1)

    def record_offer_opened(self) -> Self:
        return replace(self, offers_opened=self.offers_opened + 1)

    def record_profile_visited(self) -> Self:
        return replace(self, profiles_visited=self.profiles_visited + 1)
