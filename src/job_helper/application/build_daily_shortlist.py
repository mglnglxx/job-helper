from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from job_helper.application.ports import (
    Clock,
    OfferMemoryRecord,
    OfferStateStore,
    ProfileSource,
    SemanticMemory,
    Wait,
)
from job_helper.application.search_offers import FoundOffers, SearchOffers
from job_helper.application.start_run import ActiveRun, StartRun
from job_helper.domain.criteria import Criteria
from job_helper.domain.human_pacing import start_delay
from job_helper.domain.job_offer import JobOffer
from job_helper.domain.offer_scoring import OfferScore, score_offer
from job_helper.domain.profile_terms import extract_stack_terms
from job_helper.domain.volume_budget import VolumeBudget

SHORTLIST_SIZE = 5


@dataclass(frozen=True, slots=True)
class BuildDailyShortlist:
    criteria: Criteria


@dataclass(frozen=True, slots=True)
class ShortlistedOffer:
    offer: JobOffer
    score: OfferScore


@dataclass(frozen=True, slots=True)
class DailyShortlist:
    offers: tuple[ShortlistedOffer, ...]


def make_build_daily_shortlist(
    *,
    start_run: Callable[[StartRun], ActiveRun],
    search_offers: Callable[
        [ActiveRun], Callable[[SearchOffers], Awaitable[FoundOffers]]
    ],
    profile_source: ProfileSource,
    offer_state: OfferStateStore,
    memory: SemanticMemory,
    clock: Clock,
    wait: Wait,
) -> Callable[[BuildDailyShortlist], Awaitable[DailyShortlist]]:
    async def build_daily_shortlist(command: BuildDailyShortlist) -> DailyShortlist:
        criteria = command.criteria
        budget = VolumeBudget(criteria.daily_limits)
        with start_run(StartRun(budget)) as run:
            profile = profile_source.read_profile()
            memory.save_profile(profile)
            terms = extract_stack_terms(profile)
            known_ids = offer_state.load_known_ids()
            seconds = start_delay()
            wait(seconds)
            run.paused(seconds)
            found = await search_offers(run)(SearchOffers(criteria, budget, known_ids))
            today = clock().date()
            scored = [
                ShortlistedOffer(offer, score_offer(offer, criteria, terms, today))
                for offer in found.offers
            ]
            for item in scored:
                offer = item.offer
                memory.save_offer(
                    OfferMemoryRecord(
                        linkedin_id=offer.linkedin_id,
                        title=offer.title,
                        company=offer.company,
                        url=offer.url,
                        description=offer.description,
                        total_score=item.score.total,
                        saved_on=today,
                    )
                )
            for offer in found.offers:
                offer_state.mark_seen(offer.linkedin_id)
        fitting = [
            item
            for item in scored
            if item.score.total >= criteria.scoring.fit_threshold
        ]
        fitting.sort(key=lambda item: -item.score.total)
        return DailyShortlist(tuple(fitting[:SHORTLIST_SIZE]))

    return build_daily_shortlist
