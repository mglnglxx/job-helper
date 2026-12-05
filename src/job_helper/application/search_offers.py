import random
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace

from job_helper.application.ports import JobSearchPage
from job_helper.application.run_log import PageKind
from job_helper.application.start_run import ActiveRun
from job_helper.domain.criteria import Criteria
from job_helper.domain.deduplication import deduplicate_offers
from job_helper.domain.exclusion import find_exclusion
from job_helper.domain.human_pacing import reading_time, step_pause
from job_helper.domain.human_typing import Keystroke, typing_plan
from job_helper.domain.job_offer import JobOffer
from job_helper.domain.search_plan import plan_searches
from job_helper.domain.volume_budget import VolumeBudget

RESULTS_SCROLL_STEPS = 3


@dataclass(frozen=True, slots=True)
class SearchOffers:
    criteria: Criteria
    budget: VolumeBudget
    seen_ids: frozenset[str]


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
        criteria = command.criteria
        considered = set(command.seen_ids)
        offers: list[JobOffer] = []
        for query in plan_searches(criteria.searches, budget):
            if budget.offers_limit_reached:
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
            run.check_signal(await search_page.read_signal())

            cards = await search_page.read_job_cards()
            for card in deduplicate_offers(cards, considered):
                if budget.offers_limit_reached:
                    break
                considered.add(card.linkedin_id)
                if find_exclusion(card, criteria) is not None:
                    continue
                await search_page.open_offer(card.linkedin_id)
                budget = budget.record_offer_opened()
                run.page_visited(PageKind.OFFER, card.linkedin_id)
                run.check_signal(await search_page.read_signal())
                detail = await search_page.read_offer_detail()
                seconds = reading_time(detail.description)
                await search_page.pause(seconds)
                run.paused(seconds)
                run.check_signal(await search_page.read_signal())
                offer = replace(
                    card,
                    description=detail.description,
                    employee_range=detail.employee_range,
                    founded_year=detail.founded_year,
                    verified_page=detail.verified_page,
                    staffing_agency_or_consultancy=detail.staffing_agency_or_consultancy,
                    repost=detail.repost,
                    hiring_contact=detail.hiring_contact,
                )
                if find_exclusion(offer, criteria) is None:
                    offers.append(offer)
        return FoundOffers(tuple(offers), budget)

    return search_offers
