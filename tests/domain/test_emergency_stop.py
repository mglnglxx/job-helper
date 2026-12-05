import pytest

from job_helper.domain.emergency_stop import (
    EmergencyDetection,
    EmergencySignal,
    SignalOrigin,
    emergency_stop_error,
    ensure_not_locked,
)
from job_helper.shared.errors import DomainError, ErrorKind


def test_ensure_not_locked():
    ensure_not_locked(False)

    with pytest.raises(DomainError) as raised:
        ensure_not_locked(True)

    assert raised.value.code == "run.emergency_stop.locked"
    assert raised.value.kind is ErrorKind.CONFLICT


@pytest.mark.parametrize("signal", list(EmergencySignal))
def test_emergency_stop_error_codes(signal):
    error = emergency_stop_error(signal)

    assert isinstance(error, DomainError)
    assert error.code == f"run.emergency_stop.{signal.value}"
    assert error.kind is ErrorKind.CONFLICT
    assert error.entity == "run"
    assert error.field == "emergency_stop"


def test_signal_values():
    assert {s.value for s in EmergencySignal} == {
        "captcha",
        "unusual_activity",
        "session_closed",
    }


def test_origin_values():
    assert {o.value for o in SignalOrigin} == {"url", "title", "iframe"}


def test_detection_is_immutable_with_closed_values():
    detection = EmergencyDetection(
        EmergencySignal.CAPTCHA, "arkoselabs", SignalOrigin.IFRAME
    )

    assert detection.signal is EmergencySignal.CAPTCHA
    assert detection.mark == "arkoselabs"
    assert detection.origin is SignalOrigin.IFRAME
    with pytest.raises(AttributeError):
        detection.mark = "otra"  # type: ignore[misc]
