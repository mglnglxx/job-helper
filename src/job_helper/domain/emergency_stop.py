from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from job_helper.domain.errors import domain_error, fail
from job_helper.shared.errors import DomainError

_LABEL = "run.emergency_stop"


class EmergencySignal(StrEnum):
    CAPTCHA = "captcha"
    UNUSUAL_ACTIVITY = "unusual_activity"
    SESSION_CLOSED = "session_closed"


class SignalOrigin(StrEnum):
    URL = "url"
    TITLE = "title"
    IFRAME = "iframe"


@dataclass(frozen=True, slots=True)
class EmergencyDetection:
    signal: EmergencySignal
    mark: str
    origin: SignalOrigin


@dataclass(frozen=True, slots=True)
class EmergencyLock:
    signal: EmergencySignal
    detected_at: datetime
    run_id: str


def ensure_not_locked(locked: bool) -> None:
    if locked:
        fail(_LABEL, "locked")


def emergency_stop_error(signal: EmergencySignal) -> DomainError:
    return domain_error(_LABEL, signal.value)
