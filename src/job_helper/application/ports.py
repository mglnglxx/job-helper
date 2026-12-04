from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from job_helper.application.run_log import RunLog
from job_helper.domain.emergency_stop import EmergencyLock

Clock = Callable[[], datetime]


class EmergencyLockStore(Protocol):
    def is_locked(self) -> bool: ...

    def lock(self, lock: EmergencyLock) -> None: ...


class RunLogWriter(Protocol):
    def write(self, log: RunLog) -> None: ...
