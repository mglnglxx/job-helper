import asyncio
import dataclasses
import json
import random
from datetime import UTC, datetime, timedelta

import pytest

from job_helper.application import search_offers as search_offers_module
from job_helper.application.ports import (
    OfferDetail,
    OfferNotOpenedError,
    SearchFailedError,
)
from job_helper.application.run_log import PageKind, RunNotice, RunResult
from job_helper.application.search_offers import (
    RESULTS_SCROLL_STEPS,
    FoundOffers,
    SearchOffers,
    make_search_offers,
)
from job_helper.application.start_run import StartRun, make_start_run
from job_helper.domain.criteria import (
    CompanyTrust,
    Criteria,
    DailyLimits,
    Exclusions,
    Preferences,
    Rubric,
    Rules,
    Scoring,
    Searches,
)
from job_helper.domain.emergency_stop import (
    EmergencyDetection,
    EmergencySignal,
    SignalOrigin,
)
from job_helper.domain.human_typing import BACKSPACE
from job_helper.domain.job_offer import JobOffer, Modality, Seniority
from job_helper.domain.volume_budget import VolumeBudget
from job_helper.infrastructure.storage.run_log_file import RunLogFile
from job_helper.shared.errors import DomainError

T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
TITLE_A = "ingeniero python"
TITLE_B = "analista datos"
CITY_X = "zaragoza"
CITY_Y = "valencia"
EXCLUDED_COMPANY = "Acme Outsourcing"
EXCLUDED_KEYWORD = "guardias 24/7"
CONTACT = "Marta Ejemplo Vega"
READING_SECONDS = 7.5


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


def detected(signal=EmergencySignal.CAPTCHA):
    return EmergencyDetection(signal, "captcha", SignalOrigin.IFRAME)


def offer(n, company="Empresa"):
    return JobOffer(
        linkedin_id=str(n),
        title=f"Titulo {n}",
        company=company,
        modality=Modality.UNKNOWN,
        description="",
        url=f"https://www.linkedin.com/jobs/view/{n}",
        location=None,
    )


def make_criteria(searches):
    return Criteria(
        searches=searches,
        daily_limits=DailyLimits(3, 30, 3),
        scoring=Scoring(
            fit_threshold=70,
            rubric=Rubric(
                stack_fit=30,
                seniority=15,
                modality_and_location=15,
                salary=15,
                company_trust=15,
                company_size=10,
            ),
        ),
        preferences=Preferences(
            locations=("España",),
            salary_min_eur_year=38000,
            salary_desired_eur_year=48000,
            modality=(Modality.REMOTE, Modality.HYBRID),
            company_size=("51-200",),
            company_trust=CompanyTrust(
                requires_verified_page=True,
                min_employees=20,
                min_company_age_years=2,
                accepts_staffing_agencies=False,
                accepts_reposts=False,
            ),
            desired_seniority=Seniority.MID,
        ),
        exclusions=Exclusions(
            title_keywords=(),
            description_keywords=(EXCLUDED_KEYWORD,),
            technologies=(),
            required_languages=(),
            seniority=(),
            companies=(EXCLUDED_COMPANY,),
            sectors=(),
            contract_types=(),
        ),
        rules=Rules(missing_salary_does_not_penalize=True, trust_signals=()),
        accepted_languages=("Español", "Inglés"),
    )


def typed(plan):
    return "".join(k.key for k in plan if k.key != BACKSPACE)


class LocationError(Exception):
    reason = "unknown_location"


class OpeningError(OfferNotOpenedError):
    def __init__(self, reason):
        super().__init__("fijo")
        self.reason = reason


class FakeSearchPage:
    """Anota cada llamada; `cards` da las tarjetas de cada lectura, por orden."""

    def __init__(
        self,
        cards=(),
        signals=(),
        details=None,
        unknown_location=None,
        open_failures=None,
        open_error=None,
        detail_error=None,
    ):
        self.open_failures = open_failures or {}
        self.open_error = open_error
        self.detail_error = detail_error
        self.calls = []
        self.checked = []
        self.picked = []
        self.unknown_location = unknown_location
        self.opened = []
        self.details = details or {}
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

    def check_locations(self, locations):
        self.calls.append("check_locations")
        self.checked.append(tuple(locations))
        if self.unknown_location is not None and self.unknown_location in locations:
            raise LocationError("fijo")

    async def type_query(self, plan):
        self.calls.append("type_query")
        self.plans.append(("query", tuple(plan)))

    async def submit_search(self):
        self.calls.append("submit_search")

    async def pick_location(self, location, plan):
        self.calls.append("pick_location")
        self.picked.append(location)
        self.plans.append(("location", tuple(plan)))

    async def filter_last_24_hours(self):
        self.calls.append("filter_last_24_hours")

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

    async def open_offer(self, linkedin_id):
        self.calls.append("open_offer")
        self.opened.append(linkedin_id)
        if self.open_error is not None:
            raise self.open_error
        if linkedin_id in self.open_failures:
            raise OpeningError(self.open_failures[linkedin_id])

    async def read_offer_detail(self):
        self.calls.append("read_offer_detail")
        if self.detail_error is not None:
            raise self.detail_error
        return self.details.get(self.opened[-1], OfferDetail(""))


def build(page, limits=(3, 30, 3), searches=None, prior=None, seen=frozenset()):
    store, writer = FakeLockStore(), FakeLogWriter()
    start_run = make_start_run(
        lock_store=store, log_writer=writer, clock=SequenceClock()
    )
    budget = prior or VolumeBudget(DailyLimits(*limits))
    run = start_run(StartRun(budget))
    search = make_search_offers(search_page=page, run=run, rng=random.Random(7))
    searches = searches or Searches((TITLE_A,), (CITY_X,), ())
    command = SearchOffers(make_criteria(searches), budget, seen)
    return search, command, run, store, writer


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


def test_offer_opening_follows_the_planned_steps_in_order(monkeypatch):
    texts = []

    def fixed_reading_time(text):
        texts.append(text)
        return READING_SECONDS

    monkeypatch.setattr(search_offers_module, "reading_time", fixed_reading_time)
    page = FakeSearchPage(
        cards=[(offer(1),)], details={"1": OfferDetail("Descripcion uno")}
    )
    search, command, run, _, _ = build(page)

    execute(search, command, run)

    assert page.calls == [
        "check_locations",
        "open_jobs_page",
        "read_signal",
        "pause",
        "type_query",
        "submit_search",
        "read_signal",
        "pause",
        "pick_location",
        "read_signal",
        "pause",
        "filter_last_24_hours",
        "read_signal",
        "pause",
        "scroll_results",
        "read_signal",
        "read_job_cards",
        "open_offer",
        "read_signal",
        "read_offer_detail",
        "pause",
        "read_signal",
    ]
    assert texts == ["Descripcion uno"]
    assert page.pauses[-1] == READING_SECONDS
    assert len(page.scroll_pauses) == RESULTS_SCROLL_STEPS - 1
    assert [(kind, typed(plan)) for kind, plan in page.plans] == [
        ("query", TITLE_A),
        ("location", CITY_X),
    ]


def test_search_without_location_skips_location_filter():
    page = FakeSearchPage(cards=[()])
    search, command, run, _, _ = build(page, searches=Searches((TITLE_A,), (), ()))

    execute(search, command, run)

    assert "check_locations" not in page.calls
    assert "pick_location" not in page.calls
    assert "filter_last_24_hours" in page.calls
    assert [kind for kind, _ in page.plans] == ["query"]


def test_query_text_includes_modality_words():
    page = FakeSearchPage(cards=[()])
    searches = Searches((TITLE_A,), (), (Modality.REMOTE, Modality.HYBRID))
    search, command, run, _, _ = build(page, searches=searches)

    execute(search, command, run)

    assert [(kind, typed(plan)) for kind, plan in page.plans] == [
        ("query", f"{TITLE_A} remote or hybrid")
    ]


def test_locations_are_checked_once_and_before_opening_any_page():
    page = FakeSearchPage(cards=[(), ()])
    searches = Searches((TITLE_A, TITLE_B), (CITY_X,), ())
    search, command, run, _, _ = build(page, searches=searches)

    execute(search, command, run)

    assert page.calls[0] == "check_locations"
    assert page.calls.count("check_locations") == 1
    assert page.checked == [(CITY_X,)]
    assert page.picked == [CITY_X, CITY_X]


def test_unknown_location_fails_before_opening_any_page():
    page = FakeSearchPage(unknown_location=CITY_Y)
    searches = Searches((TITLE_A,), (CITY_X, CITY_Y), ())
    search, command, run, store, writer = build(page, searches=searches)

    with pytest.raises(LocationError):
        execute(search, command, run)

    assert page.calls == ["check_locations"]
    assert page.checked == [(CITY_X, CITY_Y)]
    assert store.locks == []
    assert writer.logs[0].pages == ()
    assert writer.logs[0].result is RunResult.FAILED


def test_search_reads_signal_after_each_filter():
    page = FakeSearchPage(cards=[()])
    search, command, run, _, _ = build(page)

    execute(search, command, run)

    calls = page.calls
    for step in ("submit_search", "pick_location", "filter_last_24_hours"):
        assert calls[calls.index(step) + 1] == "read_signal"
    assert calls[calls.index("scroll_results") + 1] == "read_signal"


def test_signal_after_location_stops_before_date_filter():
    page = FakeSearchPage(signals=[None, None, detected()])
    search, command, run, store, _ = build(page)

    with pytest.raises(DomainError):
        execute(search, command, run)

    assert "pick_location" in page.calls
    assert "filter_last_24_hours" not in page.calls
    assert len(store.locks) == 1


def test_signal_after_date_filter_stops_before_scroll():
    page = FakeSearchPage(signals=[None, None, None, detected()])
    search, command, run, store, _ = build(page)

    with pytest.raises(DomainError):
        execute(search, command, run)

    assert "filter_last_24_hours" in page.calls
    assert "scroll_results" not in page.calls
    assert len(store.locks) == 1


def test_zero_cards_adds_notice_and_runs_next_search():
    page = FakeSearchPage(cards=[(), (offer(1),)])
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, writer = build(page, searches=searches)

    found = execute(search, command, run)

    assert [o.linkedin_id for o in found.offers] == ["1"]
    assert found.budget.searches == 2
    assert writer.logs[0].notices == (RunNotice.ZERO_CARDS,)


def test_zero_cards_notice_is_added_once_per_search():
    page = FakeSearchPage(cards=[(), ()])
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, writer = build(page, searches=searches)

    execute(search, command, run)

    assert writer.logs[0].notices == (RunNotice.ZERO_CARDS, RunNotice.ZERO_CARDS)


def test_run_with_cards_has_no_notices():
    page = FakeSearchPage(cards=[(offer(1),)])
    search, command, run, _, writer = build(page)

    execute(search, command, run)

    assert writer.logs[0].notices == ()


def test_signal_after_jobs_page_stops_without_typing_or_clicking():
    page = FakeSearchPage(signals=[detected(EmergencySignal.CAPTCHA)])
    search, command, run, store, writer = build(page)

    with pytest.raises(DomainError) as raised:
        execute(search, command, run)

    assert raised.value.code == "run.emergency_stop.captcha"
    assert page.calls == ["check_locations", "open_jobs_page", "read_signal"]
    (lock,) = store.locks
    assert lock.signal is EmergencySignal.CAPTCHA
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.signal is EmergencySignal.CAPTCHA
    assert [p.kind for p in log.pages] == [PageKind.OTHER]
    assert log.paused_seconds == 0


def test_signal_after_results_stops_without_pause_scroll_cards_or_next_search():
    page = FakeSearchPage(
        cards=[(offer(1),)], signals=[None, detected(EmergencySignal.UNUSUAL_ACTIVITY)]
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


def test_signal_after_scroll_stops_before_reading_cards():
    page = FakeSearchPage(
        cards=[(offer(1),)],
        signals=[None, None, None, None, detected(EmergencySignal.CAPTCHA)],
    )
    search, command, run, store, writer = build(page)

    with pytest.raises(DomainError) as raised:
        execute(search, command, run)

    assert raised.value.code == "run.emergency_stop.captcha"
    assert page.calls[-2:] == ["scroll_results", "read_signal"]
    assert "read_job_cards" not in page.calls
    assert page.opened == []
    (lock,) = store.locks
    assert lock.signal is EmergencySignal.CAPTCHA
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.signal_mark == "captcha"
    assert log.signal_origin is SignalOrigin.IFRAME


def test_signal_after_reading_pause_stops_before_using_offer(monkeypatch):
    page = FakeSearchPage(
        cards=[(offer(1), offer(2))],
        signals=[None] * 6 + [detected()],
        details={"1": OfferDetail("Descripcion uno"), "2": OfferDetail("dos")},
    )
    search, command, run, store, writer = build(page)

    with pytest.raises(DomainError) as raised:
        execute(search, command, run)

    assert raised.value.code == "run.emergency_stop.captcha"
    assert page.calls[-3:] == ["read_offer_detail", "pause", "read_signal"]
    assert page.opened == ["1"]
    (lock,) = store.locks
    assert lock.signal is EmergencySignal.CAPTCHA
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.signal is EmergencySignal.CAPTCHA


def test_log_has_other_search_and_offer_pages_and_all_pauses():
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
        PageKind.OFFER,
        PageKind.OTHER,
        PageKind.SEARCH,
        PageKind.OFFER,
    ]
    assert [p.linkedin_id for p in log.pages] == [None, None, "1", None, None, "2"]
    assert log.counts.searches == 2
    assert log.counts.offers_opened == 2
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


def test_at_most_thirty_offers_opened():
    cards = [tuple(offer(n) for n in range(i * 15, i * 15 + 15)) for i in range(3)]
    excluded = {"3": OfferDetail(EXCLUDED_KEYWORD), "17": OfferDetail(EXCLUDED_KEYWORD)}
    page = FakeSearchPage(cards=cards, details=excluded)
    searches = Searches((TITLE_A, TITLE_B), (CITY_X, CITY_Y, "madrid"), ())
    search, command, run, _, writer = build(
        page, limits=(10, 100, 3), searches=searches
    )

    found = execute(search, command, run)

    assert page.opened == [str(n) for n in range(30)]
    assert page.calls.count("submit_search") == 2
    assert found.budget.searches == 2
    assert found.budget.offers_opened == 30
    assert len(found.offers) == 28
    (log,) = writer.logs
    assert [p.kind for p in log.pages].count(PageKind.OFFER) == 30
    assert log.counts.offers_opened == 30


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


def test_openings_stop_at_the_remaining_budget():
    cards = [tuple(offer(n) for n in range(10)), tuple(offer(n) for n in range(10, 20))]
    page = FakeSearchPage(cards=cards)
    prior = VolumeBudget(DailyLimits(3, 30, 3), offers_opened=25)
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, searches=searches, prior=prior)

    found = execute(search, command, run)

    assert page.opened == ["0", "1", "2", "3", "4"]
    assert [o.linkedin_id for o in found.offers] == ["0", "1", "2", "3", "4"]
    assert page.calls.count("open_jobs_page") == 1
    assert found.budget.offers_opened == 30


@pytest.mark.parametrize("limits", [(0, 30, 3), (3, 0, 3), (-1, 30, 3), (3, -5, 3)])
def test_zero_limits_open_no_page(limits):
    page = FakeSearchPage(cards=[(offer(1),)])
    search, command, run, _, writer = build(page, limits=limits)

    found = execute(search, command, run)

    assert found.offers == ()
    assert [c for c in page.calls if c != "check_locations"] == []
    assert found.budget.searches == 0
    assert writer.logs[0].pages == ()
    assert writer.logs[0].result is RunResult.COMPLETED


def test_no_titles_open_no_page():
    page = FakeSearchPage(cards=[(offer(1),)])
    search, command, run, _, _ = build(page, searches=Searches((), (CITY_X,), ()))

    found = execute(search, command, run)

    assert found.offers == ()
    assert page.calls == []


def test_prior_budget_use_reduces_searches_and_openings():
    cards = [tuple(offer(n) for n in range(10)) for _ in range(3)]
    page = FakeSearchPage(cards=cards)
    prior = VolumeBudget(DailyLimits(3, 30, 3), searches=2, offers_opened=25)
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, searches=searches, prior=prior)

    found = execute(search, command, run)

    assert page.calls.count("submit_search") == 1
    assert len(found.offers) == 5
    assert found.budget.searches == 3
    assert found.budget.offers_opened == 30


def test_card_excluded_before_opening_is_not_opened():
    outside_location = dataclasses.replace(
        offer(3), location="Lisboa, Portugal", modality=Modality.HYBRID
    )
    cards = [(offer(1, company=EXCLUDED_COMPANY), offer(2), outside_location)]
    page = FakeSearchPage(cards=cards)
    search, command, run, _, writer = build(page)

    found = execute(search, command, run)

    assert page.opened == ["2"]
    assert [o.linkedin_id for o in found.offers] == ["2"]
    assert found.budget.offers_opened == 1
    pages = writer.logs[0].pages
    assert [p.linkedin_id for p in pages if p.kind is PageKind.OFFER] == ["2"]


def test_search_with_all_cards_excluded_opens_no_offer_and_continues():
    cards = [(offer(1, company=EXCLUDED_COMPANY),), (offer(2),)]
    page = FakeSearchPage(cards=cards)
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, searches=searches)

    found = execute(search, command, run)

    assert page.opened == ["2"]
    assert found.budget.searches == 2
    assert found.budget.offers_opened == 1


def test_offer_excluded_by_description_is_dropped_and_counted():
    page = FakeSearchPage(
        cards=[(offer(1), offer(2))], details={"1": OfferDetail(EXCLUDED_KEYWORD)}
    )
    search, command, run, _, writer = build(page)

    found = execute(search, command, run)

    assert page.opened == ["1", "2"]
    assert [o.linkedin_id for o in found.offers] == ["2"]
    assert found.budget.offers_opened == 2
    (log,) = writer.logs
    assert log.counts.offers_opened == 2
    assert [p.linkedin_id for p in log.pages if p.kind is PageKind.OFFER] == ["1", "2"]


def test_search_uses_card_fallback_independently_for_each_missing_detail_field():
    title_only = dataclasses.replace(offer(1), title="")
    company_only = offer(2)
    no_title = dataclasses.replace(offer(3), title="")
    page = FakeSearchPage(
        cards=[(title_only, company_only, no_title)],
        details={
            "1": OfferDetail("", title="Ingeniera de datos"),
            "2": OfferDetail("", company="Empresa Ficticia"),
        },
    )
    search, command, run, _, _ = build(page)

    found = execute(search, command, run)

    assert [(item.title, item.company) for item in found.offers] == [
        ("Ingeniera de datos", title_only.company),
        (company_only.title, "Empresa Ficticia"),
        ("", no_title.company),
    ]


def test_search_applies_title_exclusions_after_opening_and_counts_excluded_offers():
    excluded_title = "Turno de noche"
    page = FakeSearchPage(
        cards=[
            (
                dataclasses.replace(
                    offer(1), title=f"{excluded_title} COBOL con alemán"
                ),
                dataclasses.replace(offer(2), title=""),
                dataclasses.replace(offer(3), title=excluded_title),
            )
        ],
        details={
            "1": OfferDetail(
                "", title="Ingeniera de datos", company="Empresa Ficticia"
            ),
            "2": OfferDetail("", title=excluded_title),
        },
    )
    search, command, run, _, _ = build(page)
    exclusions = dataclasses.replace(
        command.criteria.exclusions,
        title_keywords=(excluded_title,),
        technologies=("COBOL",),
    )
    criteria = dataclasses.replace(command.criteria, exclusions=exclusions)
    command = dataclasses.replace(command, criteria=criteria)

    found = execute(search, command, run)

    assert page.opened == ["1", "2", "3"]
    assert found.budget.offers_opened == 3
    (result,) = found.offers
    assert result.linkedin_id == "1"
    assert result.title == "Ingeniera de datos"
    assert result.company == "Empresa Ficticia"


def test_seen_ids_are_not_opened():
    page = FakeSearchPage(cards=[(offer(1), offer(2), offer(3))])
    search, command, run, _, _ = build(page, seen=frozenset({"1", "3"}))

    found = execute(search, command, run)

    assert page.opened == ["2"]
    assert [o.linkedin_id for o in found.offers] == ["2"]
    assert found.budget.offers_opened == 1


def test_empty_seen_ids_leave_every_card_as_candidate():
    page = FakeSearchPage(cards=[(offer(1), offer(2))])
    search, command, run, _, _ = build(page, seen=frozenset())

    execute(search, command, run)

    assert page.opened == ["1", "2"]


def test_each_id_is_opened_at_most_once():
    cards = [(offer(1), offer(1)), (offer(1, company=EXCLUDED_COMPANY), offer(2))]
    page = FakeSearchPage(cards=cards)
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, searches=searches)

    found = execute(search, command, run)

    assert page.opened == ["1", "2"]
    assert found.budget.offers_opened == 2


def test_id_excluded_in_a_card_is_not_evaluated_again_in_another_search():
    cards = [(offer(1, company=EXCLUDED_COMPANY),), (offer(1),)]
    page = FakeSearchPage(cards=cards)
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, _ = build(page, searches=searches)

    found = execute(search, command, run)

    assert page.opened == []
    assert found.offers == ()
    assert found.budget.offers_opened == 0


def test_found_offers_carry_detail_in_opening_order():
    details = {
        "1": OfferDetail("Descripcion uno", hiring_contact=CONTACT),
        "2": OfferDetail("Descripcion dos"),
    }
    page = FakeSearchPage(cards=[(offer(1), offer(2))], details=details)
    search, command, run, _, _ = build(page)

    found = execute(search, command, run)

    assert [o.linkedin_id for o in found.offers] == ["1", "2"]
    assert [o.description for o in found.offers] == [
        "Descripcion uno",
        "Descripcion dos",
    ]
    assert [o.hiring_contact for o in found.offers] == [CONTACT, None]
    assert found.offers[0].title == "Titulo 1"
    assert found.budget.offers_opened == 2


def test_offer_carries_company_data_from_detail():
    details = {
        "1": OfferDetail(
            "Descripcion uno",
            employee_range=(51, 200),
            founded_year=2015,
            verified_page=True,
            staffing_agency_or_consultancy=True,
            repost=True,
            hiring_contact=CONTACT,
        ),
        "2": OfferDetail("Descripcion dos"),
    }
    page = FakeSearchPage(cards=[(offer(1), offer(2))], details=details)
    search, command, run, _, _ = build(page)

    found = execute(search, command, run)

    first, second = found.offers
    assert first.employee_range == (51, 200)
    assert first.founded_year == 2015
    assert first.verified_page is True
    assert first.staffing_agency_or_consultancy is True
    assert first.repost is True
    assert second.employee_range is None
    assert second.founded_year is None
    assert second.verified_page is False
    assert second.staffing_agency_or_consultancy is False
    assert second.repost is False


def test_signal_on_offer_stops_without_reading_or_opening_more():
    page = FakeSearchPage(
        cards=[(offer(1), offer(2))],
        signals=[None, None, None, None, detected()],
    )
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, store, writer = build(page, searches=searches)

    with pytest.raises(DomainError) as raised:
        execute(search, command, run)

    assert raised.value.code == "run.emergency_stop.captcha"
    assert page.opened == ["1"]
    assert "read_offer_detail" not in page.calls
    assert page.calls[-2:] == ["open_offer", "read_signal"]
    (lock,) = store.locks
    assert lock.signal is EmergencySignal.CAPTCHA
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.signal is EmergencySignal.CAPTCHA
    assert [(p.kind, p.linkedin_id) for p in log.pages][-1] == (PageKind.OFFER, "1")


def test_log_has_offer_pages_and_reading_pauses_without_contact(tmp_path):
    details = {
        "1": OfferDetail("Descripcion uno", hiring_contact=CONTACT),
        "2": OfferDetail("Descripcion dos", hiring_contact=CONTACT),
    }
    page = FakeSearchPage(cards=[(offer(1), offer(2))], details=details)
    search, command, run, _, writer = build(page)

    execute(search, command, run)

    (log,) = writer.logs
    assert [p.linkedin_id for p in log.pages if p.kind is PageKind.OFFER] == ["1", "2"]
    typing_pauses = sum(k.pause for _, plan in page.plans for k in plan)
    expected = sum(page.pauses) + sum(page.scroll_pauses) + typing_pauses
    assert log.paused_seconds == pytest.approx(expected)
    assert len(page.pauses) == 6
    RunLogFile(tmp_path).write(log)
    (written,) = tmp_path.glob("*.json")
    for text in (repr(log), written.read_text(encoding="utf-8")):
        assert CONTACT not in text
        assert "Marta" not in text


def test_offer_detail_repr_hides_contact():
    detail = OfferDetail("Descripcion", hiring_contact=CONTACT)

    assert CONTACT not in repr(detail)
    assert detail.hiring_contact == CONTACT
    assert dataclasses.replace(detail, description="otra").hiring_contact == CONTACT


def test_technical_error_propagates_and_run_fails_without_lock():
    class BoxError(Exception):
        reason = "search_box_not_found"

    class FailingPage(FakeSearchPage):
        async def type_query(self, plan):
            raise BoxError("fijo")

    page = FailingPage()
    search, command, run, store, writer = build(page)

    with pytest.raises(BoxError):
        execute(search, command, run)

    assert store.locks == []
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.error == "search_box_not_found"


SKIPPED_ID = "98765"
SIGNALS_BEFORE_CARDS = [None] * 5


def test_offer_not_loaded_is_skipped_with_notice_and_run_completes():
    page = FakeSearchPage(
        cards=[(offer(1), offer(2), offer(3))], open_failures={"2": "offer_not_loaded"}
    )
    search, command, run, _, writer = build(page)

    found = execute(search, command, run)

    assert page.opened == ["1", "2", "3"]
    assert [o.linkedin_id for o in found.offers] == ["1", "3"]
    (log,) = writer.logs
    assert log.notices == (RunNotice.OFFER_NOT_LOADED,)
    assert [p.linkedin_id for p in log.pages if p.kind is PageKind.OFFER] == ["1", "3"]
    assert page.calls.count("read_offer_detail") == 2
    assert log.result is RunResult.COMPLETED


def test_offer_card_not_found_is_skipped_with_notice():
    page = FakeSearchPage(
        cards=[(offer(1), offer(2))], open_failures={"1": "offer_card_not_found"}
    )
    search, command, run, _, writer = build(page)

    found = execute(search, command, run)

    assert page.opened == ["1", "2"]
    assert [o.linkedin_id for o in found.offers] == ["2"]
    (log,) = writer.logs
    assert log.notices == (RunNotice.OFFER_CARD_NOT_FOUND,)
    assert log.result is RunResult.COMPLETED


def test_skipped_offer_skips_reading_and_reading_pause():
    page = FakeSearchPage(cards=[(offer(1),)], open_failures={"1": "offer_not_loaded"})
    search, command, run, _, _ = build(page)

    execute(search, command, run)

    assert page.calls[-2:] == ["open_offer", "read_signal"]
    assert "read_offer_detail" not in page.calls
    assert len(page.pauses) == 4


def test_signal_after_failed_opening_stops_without_notice():
    page = FakeSearchPage(
        cards=[(offer(1), offer(2))],
        signals=SIGNALS_BEFORE_CARDS + [detected()],
        open_failures={"1": "offer_not_loaded"},
    )
    search, command, run, store, writer = build(page)

    with pytest.raises(DomainError) as raised:
        execute(search, command, run)

    assert raised.value.code == "run.emergency_stop.captcha"
    assert page.opened == ["1"]
    (lock,) = store.locks
    assert lock.signal is EmergencySignal.CAPTCHA
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.signal is EmergencySignal.CAPTCHA
    assert log.notices == ()


def test_skipped_offer_counts_in_the_budget():
    prior = VolumeBudget(DailyLimits(3, 30, 3), offers_opened=28)
    page = FakeSearchPage(
        cards=[(offer(1), offer(2), offer(3))], open_failures={"1": "offer_not_loaded"}
    )
    search, command, run, _, _ = build(page, prior=prior)

    found = execute(search, command, run)

    assert page.opened == ["1", "2"]
    assert [o.linkedin_id for o in found.offers] == ["2"]
    assert found.budget.offers_opened == 30


def test_skip_notice_has_no_offer_id_url_or_text(tmp_path):
    skipped = offer(int(SKIPPED_ID))
    page = FakeSearchPage(
        cards=[(skipped, offer(2))], open_failures={SKIPPED_ID: "offer_not_loaded"}
    )
    search, command, run, _, writer = build(page)

    execute(search, command, run)

    (log,) = writer.logs
    RunLogFile(tmp_path).write(log)
    (written,) = tmp_path.glob("*.json")
    text = written.read_text(encoding="utf-8")
    assert json.loads(text)["notices"] == ["offer_not_loaded"]
    for needle in (SKIPPED_ID, skipped.url, skipped.title):
        assert needle not in text


@pytest.mark.parametrize("where", ["open_offer", "read_offer_detail"])
def test_other_opening_error_fails_the_run_without_notice(where):
    class OtherError(Exception):
        reason = "other_failure"

    page = FakeSearchPage(
        cards=[(offer(1), offer(2))],
        **{"open_error" if where == "open_offer" else "detail_error": OtherError("x")},
    )
    search, command, run, _, writer = build(page)

    with pytest.raises(OtherError):
        execute(search, command, run)

    assert page.opened == ["1"]
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.error == "other_failure"
    assert log.notices == ()


def test_all_offers_failing_continue_with_next_search():
    page = FakeSearchPage(
        cards=[(offer(1), offer(2)), (offer(3),)],
        open_failures={
            "1": "offer_not_loaded",
            "2": "offer_card_not_found",
            "3": "offer_not_loaded",
        },
    )
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, writer = build(page, searches=searches)

    found = execute(search, command, run)

    assert found.offers == ()
    assert found.budget.searches == 2
    assert found.budget.offers_opened == 3
    (log,) = writer.logs
    assert log.result is RunResult.COMPLETED
    assert log.notices == (
        RunNotice.OFFER_NOT_LOADED,
        RunNotice.OFFER_CARD_NOT_FOUND,
        RunNotice.OFFER_NOT_LOADED,
    )


def test_failed_opening_that_exhausts_budget_stops_searching():
    prior = VolumeBudget(DailyLimits(3, 30, 3), offers_opened=29)
    page = FakeSearchPage(
        cards=[(offer(1), offer(2)), (offer(3),)],
        open_failures={"1": "offer_not_loaded"},
    )
    searches = Searches((TITLE_A, TITLE_B), (), ())
    search, command, run, _, writer = build(page, searches=searches, prior=prior)

    found = execute(search, command, run)

    assert page.opened == ["1"]
    assert page.calls.count("open_jobs_page") == 1
    assert found.offers == ()
    assert found.budget.offers_opened == 30
    assert writer.logs[0].result is RunResult.COMPLETED


def test_signal_read_error_after_failed_opening_fails_the_run():
    class SignalReadError(Exception):
        reason = "signal_read_failed"

    class BrokenSignalPage(FakeSearchPage):
        async def read_signal(self):
            result = await super().read_signal()
            if self.opened and self.calls[-2] == "open_offer":
                raise SignalReadError("fijo")
            return result

    page = BrokenSignalPage(
        cards=[(offer(1), offer(2))], open_failures={"1": "offer_not_loaded"}
    )
    search, command, run, store, writer = build(page)

    with pytest.raises(SignalReadError):
        execute(search, command, run)

    assert page.opened == ["1"]
    assert store.locks == []
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.error == "signal_read_failed"
    assert log.notices == ()


class StepError(SearchFailedError):
    def __init__(self, reason):
        super().__init__("fijo")
        self.reason = reason


class SecondSearchFailsPage(FakeSearchPage):
    """Falla en `pick_location` de la segunda búsqueda; `signal_after` da una señal tras el fallo."""

    def __init__(self, error, signal_after=None, signal_error=None, **kwargs):
        super().__init__(**kwargs)
        self.error = error
        self.signal_after = signal_after
        self.signal_error = signal_error
        self.failed = False

    async def pick_location(self, location, plan):
        await super().pick_location(location, plan)
        if self.calls.count("open_jobs_page") == 2:
            self.failed = True
            raise self.error

    async def read_signal(self):
        result = await super().read_signal()
        if self.failed:
            if self.signal_error is not None:
                raise self.signal_error
            return self.signal_after
        return result


TWO_SEARCHES = Searches((TITLE_A, TITLE_B), (CITY_X,), ())


def test_failed_search_after_offers_keeps_them_with_notice():
    page = SecondSearchFailsPage(
        StepError("location_mismatch"), cards=[(offer(1), offer(2))]
    )
    search, command, run, store, writer = build(page, searches=TWO_SEARCHES)

    found = execute(search, command, run)

    assert [o.linkedin_id for o in found.offers] == ["1", "2"]
    assert page.calls.count("open_jobs_page") == 2
    assert store.locks == []
    (log,) = writer.logs
    assert log.result is RunResult.COMPLETED
    assert log.notices == (RunNotice.LOCATION_MISMATCH,)


def test_failed_search_stops_further_searches():
    searches = Searches((TITLE_A, TITLE_B, "tercer titulo"), (CITY_X,), ())
    page = SecondSearchFailsPage(StepError("location_mismatch"), cards=[(offer(1),)])
    search, command, run, _, _ = build(page, limits=(3, 30, 3), searches=searches)

    execute(search, command, run)

    assert page.calls.count("open_jobs_page") == 2


@pytest.mark.parametrize(
    ("reason", "notice"),
    [
        ("search_box_not_found", RunNotice.SEARCH_BOX_NOT_FOUND),
        ("results_not_loaded", RunNotice.RESULTS_NOT_LOADED),
        ("location_filter_not_found", RunNotice.LOCATION_FILTER_NOT_FOUND),
        ("location_mismatch", RunNotice.LOCATION_MISMATCH),
        ("date_filter_not_found", RunNotice.DATE_FILTER_NOT_FOUND),
    ],
)
def test_failed_search_notice_value_is_the_reason(reason, notice):
    page = SecondSearchFailsPage(StepError(reason), cards=[(offer(1),)])
    search, command, run, _, writer = build(page, searches=TWO_SEARCHES)

    execute(search, command, run)

    assert notice.value == reason
    assert writer.logs[0].notices == (notice,)


def test_failed_search_without_offers_fails_the_run():
    class FirstSearchFailsPage(FakeSearchPage):
        async def pick_location(self, location, plan):
            await super().pick_location(location, plan)
            raise StepError("location_mismatch")

    page = FirstSearchFailsPage()
    search, command, run, store, writer = build(page, searches=TWO_SEARCHES)

    with pytest.raises(StepError):
        execute(search, command, run)

    assert page.calls.count("open_jobs_page") == 1
    assert store.locks == []
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.error == "location_mismatch"
    assert log.notices == ()


def test_failed_search_after_only_excluded_offers_fails_the_run():
    page = SecondSearchFailsPage(
        StepError("location_mismatch"),
        cards=[(offer(1, company=EXCLUDED_COMPANY),)],
    )
    search, command, run, _, writer = build(page, searches=TWO_SEARCHES)

    with pytest.raises(StepError):
        execute(search, command, run)

    assert writer.logs[0].result is RunResult.FAILED
    assert writer.logs[0].notices == ()


def test_signal_after_failed_step_stops_without_notice():
    page = SecondSearchFailsPage(
        StepError("location_mismatch"),
        signal_after=detected(),
        cards=[(offer(1),)],
    )
    search, command, run, store, writer = build(page, searches=TWO_SEARCHES)

    with pytest.raises(DomainError) as raised:
        execute(search, command, run)

    assert raised.value.code == "run.emergency_stop.captcha"
    (lock,) = store.locks
    assert lock.signal is EmergencySignal.CAPTCHA
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.notices == ()


def test_technical_error_after_offers_fails_the_run():
    class TechnicalError(Exception):
        reason = "location_mismatch"

    page = SecondSearchFailsPage(TechnicalError("x"), cards=[(offer(1),)])
    search, command, run, _, writer = build(page, searches=TWO_SEARCHES)

    with pytest.raises(TechnicalError):
        execute(search, command, run)

    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.notices == ()


def test_unmapped_search_reason_after_offers_fails_the_run():
    page = SecondSearchFailsPage(StepError("other_reason"), cards=[(offer(1),)])
    search, command, run, _, writer = build(page, searches=TWO_SEARCHES)

    with pytest.raises(StepError):
        execute(search, command, run)

    assert writer.logs[0].result is RunResult.FAILED
    assert writer.logs[0].notices == ()


def test_signal_read_error_after_failed_step_fails_the_run():
    class SignalReadError(Exception):
        reason = "signal_read_failed"

    page = SecondSearchFailsPage(
        StepError("location_mismatch"),
        signal_error=SignalReadError("fijo"),
        cards=[(offer(1),)],
    )
    search, command, run, store, writer = build(page, searches=TWO_SEARCHES)

    with pytest.raises(SignalReadError):
        execute(search, command, run)

    assert store.locks == []
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.error == "signal_read_failed"
    assert log.notices == ()


def test_failed_search_counts_in_the_returned_budget():
    page = SecondSearchFailsPage(
        StepError("location_mismatch"), cards=[(offer(1), offer(2))]
    )
    search, command, run, _, _ = build(page, searches=TWO_SEARCHES)

    found = execute(search, command, run)

    assert found.budget.searches == 2
    assert found.budget.offers_opened == 2


def test_failed_search_notice_has_only_the_reason(tmp_path):
    first = offer(4242)
    page = SecondSearchFailsPage(StepError("location_mismatch"), cards=[(first,)])
    search, command, run, _, writer = build(page, searches=TWO_SEARCHES)

    execute(search, command, run)

    (log,) = writer.logs
    RunLogFile(tmp_path).write(log)
    (written,) = tmp_path.glob("*.json")
    text = written.read_text(encoding="utf-8")
    assert json.loads(text)["notices"] == ["location_mismatch"]
    assert [p["kind"] for p in json.loads(text)["pages"]].count("offer") == 1
    for needle in (CITY_X, TITLE_A, TITLE_B, first.url, first.title):
        assert needle not in text
