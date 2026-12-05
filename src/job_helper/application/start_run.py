from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Self

from job_helper.application.ports import Clock, EmergencyLockStore, RunLogWriter
from job_helper.application.run_log import (
    PageKind,
    PageVisit,
    RunCounts,
    RunLimits,
    RunLog,
    RunNotice,
    RunResult,
)
from job_helper.domain.emergency_stop import (
    EmergencyDetection,
    EmergencyLock,
    emergency_stop_error,
    ensure_not_locked,
)
from job_helper.domain.volume_budget import VolumeBudget
from job_helper.shared.errors import DomainError


@dataclass(frozen=True, slots=True)
class StartRun:
    budget: VolumeBudget


def _error_text(exc: BaseException) -> str:
    if isinstance(exc, DomainError):
        return exc.code
    reason = getattr(exc, "reason", None)
    if isinstance(reason, str):
        return reason
    return type(exc).__name__


class ActiveRun:
    def __init__(
        self,
        *,
        run_id: str,
        started_at: datetime,
        limits: RunLimits,
        lock_store: EmergencyLockStore,
        log_writer: RunLogWriter,
        clock: Clock,
    ) -> None:
        self._run_id = run_id
        self._started_at = started_at
        self._limits = limits
        self._lock_store = lock_store
        self._log_writer = log_writer
        self._clock = clock
        self._pages: list[PageVisit] = []
        self._paused_seconds = 0.0
        self._notices: list[RunNotice] = []
        self._detection: EmergencyDetection | None = None
        self._lock_failure: Exception | None = None

    @property
    def run_id(self) -> str:
        return self._run_id

    def page_visited(self, kind: PageKind, linkedin_id: str | None = None) -> None:
        self._raise_if_stopped()
        if kind is PageKind.OFFER and not linkedin_id:
            raise ValueError("Una oferta necesita su linkedin_id")
        if kind is not PageKind.OFFER and linkedin_id is not None:
            raise ValueError("Solo una oferta lleva linkedin_id")
        self._pages.append(PageVisit(kind, self._clock(), linkedin_id))

    def paused(self, seconds: float) -> None:
        self._raise_if_stopped()
        if seconds < 0:
            raise ValueError("Una pausa no puede ser negativa")
        self._paused_seconds += seconds

    def notice(self, notice: RunNotice) -> None:
        self._raise_if_stopped()
        self._notices.append(notice)

    def check_signal(self, detection: EmergencyDetection | None) -> None:
        self._raise_if_stopped()
        if detection is None:
            return
        signal = detection.signal
        self._detection = detection
        try:
            self._lock_store.lock(EmergencyLock(signal, self._clock(), self._run_id))
        except Exception as failure:
            self._lock_failure = failure
            error = emergency_stop_error(signal)
            error.__cause__ = failure
            error.add_note("El fichero de bloqueo no se escribió.")
            raise error from failure
        raise emergency_stop_error(signal)

    def _raise_if_stopped(self) -> None:
        if self._detection is not None:
            error = emergency_stop_error(self._detection.signal)
            if self._lock_failure is not None:
                error.__cause__ = self._lock_failure
            raise error

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        finished_at = self._clock()
        detection = self._detection
        if detection is not None:
            result = RunResult.STOPPED
            error = (
                type(self._lock_failure).__name__
                if self._lock_failure is not None
                else None
            )
        elif exc is None:
            result, error = RunResult.COMPLETED, None
        else:
            result, error = RunResult.FAILED, _error_text(exc)
        kinds = [page.kind for page in self._pages]
        log = RunLog(
            run_id=self._run_id,
            started_at=self._started_at,
            finished_at=finished_at,
            duration_seconds=(finished_at - self._started_at).total_seconds(),
            limits=self._limits,
            counts=RunCounts(
                searches=kinds.count(PageKind.SEARCH),
                offers_opened=kinds.count(PageKind.OFFER),
                profiles_visited=kinds.count(PageKind.PROFILE),
            ),
            pages=tuple(self._pages),
            paused_seconds=self._paused_seconds,
            signal=detection.signal if detection is not None else None,
            signal_mark=detection.mark if detection is not None else None,
            signal_origin=detection.origin if detection is not None else None,
            notices=tuple(self._notices),
            result=result,
            error=error,
        )
        try:
            self._log_writer.write(log)
        except Exception as failure:
            if exc is None:
                raise
            exc.add_note(
                f"El log de la ejecución no se escribió ({type(failure).__name__})."
            )


def make_start_run(
    *, lock_store: EmergencyLockStore, log_writer: RunLogWriter, clock: Clock
) -> Callable[[StartRun], ActiveRun]:
    def start_run(command: StartRun) -> ActiveRun:
        now = clock()
        run_id = now.strftime("%Y%m%dT%H%M%S%fZ")
        budget = command.budget
        limits = RunLimits(
            max_searches=budget.max_searches,
            max_offers_opened=budget.max_offers_opened,
            max_profiles_visited=budget.max_profiles_visited,
        )
        locked = lock_store.is_locked()
        try:
            ensure_not_locked(locked)
        except DomainError as error:
            log = RunLog(
                run_id=run_id,
                started_at=now,
                finished_at=now,
                duration_seconds=0,
                limits=limits,
                counts=RunCounts(0, 0, 0),
                pages=(),
                paused_seconds=0,
                signal=None,
                signal_mark=None,
                signal_origin=None,
                notices=(),
                result=RunResult.LOCKED,
                error=None,
            )
            try:
                log_writer.write(log)
            except Exception as failure:  # noqa: BLE001
                error.add_note(
                    f"El log de la ejecución no se escribió ({type(failure).__name__})."
                )
            raise
        return ActiveRun(
            run_id=run_id,
            started_at=now,
            limits=limits,
            lock_store=lock_store,
            log_writer=log_writer,
            clock=clock,
        )

    return start_run
