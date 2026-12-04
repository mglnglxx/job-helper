from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Protocol

from job_helper.application.run_log import RunLog
from job_helper.domain.emergency_stop import EmergencyLock, EmergencySignal
from job_helper.domain.human_typing import Keystroke
from job_helper.domain.job_offer import JobOffer

Clock = Callable[[], datetime]


class EmergencyLockStore(Protocol):
    def is_locked(self) -> bool: ...

    def lock(self, lock: EmergencyLock) -> None: ...


class RunLogWriter(Protocol):
    def write(self, log: RunLog) -> None: ...


class JobSearchPage(Protocol):
    async def open_jobs_page(self) -> None: ...

    async def read_signal(self) -> EmergencySignal | None: ...

    async def type_title(self, plan: Sequence[Keystroke]) -> None: ...

    async def type_location(self, plan: Sequence[Keystroke]) -> None: ...

    async def submit_search(self) -> None: ...

    async def pause(self, seconds: float) -> None: ...

    async def scroll_results(self, pauses: Sequence[float]) -> None: ...

    async def read_job_cards(self) -> tuple[JobOffer, ...]: ...
