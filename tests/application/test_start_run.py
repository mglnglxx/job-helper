import asyncio
from dataclasses import fields
from datetime import UTC, datetime, timedelta

import pytest

from job_helper.application.run_log import PageKind, RunNotice, RunResult
from job_helper.application.start_run import StartRun, make_start_run
from job_helper.domain.criteria import DailyLimits
from job_helper.domain.emergency_stop import (
    EmergencyDetection,
    EmergencySignal,
    SignalOrigin,
)
from job_helper.domain.errors import domain_error
from job_helper.domain.volume_budget import VolumeBudget
from job_helper.shared.errors import DomainError

T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)


class FakeLockStore:
    def __init__(self, locked=False, lock_error=None):
        self.locked = locked
        self.lock_error = lock_error
        self.locks = []

    def is_locked(self):
        return self.locked

    def lock(self, lock):
        if self.lock_error is not None:
            raise self.lock_error
        self.locks.append(lock)


class FakeLogWriter:
    def __init__(self, error=None):
        self.error = error
        self.logs = []

    def write(self, log):
        if self.error is not None:
            raise self.error
        self.logs.append(log)


class SequenceClock:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        value = T0 + timedelta(seconds=self.calls)
        self.calls += 1
        return value


class ReasonError(Exception):
    reason = "some_reason"


def build(lock_store=None, log_writer=None, limits=(5, 50, 5)):
    lock_store = lock_store or FakeLockStore()
    log_writer = log_writer or FakeLogWriter()
    start_run = make_start_run(
        lock_store=lock_store, log_writer=log_writer, clock=SequenceClock()
    )
    command = StartRun(VolumeBudget(DailyLimits(*limits)))
    return start_run, command, lock_store, log_writer


def test_completed_run_logs_pages_times_and_limits():
    start_run, command, _, writer = build()

    with start_run(command) as run:
        run.page_visited(PageKind.SEARCH)
        run.page_visited(PageKind.OFFER, "111")
        run.page_visited(PageKind.OFFER, "222")
        run.page_visited(PageKind.PROFILE)
        run.paused(1.5)
        run.paused(2.0)

    (log,) = writer.logs
    assert log.run_id == run.run_id
    assert log.result is RunResult.COMPLETED
    assert log.signal is None
    assert (log.signal_mark, log.signal_origin) == (None, None)
    assert log.error is None
    assert (
        log.limits.max_searches,
        log.limits.max_offers_opened,
        log.limits.max_profiles_visited,
    ) == (3, 30, 3)
    assert (
        log.counts.searches,
        log.counts.offers_opened,
        log.counts.profiles_visited,
    ) == (1, 2, 1)
    assert [(p.kind, p.linkedin_id) for p in log.pages] == [
        (PageKind.SEARCH, None),
        (PageKind.OFFER, "111"),
        (PageKind.OFFER, "222"),
        (PageKind.PROFILE, None),
    ]
    assert all(p.at.tzinfo is UTC for p in log.pages)
    assert [p.at for p in log.pages] == sorted(p.at for p in log.pages)
    assert log.paused_seconds == 3.5
    assert log.duration_seconds == (log.finished_at - log.started_at).total_seconds()
    assert log.duration_seconds > 0


def test_limits_reflect_configured_values_below_caps():
    start_run, command, _, writer = build(limits=(2, 10, 1))

    with start_run(command):
        pass

    limits = writer.logs[0].limits
    assert (limits.max_searches, limits.max_offers_opened) == (2, 10)
    assert limits.max_profiles_visited == 1


def detection(
    signal=EmergencySignal.CAPTCHA, mark="captcha", origin=SignalOrigin.IFRAME
):
    return EmergencyDetection(signal, mark, origin)


@pytest.mark.parametrize("signal", list(EmergencySignal))
def test_signal_stops_run_locks_and_logs(signal):
    start_run, command, store, writer = build()

    with pytest.raises(DomainError) as raised, start_run(command) as run:
        run.page_visited(PageKind.SEARCH)
        run.check_signal(detection(signal))
        pytest.fail("la ejecución debía parar")

    assert raised.value.code == f"run.emergency_stop.{signal.value}"
    (lock,) = store.locks
    assert lock.signal is signal
    assert lock.run_id == run.run_id
    assert lock.detected_at.tzinfo is UTC
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.signal is signal
    assert log.error is None
    assert [p.kind for p in log.pages] == [PageKind.SEARCH]


def test_stopped_log_keeps_signal_mark_and_origin():
    start_run, command, store, writer = build()

    with pytest.raises(DomainError), start_run(command) as run:
        run.check_signal(
            detection(EmergencySignal.CAPTCHA, "arkoselabs", SignalOrigin.IFRAME)
        )

    (log,) = writer.logs
    assert log.signal is EmergencySignal.CAPTCHA
    assert log.signal_mark == "arkoselabs"
    assert log.signal_origin is SignalOrigin.IFRAME
    (lock,) = store.locks
    assert {f.name for f in fields(lock)} == {"signal", "detected_at", "run_id"}


def test_notice_is_written_to_the_run_log():
    start_run, command, _, writer = build()

    with start_run(command) as run:
        run.notice(RunNotice.ZERO_CARDS)

    assert writer.logs[0].notices == (RunNotice.ZERO_CARDS,)


def test_run_without_notices_logs_empty_tuple():
    start_run, command, _, writer = build()

    with start_run(command) as run:
        run.page_visited(PageKind.SEARCH)

    assert writer.logs[0].notices == ()


def test_no_signal_does_not_stop():
    start_run, command, store, writer = build()

    with start_run(command) as run:
        run.check_signal(None)
        run.page_visited(PageKind.SEARCH)

    assert store.locks == []
    assert writer.logs[0].result is RunResult.COMPLETED


def test_locked_run_does_not_start_and_logs():
    store = FakeLockStore(locked=True)
    start_run, command, _, writer = build(lock_store=store)

    with pytest.raises(DomainError) as raised:
        start_run(command)

    assert raised.value.code == "run.emergency_stop.locked"
    assert store.locks == []
    (log,) = writer.logs
    assert log.result is RunResult.LOCKED
    assert log.pages == ()
    assert log.signal is None
    assert log.signal_mark is None
    assert log.signal_origin is None
    assert log.notices == ()
    assert log.error is None
    assert (log.counts.searches, log.counts.offers_opened) == (0, 0)
    assert log.duration_seconds == 0


def test_locked_run_with_log_failure_still_raises_locked():
    store = FakeLockStore(locked=True)
    start_run, command, _, _ = build(
        lock_store=store, log_writer=FakeLogWriter(error=OSError("disco"))
    )

    with pytest.raises(DomainError) as raised:
        start_run(command)

    assert raised.value.code == "run.emergency_stop.locked"
    assert any("log" in note for note in raised.value.__notes__)


def test_lock_write_failure_still_stops():
    failure = OSError("sin permiso")
    store = FakeLockStore(lock_error=failure)
    start_run, command, _, writer = build(lock_store=store)

    with pytest.raises(DomainError) as raised, start_run(command) as run:
        run.check_signal(detection(EmergencySignal.CAPTCHA))

    assert raised.value.code == "run.emergency_stop.captcha"
    assert raised.value.__cause__ is failure
    assert any("bloqueo" in note for note in raised.value.__notes__)
    (log,) = writer.logs
    assert log.result is RunResult.STOPPED
    assert log.signal is EmergencySignal.CAPTCHA
    assert log.error == "OSError"


def test_run_refuses_to_continue_after_stop():
    start_run, command, store, writer = build()

    with pytest.raises(DomainError), start_run(command) as run:
        with pytest.raises(DomainError) as first:
            run.check_signal(detection(EmergencySignal.UNUSUAL_ACTIVITY))
        assert first.value.code == "run.emergency_stop.unusual_activity"

        for action in (
            lambda: run.page_visited(PageKind.SEARCH),
            lambda: run.paused(1),
            lambda: run.notice(RunNotice.ZERO_CARDS),
            lambda: run.check_signal(detection(EmergencySignal.CAPTCHA)),
            lambda: run.check_signal(None),
        ):
            with pytest.raises(DomainError) as again:
                action()
            assert again.value.code == "run.emergency_stop.unusual_activity"
        raise first.value

    assert len(store.locks) == 1
    assert writer.logs[0].pages == ()
    assert writer.logs[0].signal is EmergencySignal.UNUSUAL_ACTIVITY


def test_run_refuses_after_stop_keeps_lock_failure_as_cause():
    failure = OSError("sin permiso")
    start_run, command, _, _ = build(lock_store=FakeLockStore(lock_error=failure))
    run = start_run(command)

    with pytest.raises(DomainError):
        run.check_signal(detection(EmergencySignal.CAPTCHA))
    with pytest.raises(DomainError) as again:
        run.page_visited(PageKind.SEARCH)

    assert again.value.code == "run.emergency_stop.captcha"
    assert again.value.__cause__ is failure


def test_log_write_failure_keeps_original_error():
    start_run, command, _, _ = build(log_writer=FakeLogWriter(error=OSError("disco")))

    with pytest.raises(KeyError) as raised, start_run(command):
        raise KeyError("original")

    assert raised.value.args == ("original",)
    assert any("log" in note for note in raised.value.__notes__)


def test_log_write_failure_without_error_raises():
    failure = OSError("disco")
    start_run, command, _, _ = build(log_writer=FakeLogWriter(error=failure))

    with pytest.raises(OSError) as raised, start_run(command):
        pass

    assert raised.value is failure


def test_invalid_page_or_pause_is_rejected():
    start_run, command, _, writer = build()

    with start_run(command) as run:
        with pytest.raises(ValueError):
            run.page_visited(PageKind.OFFER)
        with pytest.raises(ValueError):
            run.page_visited(PageKind.OFFER, "")
        with pytest.raises(ValueError):
            run.page_visited(PageKind.SEARCH, "123")
        with pytest.raises(ValueError):
            run.page_visited(PageKind.PROFILE, "123")
        with pytest.raises(ValueError):
            run.paused(-1)

    log = writer.logs[0]
    assert log.result is RunResult.COMPLETED
    assert log.pages == ()
    assert log.paused_seconds == 0


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (
            domain_error("criteria.accepted_languages", "unknown"),
            "criteria.accepted_languages.unknown",
        ),
        (ReasonError("mensaje secreto"), "some_reason"),
        (RuntimeError("mensaje secreto"), "RuntimeError"),
    ],
)
def test_failed_run_logs_error_and_reraises(exc, expected):
    start_run, command, store, writer = build()

    with pytest.raises(type(exc)) as raised, start_run(command):
        raise exc

    assert raised.value is exc
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.signal is None
    assert log.error == expected
    assert "secreto" not in (log.error or "")
    assert store.locks == []


def test_failed_run_with_not_logged_in_reason():
    class SessionError(Exception):
        reason = "not_logged_in"

    start_run, command, _, writer = build()

    with pytest.raises(SessionError), start_run(command):
        raise SessionError("x")

    assert writer.logs[0].result is RunResult.FAILED
    assert writer.logs[0].error == "not_logged_in"


@pytest.mark.parametrize("exc", [KeyboardInterrupt(), asyncio.CancelledError()])
def test_interrupted_run_logs_failed(exc):
    start_run, command, _, writer = build()

    with pytest.raises(type(exc)) as raised, start_run(command):
        raise exc

    assert raised.value is exc
    (log,) = writer.logs
    assert log.result is RunResult.FAILED
    assert log.error == type(exc).__name__


def test_runs_with_equal_clock_have_distinct_ids_by_time():
    start_run, command, _, _ = build()

    first = start_run(command)
    second = start_run(command)

    assert first.run_id != second.run_id
