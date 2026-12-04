import time

import pytest

from job_helper.infrastructure.browser.pacing import wait


def test_wait_sleeps_for_given_seconds(monkeypatch):
    calls = []
    monkeypatch.setattr(time, "sleep", calls.append)

    wait(12.5)

    assert calls == [12.5]


def test_wait_zero_seconds(monkeypatch):
    calls = []
    monkeypatch.setattr(time, "sleep", calls.append)

    wait(0)

    assert calls == [0]


def test_wait_negative_raises_value_error():
    with pytest.raises(ValueError):
        wait(-1)
