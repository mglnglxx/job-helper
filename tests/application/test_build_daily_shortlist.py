import asyncio
import dataclasses
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from job_helper.application import build_daily_shortlist as shortlist_module
from job_helper.application.build_daily_shortlist import (
    SHORTLIST_SIZE,
    BuildDailyShortlist,
    DailyShortlist,
    make_build_daily_shortlist,
)
from job_helper.application.ports import OfferDetail
from job_helper.application.run_log import RunResult
from job_helper.application.search_offers import (
    FoundOffers,
    SearchOffers,
    make_search_offers,
)
from job_helper.application.start_run import make_start_run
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
from job_helper.domain.emergency_stop import EmergencySignal
from job_helper.domain.job_offer import JobOffer, Modality, Seniority
from job_helper.domain.offer_scoring import score_offer
from job_helper.domain.profile_terms import extract_stack_terms
from job_helper.domain.volume_budget import VolumeBudget
from job_helper.infrastructure.storage.offer_state_store import SqliteOfferStateStore
from job_helper.infrastructure.storage.run_log_file import RunLogFile
from job_helper.shared.errors import DomainError

T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
TERMS = ("alfa", "beta", "gamma", "delta", "epsilon", "zeta")
PROFILE = "### Lo que domino\n\n" + ", ".join(TERMS) + ".\n"
DELAY = 4.5
CONTACT = "Marta Ejemplo Vega"


class FakeLockStore:
    def __init__(self, locked=False):
        self.locked = locked
        self.locks = []

    def is_locked(self):
        return self.locked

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


class FakeProfile:
    def __init__(self, calls, text=PROFILE, error=None):
        self.calls = calls
        self.text = text
        self.error = error

    def read_profile(self):
        self.calls.append("read_profile")
        if self.error:
            raise self.error
        return self.text


class FakeState:
    def __init__(self, calls, known=frozenset(), load_error=None, mark_error=None):
        self.calls = calls
        self.known = frozenset(known)
        self.load_error = load_error
        self.mark_error = mark_error
        self.seen = []

    def load_known_ids(self):
        self.calls.append("load_known_ids")
        if self.load_error:
            raise self.load_error
        return self.known

    def mark_seen(self, linkedin_id):
        self.calls.append("mark_seen")
        if self.mark_error:
            raise self.mark_error
        self.seen.append(linkedin_id)

    def mark_rejected(self, linkedin_id):
        raise AssertionError("no se rechaza")

    def mark_applied(self, linkedin_id):
        raise AssertionError("no se aplica")


def make_criteria(threshold=50, searches=None):
    return Criteria(
        searches=searches or Searches(("ingeniero python",), ("zaragoza",), ()),
        daily_limits=DailyLimits(3, 30, 3),
        scoring=Scoring(
            fit_threshold=threshold,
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
            description_keywords=(),
            technologies=(),
            required_languages=(),
            seniority=(),
            companies=(),
            sectors=(),
            contract_types=(),
        ),
        rules=Rules(missing_salary_does_not_penalize=True, trust_signals=()),
        accepted_languages=("Español",),
    )


def offer(n, matched=0, contact=None):
    return JobOffer(
        linkedin_id=str(n),
        title=f"Titulo {n}",
        company="Empresa",
        modality=Modality.UNKNOWN,
        description=" ".join(TERMS[:matched]),
        url=f"https://www.linkedin.com/jobs/view/{n}",
        hiring_contact=contact,
    )


def total_of(matched):
    terms = extract_stack_terms(PROFILE)
    return score_offer(offer(0, matched), make_criteria(), terms, T0.date()).total


class FakeSearch:
    """Búsqueda doble: anota el comando y devuelve las ofertas dadas o lanza."""

    def __init__(self, calls, offers=(), error=None):
        self.calls = calls
        self.offers = tuple(offers)
        self.error = error
        self.commands = []

    def __call__(self, run):
        async def search(command: SearchOffers):
            self.calls.append("search")
            self.commands.append(command)
            if self.error:
                raise self.error
            return FoundOffers(self.offers, command.budget)

        return search


class Harness:
    def __init__(self, *, offers=(), known=(), search_error=None, locked=False, **kw):
        self.calls = []
        self.lock_store = FakeLockStore(locked)
        self.writer = FakeLogWriter()
        real_start_run = make_start_run(
            lock_store=self.lock_store, log_writer=self.writer, clock=SequenceClock()
        )

        def start_run(command):
            self.calls.append("start_run")
            return real_start_run(command)

        self.profile = FakeProfile(self.calls, **kw.pop("profile", {}))
        self.state = FakeState(self.calls, known, **kw)
        self.search = FakeSearch(self.calls, offers, search_error)
        self.waits = []

        def wait(seconds):
            self.calls.append("wait")
            self.waits.append(seconds)

        self.use_case = make_build_daily_shortlist(
            start_run=start_run,
            search_offers=self.search,
            profile_source=self.profile,
            offer_state=self.state,
            clock=SequenceClock(),
            wait=wait,
        )

    def run(self, criteria=None):
        command = BuildDailyShortlist(criteria or make_criteria())
        return asyncio.run(self.use_case(command))


@pytest.fixture(autouse=True)
def fixed_delay(monkeypatch):
    monkeypatch.setattr(shortlist_module, "start_delay", lambda: DELAY)


def eight_offers():
    # (id, términos coincidentes): 2 y 7 quedan bajo el umbral; 3 y 8 empatan.
    matches = [(1, 1), (2, 4), (3, 6), (4, 5), (5, 5), (6, 0), (7, 3), (8, 6)]
    return [offer(n, m) for n, m in matches]


def threshold_for(matched):
    return make_criteria(threshold=total_of(matched))


def test_shortlist_returns_five_ordered_by_total_with_ties_by_opening_order():
    harness = Harness(offers=eight_offers())

    result = harness.run(threshold_for(3))

    assert isinstance(result, DailyShortlist)
    assert SHORTLIST_SIZE == 5
    assert [item.offer.linkedin_id for item in result.offers] == [
        "3",
        "8",
        "4",
        "5",
        "2",
    ]
    totals = [item.score.total for item in result.offers]
    assert totals == sorted(totals, reverse=True)
    assert totals[0] == totals[1]
    assert totals[2] == totals[3]


def test_shortlist_drops_offers_below_threshold_and_keeps_the_one_at_threshold():
    offers = [offer(1, 1), offer(2, 3), offer(3, 0), offer(4, 5)]
    harness = Harness(offers=offers)
    criteria = threshold_for(3)

    result = harness.run(criteria)

    assert [item.offer.linkedin_id for item in result.offers] == ["4", "2"]
    assert result.offers[-1].score.total == criteria.scoring.fit_threshold
    assert all(
        item.score.total >= criteria.scoring.fit_threshold for item in result.offers
    )


def test_shortlist_items_carry_offer_and_six_subscores_and_total():
    harness = Harness(offers=[offer(1, 6)])
    criteria = make_criteria()

    (item,) = harness.run(criteria).offers

    expected = score_offer(
        harness.search.offers[0], criteria, extract_stack_terms(PROFILE), T0.date()
    )
    assert item.offer is harness.search.offers[0]
    assert item.score == expected
    assert {f.name for f in dataclasses.fields(item.score)} == {
        "stack_fit",
        "seniority",
        "modality_and_location",
        "salary",
        "company_trust",
        "company_size",
        "total",
    }


def test_shortlist_is_empty_when_nothing_reaches_threshold():
    harness = Harness(offers=[offer(1, 0), offer(2, 1)])

    result = harness.run(make_criteria(threshold=100))

    assert result.offers == ()
    assert harness.state.seen == ["1", "2"]


def test_shortlist_is_empty_when_search_returns_no_offers():
    harness = Harness(offers=[])

    assert harness.run().offers == ()
    assert harness.state.seen == []


def test_all_returned_offers_are_marked_seen():
    harness = Harness(offers=eight_offers())

    result = harness.run(threshold_for(3))

    assert harness.state.seen == [str(n) for n in range(1, 9)]
    assert len(result.offers) == 5


def test_known_ids_are_passed_as_seen():
    known = {"10", "11", "12"}
    harness = Harness(offers=[offer(1, 6)], known=known)

    harness.run()

    (command,) = harness.search.commands
    assert command.seen_ids == frozenset(known)
    assert command.criteria == make_criteria()
    assert command.budget == VolumeBudget(make_criteria().daily_limits)


class FakeSearchPage:
    def __init__(self, cards, details=None, signals=()):
        self.cards = tuple(cards)
        self.details = details or {}
        self.signals = list(signals)
        self.opened = []
        self.reads = 0

    async def open_jobs_page(self):
        pass

    async def read_signal(self):
        index = self.reads
        self.reads += 1
        return self.signals[index] if index < len(self.signals) else None

    async def type_title(self, plan):
        pass

    async def type_location(self, plan):
        pass

    async def submit_search(self):
        pass

    async def pause(self, seconds):
        pass

    async def scroll_results(self, pauses):
        pass

    async def read_job_cards(self):
        return self.cards

    async def open_offer(self, linkedin_id):
        self.opened.append(linkedin_id)

    async def read_offer_detail(self):
        return self.details.get(self.opened[-1], OfferDetail(""))


def real_search(page):
    def factory(run):
        return make_search_offers(search_page=page, run=run, rng=random.Random(7))

    return factory


def with_real_search(page, state, lock_store=None, writer=None, start_run=None):
    return make_build_daily_shortlist(
        start_run=start_run
        or make_start_run(
            lock_store=lock_store or FakeLockStore(),
            log_writer=writer or FakeLogWriter(),
            clock=SequenceClock(),
        ),
        search_offers=real_search(page),
        profile_source=FakeProfile([]),
        offer_state=state,
        clock=SequenceClock(),
        wait=lambda seconds: None,
    )


def test_known_ids_are_not_opened_by_the_search():
    cards = [offer(n) for n in (1, 2, 3, 4)]
    page = FakeSearchPage(cards)
    state = FakeState([], known={"1", "2", "3"})
    use_case = with_real_search(page, state)

    asyncio.run(use_case(BuildDailyShortlist(make_criteria())))

    assert page.opened == ["4"]
    assert state.seen == ["4"]


def test_steps_order_and_single_start_delay():
    harness = Harness(offers=[offer(1, 6)])

    harness.run()

    assert harness.calls == [
        "start_run",
        "read_profile",
        "load_known_ids",
        "wait",
        "search",
        "mark_seen",
    ]
    assert harness.waits == [DELAY]
    (log,) = harness.writer.logs
    assert log.paused_seconds == DELAY
    assert log.result is RunResult.COMPLETED


def test_locked_run_propagates_error_without_lists_or_marks():
    harness = Harness(offers=[offer(1, 6)], locked=True)

    with pytest.raises(DomainError) as info:
        harness.run()

    assert info.value.code == "run.emergency_stop.locked"
    assert harness.calls == ["start_run"]
    assert harness.state.seen == []
    assert harness.writer.logs[0].result is RunResult.LOCKED


@pytest.mark.parametrize(
    "signal",
    [EmergencySignal.CAPTCHA, EmergencySignal.UNUSUAL_ACTIVITY],
)
def test_emergency_stop_during_search_propagates_without_marks(signal):
    page = FakeSearchPage([offer(1), offer(2)], signals=[None, None, signal])
    state = FakeState([])
    lock_store = FakeLockStore()
    writer = FakeLogWriter()
    use_case = with_real_search(page, state, lock_store, writer)

    with pytest.raises(DomainError) as info:
        asyncio.run(use_case(BuildDailyShortlist(make_criteria())))

    assert info.value.code.startswith("run.emergency_stop.")
    assert state.seen == []
    assert len(lock_store.locks) == 1
    assert writer.logs[0].result is RunResult.STOPPED


def test_search_failure_propagates_as_is_without_marks():
    boom = RuntimeError("boom")
    harness = Harness(offers=[offer(1, 6)], search_error=boom)

    with pytest.raises(RuntimeError) as info:
        harness.run()

    assert info.value is boom
    assert harness.state.seen == []
    assert harness.writer.logs[0].result is RunResult.FAILED


def test_profile_error_propagates_before_state_and_search():
    from job_helper.infrastructure.storage.profile_file import ProfileFileError

    error = ProfileFileError(Path("profile.md"), "not_found")
    harness = Harness(offers=[offer(1, 6)], profile={"error": error})

    with pytest.raises(ProfileFileError) as info:
        harness.run()

    assert info.value is error
    assert harness.calls == ["start_run", "read_profile"]
    assert harness.writer.logs[0].result is RunResult.FAILED


def test_state_value_error_propagates_without_search():
    error = ValueError("estado no valido")
    harness = Harness(offers=[offer(1, 6)], load_error=error)

    with pytest.raises(ValueError) as info:
        harness.run()

    assert info.value is error
    assert "search" not in harness.calls
    assert harness.state.seen == []


def test_hiring_contact_not_written(tmp_path: Path):
    cards = [offer(n) for n in (1, 2)]
    details = {
        "1": OfferDetail(" ".join(TERMS), hiring_contact=CONTACT),
        "2": OfferDetail("sin coincidencias", hiring_contact=CONTACT),
    }
    page = FakeSearchPage(cards, details)
    state_file = tmp_path / "data" / "offer-state.sqlite"
    state = SqliteOfferStateStore(state_file, clock=SequenceClock())
    start_run = make_start_run(
        lock_store=FakeLockStore(),
        log_writer=RunLogFile(tmp_path / "data" / "runs"),
        clock=SequenceClock(),
    )
    use_case = with_real_search(page, state, start_run=start_run)

    result = asyncio.run(use_case(BuildDailyShortlist(make_criteria())))

    assert [item.offer.hiring_contact for item in result.offers] == [CONTACT]
    assert state_file.is_file()
    assert list((tmp_path / "data" / "runs").glob("*.json"))
    for path in (tmp_path / "data").rglob("*"):
        if path.is_file():
            assert CONTACT.encode() not in path.read_bytes()
            assert b"Marta" not in path.read_bytes()
