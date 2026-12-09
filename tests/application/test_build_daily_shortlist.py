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
from job_helper.application.ports import (
    OfferDetail,
    OfferMemoryRecord,
    SearchFailedError,
)
from job_helper.application.run_log import RunNotice, RunResult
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
from job_helper.domain.emergency_stop import (
    EmergencyDetection,
    EmergencySignal,
    SignalOrigin,
)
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


class FakeMemory:
    """Memoria doble: anota sus llamadas y falla en la llamada número fail_on."""

    def __init__(self, calls, fail_on=None, error=None):
        self.calls = calls
        self.fail_on = fail_on
        self.error = error or RuntimeError("memoria caida")
        self.profiles = []
        self.records = []
        self.count = 0

    def _tick(self):
        self.count += 1
        if self.count == self.fail_on:
            raise self.error

    def save_profile(self, profile):
        self.calls.append("save_profile")
        self._tick()
        self.profiles.append(profile)

    def save_offer(self, record):
        self.calls.append("save_offer")
        self._tick()
        self.records.append(record)

    def forget_offers_saved_before(self, cutoff):
        raise AssertionError("no se olvida")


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
    def __init__(
        self, *, offers=(), known=(), search_error=None, locked=False, memory=None, **kw
    ):
        memory = memory or {}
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
        self.memory = FakeMemory(self.calls, **memory)
        self.waits = []

        def wait(seconds):
            self.calls.append("wait")
            self.waits.append(seconds)

        self.use_case = make_build_daily_shortlist(
            start_run=start_run,
            search_offers=self.search,
            profile_source=self.profile,
            offer_state=self.state,
            memory=self.memory,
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

    def check_locations(self, locations):
        pass

    async def type_query(self, plan):
        pass

    async def submit_search(self):
        pass

    async def pick_location(self, location, plan):
        pass

    async def filter_last_24_hours(self):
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


def with_real_search(
    page, state, lock_store=None, writer=None, start_run=None, *, memory=None
):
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
        memory=memory or FakeMemory([]),
        clock=SequenceClock(),
        wait=lambda seconds: None,
    )


class StepError(SearchFailedError):
    reason = "location_mismatch"


class FailingLocationPage(FakeSearchPage):
    """Falla en `pick_location` de la búsqueda número `fails_on`; `signal_after` da señal tras el fallo."""

    def __init__(self, cards, fails_on, details=None, signal_after=None):
        super().__init__(cards, details)
        self.fails_on = fails_on
        self.signal_after = signal_after
        self.jobs_pages = 0
        self.failed = False

    async def open_jobs_page(self):
        self.jobs_pages += 1

    async def pick_location(self, location, plan):
        if self.jobs_pages == self.fails_on:
            self.failed = True
            raise StepError("fijo")

    async def read_signal(self):
        result = await super().read_signal()
        if self.failed and self.signal_after is not None:
            return self.signal_after
        return result


TWO_SEARCHES = Searches(("ingeniero python", "analista datos"), ("zaragoza",), ())
GOOD_DETAIL = OfferDetail(" ".join(TERMS[:6]))


def test_shortlist_scores_and_remembers_title_and_company_from_detail():
    card = dataclasses.replace(offer(1), title="")
    detail = OfferDetail("", title=f"Ingeniera {TERMS[0]}", company="Empresa Ficticia")
    page = FakeSearchPage([card], details={card.linkedin_id: detail})
    memory = FakeMemory([])
    use_case = with_real_search(page, FakeState([]), memory=memory)

    result = asyncio.run(use_case(BuildDailyShortlist(make_criteria(threshold=1))))

    (listed,) = result.offers
    assert listed.score.stack_fit == 17
    assert (listed.offer.title, listed.offer.company) == (detail.title, detail.company)
    (record,) = memory.records
    assert (record.title, record.company) == (detail.title, detail.company)
    assert record.total_score == listed.score.total


def test_failed_second_search_builds_the_list_from_the_first():
    page = FailingLocationPage(
        [offer(1), offer(2)], fails_on=2, details={"1": GOOD_DETAIL, "2": GOOD_DETAIL}
    )
    state = FakeState([])
    writer = FakeLogWriter()
    memory = FakeMemory([])
    use_case = make_build_daily_shortlist(
        start_run=make_start_run(
            lock_store=FakeLockStore(), log_writer=writer, clock=SequenceClock()
        ),
        search_offers=real_search(page),
        profile_source=FakeProfile([]),
        offer_state=state,
        memory=memory,
        clock=SequenceClock(),
        wait=lambda seconds: None,
    )

    result = asyncio.run(
        use_case(BuildDailyShortlist(make_criteria(searches=TWO_SEARCHES)))
    )

    assert [item.offer.linkedin_id for item in result.offers] == ["1", "2"]
    assert state.seen == ["1", "2"]
    assert [r.linkedin_id for r in memory.records] == ["1", "2"]
    assert page.jobs_pages == 2
    (log,) = writer.logs
    assert log.result is RunResult.COMPLETED
    assert log.notices == (RunNotice.LOCATION_MISMATCH,)


def test_failed_first_search_has_no_list_and_no_marks():
    page = FailingLocationPage([offer(1)], fails_on=1)
    state = FakeState([])
    writer = FakeLogWriter()
    use_case = with_real_search(page, state, writer=writer)

    with pytest.raises(StepError):
        asyncio.run(use_case(BuildDailyShortlist(make_criteria(searches=TWO_SEARCHES))))

    assert state.seen == []
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.error == "location_mismatch"


def test_signal_in_second_search_stops_without_list():
    captcha = EmergencyDetection(
        EmergencySignal.CAPTCHA, "captcha", SignalOrigin.IFRAME
    )
    page = FailingLocationPage(
        [offer(1)],
        fails_on=2,
        details={"1": GOOD_DETAIL},
        signal_after=captcha,
    )
    state = FakeState([])
    lock_store = FakeLockStore()
    writer = FakeLogWriter()
    use_case = with_real_search(page, state, lock_store, writer)

    with pytest.raises(DomainError) as info:
        asyncio.run(use_case(BuildDailyShortlist(make_criteria(searches=TWO_SEARCHES))))

    assert info.value.code == "run.emergency_stop.captcha"
    assert state.seen == []
    assert len(lock_store.locks) == 1
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.notices == ()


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
        "save_profile",
        "load_known_ids",
        "wait",
        "search",
        "save_offer",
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
    page = FakeSearchPage(
        [offer(1), offer(2)],
        signals=[
            None,
            None,
            EmergencyDetection(signal, "captcha", SignalOrigin.IFRAME),
        ],
    )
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


def test_steps_order_saves_profile_and_offers_before_marking_seen():
    harness = Harness(offers=[offer(1, 6), offer(2, 0), offer(3, 4)])

    harness.run()

    assert harness.calls == [
        "start_run",
        "read_profile",
        "save_profile",
        "load_known_ids",
        "wait",
        "search",
        "save_offer",
        "save_offer",
        "save_offer",
        "mark_seen",
        "mark_seen",
        "mark_seen",
    ]
    assert harness.memory.profiles == [PROFILE]
    assert [r.linkedin_id for r in harness.memory.records] == ["1", "2", "3"]


def test_memory_records_carry_total_and_today():
    harness = Harness(offers=[offer(1, 6), offer(2, 0), offer(3, 4)])
    criteria = make_criteria()
    terms = extract_stack_terms(PROFILE)

    harness.run(criteria)

    for found, record in zip(harness.search.offers, harness.memory.records):
        assert record == OfferMemoryRecord(
            linkedin_id=found.linkedin_id,
            title=found.title,
            company=found.company,
            url=found.url,
            description=found.description,
            total_score=score_offer(found, criteria, terms, T0.date()).total,
            saved_on=T0.date(),
        )
    totals = [r.total_score for r in harness.memory.records]
    assert min(totals) < criteria.scoring.fit_threshold <= max(totals)


def test_no_offers_saves_profile_only_and_marks_nothing():
    harness = Harness(offers=[])

    harness.run()

    assert harness.calls == [
        "start_run",
        "read_profile",
        "save_profile",
        "load_known_ids",
        "wait",
        "search",
    ]
    assert harness.memory.profiles == [PROFILE]
    assert harness.memory.records == []
    assert harness.state.seen == []


def test_memory_failure_on_profile_skips_search_and_marks_nothing():
    boom = RuntimeError("perfil no guardado")
    harness = Harness(offers=[offer(1, 6)], memory={"fail_on": 1, "error": boom})

    with pytest.raises(RuntimeError) as info:
        harness.run()

    assert info.value is boom
    assert harness.calls == ["start_run", "read_profile", "save_profile"]
    assert "search" not in harness.calls
    assert harness.state.seen == []
    (log,) = harness.writer.logs
    assert log.result is RunResult.FAILED
    assert log.error


def test_memory_failure_on_second_offer_marks_nothing_seen():
    boom = RuntimeError("oferta no guardada")
    harness = Harness(
        offers=[offer(1, 6), offer(2, 4), offer(3, 2)],
        memory={"fail_on": 3, "error": boom},
    )

    with pytest.raises(RuntimeError) as info:
        harness.run()

    assert info.value is boom
    assert harness.calls.count("save_offer") == 2
    assert "mark_seen" not in harness.calls
    assert harness.state.seen == []
    (log,) = harness.writer.logs
    assert log.result is RunResult.FAILED
    assert log.error


def test_hiring_contact_not_sent_to_memory():
    offers = [offer(1, 6, contact=CONTACT), offer(2, 0, contact=CONTACT)]
    harness = Harness(offers=offers)

    harness.run()

    assert len(harness.memory.records) == 2
    assert "hiring_contact" not in {
        f.name for f in dataclasses.fields(OfferMemoryRecord)
    }
    for text in [*harness.memory.profiles, *map(repr, harness.memory.records)]:
        assert CONTACT not in text
        assert "Marta" not in text
    for record in harness.memory.records:
        assert CONTACT not in {
            getattr(record, f.name) for f in dataclasses.fields(record)
        }
