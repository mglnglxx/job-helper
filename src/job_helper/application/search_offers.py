import random
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace

from job_helper.application.ports import (
    JobSearchPage,
    OfferNotOpenedError,
    OfferNotOpenedReason,
    SearchFailedError,
)
from job_helper.application.run_log import PageKind, RunNotice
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
OFFER_NOT_OPENED_NOTICES: dict[OfferNotOpenedReason, RunNotice] = {
    "offer_card_not_found": RunNotice.OFFER_CARD_NOT_FOUND,
    "offer_not_loaded": RunNotice.OFFER_NOT_LOADED,
}
SEARCH_FAILED_NOTICES: dict[str, RunNotice] = {
    "search_box_not_found": RunNotice.SEARCH_BOX_NOT_FOUND,
    "results_not_loaded": RunNotice.RESULTS_NOT_LOADED,
    "location_filter_not_found": RunNotice.LOCATION_FILTER_NOT_FOUND,
    "location_mismatch": RunNotice.LOCATION_MISMATCH,
    "date_filter_not_found": RunNotice.DATE_FILTER_NOT_FOUND,
}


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
        queries = plan_searches(criteria.searches, budget)
        locations = tuple(
            dict.fromkeys(q.location for q in queries if q.location is not None)
        )
        if locations:
            search_page.check_locations(locations)
        for query in queries:
            if budget.offers_limit_reached:
                break
            try:
                await search_page.open_jobs_page()
                run.page_visited(PageKind.OTHER)
                run.check_signal(await search_page.read_signal())
                await pause()

                query_plan = typing_plan(query.text, rng)
                await search_page.type_query(query_plan)
                record_plan_pauses(query_plan)

                await search_page.submit_search()
                budget = budget.record_search()
                run.page_visited(PageKind.SEARCH)
                run.check_signal(await search_page.read_signal())
                await pause()

                if query.location is not None:
                    location_plan = typing_plan(query.location, rng)
                    await search_page.pick_location(query.location, location_plan)
                    record_plan_pauses(location_plan)
                    run.check_signal(await search_page.read_signal())
                    await pause()

                await search_page.filter_last_24_hours()
                run.check_signal(await search_page.read_signal())
                await pause()

                scroll_pauses = tuple(
                    step_pause() for _ in range(RESULTS_SCROLL_STEPS - 1)
                )
                await search_page.scroll_results(scroll_pauses)
                for seconds in scroll_pauses:
                    run.paused(seconds)
                run.check_signal(await search_page.read_signal())

                cards = await search_page.read_job_cards()
                if not cards:
                    run.notice(RunNotice.ZERO_CARDS)
                    continue
                for card in deduplicate_offers(cards, considered):
                    if budget.offers_limit_reached:
                        break
                    considered.add(card.linkedin_id)
                    if find_exclusion(replace(card, title=""), criteria) is not None:
                        continue
                    try:
                        await search_page.open_offer(card.linkedin_id)
                    except OfferNotOpenedError as error:
                        budget = budget.record_offer_opened()
                        run.check_signal(await search_page.read_signal())
                        run.notice(OFFER_NOT_OPENED_NOTICES[error.reason])
                        continue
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
                        title=detail.title if detail.title is not None else card.title,
                        company=detail.company
                        if detail.company is not None
                        else card.company,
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
            except SearchFailedError as error:
                run.check_signal(await search_page.read_signal())
                notice = SEARCH_FAILED_NOTICES.get(error.reason)
                if notice is None or not offers:
                    raise
                run.notice(notice)
                break
        return FoundOffers(tuple(offers), budget)

    return search_offers
