import asyncio
import random
from datetime import UTC, datetime, timedelta

import pytest

from job_helper.application.run_log import PageKind, RunResult
from job_helper.application.search_offers import (
    RESULTS_SCROLL_STEPS,
    FoundOffers,
    SearchOffers,
    make_search_offers,
)
from job_helper.application.start_run import StartRun, make_start_run
from job_helper.domain.criteria import DailyLimits, Searches
from job_helper.domain.emergency_stop import EmergencySignal
from job_helper.domain.human_typing import BACKSPACE
from job_helper.domain.job_offer import JobOffer, Modality
from job_helper.domain.volume_budget import VolumeBudget
from job_helper.shared.errors import DomainError

T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
TITLE_A = "ingeniero python"
TITLE_B = "analista datos"
CITY_X = "zaragoza"
CITY_Y = "valencia"


class FakeLockStore:
    def __init__(self):
        self.locks = []

    def is_locked(self):
        return False

    def lock(self, lock):
        self.locks.append(lock)


class FakeLogWriter:
    def __init__(self):
        self.logs = []

    def write(self, log):
        self.logs.append(log)


class SequenceClock:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        value = T0 + timedelta(seconds=self.calls)
        self.calls += 1
        return value


def offer(n):
    return JobOffer(
        linkedin_id=str(n),
        title=f"Titulo {n}",
        company="Empresa",
        modality=Modality.UNKNOWN,
        description="",
        url=f"https://www.linkedin.com/jobs/view/{n}",
        location=None,
    )


def typed(plan):
    return "".join(k.key for k in plan if k.key != BACKSPACE)


class FakeSearchPage:
    """Anota cada llamada; `cards` da las tarjetas de cada lectura, por orden."""

    def __init__(self, cards=(), signals=()):
        self.calls = []
        self.cards = list(cards)
        self.signals = list(signals)
        self.reads = 0
        self.plans = []
        self.pauses = []
        self.scroll_pauses = []

    async def open_jobs_page(self):
        self.calls.append("open_jobs_page")

    async def read_signal(self):
        self.calls.append("read_signal")
        index = sum(1 for c in self.calls if c == "read_signal") - 1
        return self.signals[index] if index < len(self.signals) else None

    async def type_title(self, plan):
        self.calls.append("type_title")
        self.plans.append(("title", tuple(plan)))

    async def type_location(self, plan):
        self.calls.append("type_location")
        self.plans.append(("location", tuple(plan)))

    async def submit_search(self):
        self.calls.append("submit_search")

    async def pause(self, seconds):
        self.calls.append("pause")
        self.pauses.append(seconds)

    async def scroll_results(self, pauses):
        self.calls.append("scroll_results")
        self.scroll_pauses.extend(pauses)

    async def read_job_cards(self):
        self.calls.append("read_job_cards")
        cards = self.cards[self.reads] if self.reads < len(self.cards) else ()
        self.reads += 1
        return tuple(cards)


def build(page, limits=(3, 30, 3), searches=None, prior=None):
    store, writer = FakeLockStore(), FakeLogWriter()
    start_run = make_start_run(
        lock_store=store, log_writer=writer, clock=SequenceClock()
    )
    budget = prior or VolumeBudget(DailyLimits(*limits))
    run = start_run(StartRun(budget))
    search = make_search_offers(search_page=page, run=run, rng=random.Random(7))
    searches = searches or Searches((TITLE_A,), (CITY_X,), ())
    return search, SearchOffers(searches, budget), run, store, writer


def execute(search, command, run):
    async def go():
        with run:
            return await search(command)

    random.seed(1)
    return asyncio.run(go())


def test_no_results_page_returns_no_offers_without_error():
    page = FakeSearchPage(cards=[()])
    search, command, run, _, writer = build(page)

    found = execute(search, command, run)

    assert isinstance(found, FoundOffers)
    assert found.offers == ()
    assert found.budget.searches == 1
    assert writer.logs[0].result is RunResult.COMPLETED
    assert writer.logs[0].error is None


def test_empty_results_continue_with_next_search():
    page = FakeSearchPage(cards=[(), (offer(1), offer(2))])
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, searches=searches)

    found = execute(search, command, run)

    assert [o.linkedin_id for o in found.offers] == ["1", "2"]
    assert found.budget.searches == 2


def test_one_search_follows_the_planned_steps_in_order():
    page = FakeSearchPage(cards=[(offer(1),)])
    search, command, run, _, _ = build(page)

    execute(search, command, run)

    assert page.calls == [
        "open_jobs_page",
        "read_signal",
        "pause",
        "type_title",
        "type_location",
        "submit_search",
        "read_signal",
        "pause",
        "scroll_results",
        "read_job_cards",
    ]
    assert len(page.scroll_pauses) == RESULTS_SCROLL_STEPS - 1
    assert [(kind, typed(plan)) for kind, plan in page.plans] == [
        ("title", TITLE_A),
        ("location", CITY_X),
    ]


def test_search_without_location_does_not_type_location():
    page = FakeSearchPage(cards=[()])
    search, command, run, _, _ = build(page, searches=Searches((TITLE_A,), (), ()))

    execute(search, command, run)

    assert "type_location" not in page.calls
    assert [kind for kind, _ in page.plans] == ["title"]


def test_signal_after_jobs_page_stops_without_typing_or_clicking():
    page = FakeSearchPage(signals=[EmergencySignal.CAPTCHA])
    search, command, run, store, writer = build(page)

    with pytest.raises(DomainError) as raised:
        execute(search, command, run)

    assert raised.value.code == "run.emergency_stop.captcha"
    assert page.calls == ["open_jobs_page", "read_signal"]
    (lock,) = store.locks
    assert lock.signal is EmergencySignal.CAPTCHA
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.signal is EmergencySignal.CAPTCHA
    assert [p.kind for p in log.pages] == [PageKind.OTHER]
    assert log.paused_seconds == 0


def test_signal_after_results_stops_without_pause_scroll_cards_or_next_search():
    page = FakeSearchPage(
        cards=[(offer(1),)], signals=[None, EmergencySignal.UNUSUAL_ACTIVITY]
    )
    searches = Searches((TITLE_A, TITLE_B), (CITY_X,), ())
    search, command, run, store, writer = build(page, searches=searches)

    with pytest.raises(DomainError) as raised:
        execute(search, command, run)

    assert raised.value.code == "run.emergency_stop.unusual_activity"
    assert page.calls[-2:] == ["submit_search", "read_signal"]
    assert page.calls.count("open_jobs_page") == 1
    assert "scroll_results" not in page.calls
    assert "read_job_cards" not in page.calls
    assert len(page.pauses) == 1
    (lock,) = store.locks
    assert lock.signal is EmergencySignal.UNUSUAL_ACTIVITY
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert [p.kind for p in log.pages] == [PageKind.OTHER, PageKind.SEARCH]


def test_log_has_other_and_search_page_per_search_and_all_pauses():
    cards = [(offer(1),), (offer(2),)]
    page = FakeSearchPage(cards=cards)
    searches = Searches((TITLE_A,), (CITY_X, CITY_Y), ())
    search, command, run, _, writer = build(page, searches=searches)

    found = execute(search, command, run)

    (log,) = writer.logs
    assert log.result is RunResult.COMPLETED
    assert [p.kind for p in log.pages] == [
        PageKind.OTHER,
        PageKind.SEARCH,
        PageKind.OTHER,
        PageKind.SEARCH,
    ]
    assert all(p.linkedin_id is None for p in log.pages)
    assert log.counts.searches == 2
    assert found.budget.searches == 2
    typing_pauses = sum(k.pause for _, plan in page.plans for k in plan)
    expected = sum(page.pauses) + sum(page.scroll_pauses) + typing_pauses
    assert typing_pauses > 0
    assert log.paused_seconds == pytest.approx(expected)


def test_log_does_not_contain_searched_text_or_urls():
    page = FakeSearchPage(cards=[(offer(1),)])
    search, command, run, _, writer = build(page)

    execute(search, command, run)

    text = repr(writer.logs[0]).lower()
    for needle in (TITLE_A, CITY_X, "http", "linkedin.com"):
        assert needle not in text


def test_at_most_three_searches_and_thirty_unique_offers():
    cards = [tuple(offer(n) for n in range(i * 8, i * 8 + 15)) for i in range(6)]
    page = FakeSearchPage(cards=cards)
    searches = Searches((TITLE_A, TITLE_B), (CITY_X, CITY_Y, "madrid"), ())
    search, command, run, _, writer = build(
        page, limits=(10, 100, 3), searches=searches
    )

    found = execute(search, command, run)

    assert page.calls.count("submit_search") == 3
    assert found.budget.searches == 3
    ids = [o.linkedin_id for o in found.offers]
    assert len(ids) == 30
    assert len(set(ids)) == 30
    assert ids == [str(n) for n in range(30)]
    assert writer.logs[0].counts.searches == 3


def test_repeated_ids_between_searches_are_dropped():
    page = FakeSearchPage(cards=[(offer(1), offer(2)), (offer(2), offer(3))])
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, searches=searches)

    found = execute(search, command, run)

    assert [o.linkedin_id for o in found.offers] == ["1", "2", "3"]


def test_no_new_search_once_offer_limit_is_reached():
    cards = [tuple(offer(n) for n in range(10)), tuple(offer(n) for n in range(10, 20))]
    page = FakeSearchPage(cards=cards)
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, limits=(3, 10, 3), searches=searches)

    found = execute(search, command, run)

    assert len(found.offers) == 10
    assert page.calls.count("open_jobs_page") == 1
    assert found.budget.searches == 1


def test_offers_are_trimmed_to_the_limit_within_a_page():
    page = FakeSearchPage(cards=[tuple(offer(n) for n in range(10))])
    search, command, run, _, _ = build(page, limits=(3, 4, 3))

    found = execute(search, command, run)

    assert [o.linkedin_id for o in found.offers] == ["0", "1", "2", "3"]


@pytest.mark.parametrize("limits", [(0, 30, 3), (3, 0, 3), (-1, 30, 3), (3, -5, 3)])
def test_zero_limits_open_no_page(limits):
    page = FakeSearchPage(cards=[(offer(1),)])
    search, command, run, _, writer = build(page, limits=limits)

    found = execute(search, command, run)

    assert found.offers == ()
    assert page.calls == []
    assert found.budget.searches == 0
    assert writer.logs[0].pages == ()
    assert writer.logs[0].result is RunResult.COMPLETED


def test_no_titles_open_no_page():
    page = FakeSearchPage(cards=[(offer(1),)])
    search, command, run, _, _ = build(page, searches=Searches((), (CITY_X,), ()))

    found = execute(search, command, run)

    assert found.offers == ()
    assert page.calls == []


def test_prior_budget_use_reduces_searches_and_offers():
    cards = [tuple(offer(n) for n in range(10)) for _ in range(3)]
    page = FakeSearchPage(cards=cards)
    prior = VolumeBudget(DailyLimits(3, 30, 3), searches=2, offers_opened=25)
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, searches=searches, prior=prior)

    found = execute(search, command, run)

    assert page.calls.count("submit_search") == 1
    assert len(found.offers) == 5
    assert found.budget.searches == 3


def test_technical_error_propagates_and_run_fails_without_lock():
    class BoxError(Exception):
        reason = "title_box_not_found"

    class FailingPage(FakeSearchPage):
        async def type_title(self, plan):
            raise BoxError("fijo")

    page = FailingPage()
    search, command, run, store, writer = build(page)

    with pytest.raises(BoxError):
        execute(search, command, run)

    assert store.locks == []
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.error == "title_box_not_found"
