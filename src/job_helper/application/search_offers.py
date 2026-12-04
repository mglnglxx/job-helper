import random
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from job_helper.application.ports import JobSearchPage
from job_helper.application.run_log import PageKind
from job_helper.application.start_run import ActiveRun
from job_helper.domain.criteria import Searches
from job_helper.domain.deduplication import deduplicate_offers
from job_helper.domain.human_pacing import step_pause
from job_helper.domain.human_typing import Keystroke, typing_plan
from job_helper.domain.job_offer import JobOffer
from job_helper.domain.search_plan import plan_searches
from job_helper.domain.volume_budget import VolumeBudget

RESULTS_SCROLL_STEPS = 3


@dataclass(frozen=True, slots=True)
class SearchOffers:
    searches: Searches
    budget: VolumeBudget


@dataclass(frozen=True, slots=True)
class FoundOffers:
    offers: tuple[JobOffer, ...]
    budget: VolumeBudget


def make_search_offers(
    *, search_page: JobSearchPage, run: ActiveRun, rng: random.Random
) -> Callable[[SearchOffers], Awaitable[FoundOffers]]:
    async def pause() -> None:
        seconds = step_pause()
        await search_page.pause(seconds)
        run.paused(seconds)

    def record_plan_pauses(plan: Sequence[Keystroke]) -> None:
        for keystroke in plan:
            run.paused(keystroke.pause)

    async def search_offers(command: SearchOffers) -> FoundOffers:
        budget = command.budget
        capacity = max(budget.max_offers_opened - budget.offers_opened, 0)
        offers: list[JobOffer] = []
        for query in plan_searches(command.searches, budget):
            if len(offers) >= capacity:
                break
            await search_page.open_jobs_page()
            run.page_visited(PageKind.OTHER)
            run.check_signal(await search_page.read_signal())
            await pause()

            title_plan = typing_plan(query.title, rng)
            await search_page.type_title(title_plan)
            record_plan_pauses(title_plan)
            if query.location is not None:
                location_plan = typing_plan(query.location, rng)
                await search_page.type_location(location_plan)
                record_plan_pauses(location_plan)

            await search_page.submit_search()
            budget = budget.record_search()
            run.page_visited(PageKind.SEARCH)
            run.check_signal(await search_page.read_signal())
            await pause()

            scroll_pauses = tuple(step_pause() for _ in range(RESULTS_SCROLL_STEPS - 1))
            await search_page.scroll_results(scroll_pauses)
            for seconds in scroll_pauses:
                run.paused(seconds)

            cards = await search_page.read_job_cards()
            new_offers = deduplicate_offers(
                cards, frozenset(offer.linkedin_id for offer in offers)
            )
            offers.extend(new_offers[: capacity - len(offers)])
        return FoundOffers(tuple(offers), budget)

    return search_offers
