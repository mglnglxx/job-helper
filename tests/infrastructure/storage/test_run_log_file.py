import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from job_helper.application.run_log import (
    PageKind,
    PageVisit,
    RunCounts,
    RunLimits,
    RunLog,
    RunNotice,
    RunResult,
)
from job_helper.domain.emergency_stop import EmergencySignal, SignalOrigin
from job_helper.infrastructure.storage.run_log_file import RunLogFile

T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)

EXPECTED_KEYS = {
    "run_id",
    "started_at",
    "finished_at",
    "duration_seconds",
    "limits",
    "counts",
    "pages",
    "paused_seconds",
    "signal",
    "signal_mark",
    "signal_origin",
    "notices",
    "result",
    "error",
}


def make_log(run_id: str = "run-1", **overrides: object) -> RunLog:
    values: dict[str, object] = {
        "run_id": run_id,
        "started_at": T0,
        "finished_at": T0 + timedelta(seconds=30),
        "duration_seconds": 30.0,
        "limits": RunLimits(3, 30, 3),
        "counts": RunCounts(1, 2, 1),
        "pages": (
            PageVisit(PageKind.SEARCH, T0, None),
            PageVisit(PageKind.OFFER, T0 + timedelta(seconds=5), "111"),
            PageVisit(PageKind.OFFER, T0 + timedelta(seconds=10), "222"),
            PageVisit(PageKind.PROFILE, T0 + timedelta(seconds=15), None),
        ),
        "paused_seconds": 3.5,
        "signal": None,
        "signal_mark": None,
        "signal_origin": None,
        "notices": (),
        "result": RunResult.COMPLETED,
        "error": None,
    }
    values.update(overrides)
    return RunLog(**values)  # type: ignore[arg-type]


def read(directory: Path, run_id: str = "run-1") -> dict:
    return json.loads((directory / f"{run_id}.json").read_text(encoding="utf-8"))


def test_writes_log_with_expected_keys_and_types(tmp_path: Path) -> None:
    RunLogFile(tmp_path).write(make_log())

    data = read(tmp_path)
    assert set(data) == EXPECTED_KEYS
    assert data["run_id"] == "run-1"
    assert data["started_at"] == T0.isoformat()
    assert data["finished_at"] == (T0 + timedelta(seconds=30)).isoformat()
    assert data["duration_seconds"] == 30.0
    assert data["limits"] == {
        "max_searches": 3,
        "max_offers_opened": 30,
        "max_profiles_visited": 3,
    }
    assert data["counts"] == {
        "searches": 1,
        "offers_opened": 2,
        "profiles_visited": 1,
    }
    assert data["paused_seconds"] == 3.5
    assert data["signal"] is None
    assert data["signal_mark"] is None
    assert data["signal_origin"] is None
    assert data["notices"] == []
    assert data["result"] == "completed"
    assert data["error"] is None
    assert [(p["kind"], p["linkedin_id"]) for p in data["pages"]] == [
        ("search", None),
        ("offer", "111"),
        ("offer", "222"),
        ("profile", None),
    ]
    assert data["pages"][1]["at"] == (T0 + timedelta(seconds=5)).isoformat()


def test_writes_signal_and_error(tmp_path: Path) -> None:
    log = make_log(
        signal=EmergencySignal.CAPTCHA, result=RunResult.STOPPED, error="OSError"
    )

    RunLogFile(tmp_path).write(log)

    data = read(tmp_path)
    assert data["signal"] == "captcha"
    assert data["result"] == "stopped"
    assert data["error"] == "OSError"


def test_log_writes_signal_mark_and_origin(tmp_path: Path) -> None:
    log = make_log(
        signal=EmergencySignal.CAPTCHA,
        signal_mark="arkoselabs",
        signal_origin=SignalOrigin.IFRAME,
        result=RunResult.STOPPED,
    )

    RunLogFile(tmp_path).write(log)

    data = read(tmp_path)
    assert data["signal"] == "captcha"
    assert data["signal_mark"] == "arkoselabs"
    assert data["signal_origin"] == "iframe"


def test_notices_are_written_as_closed_values(tmp_path: Path) -> None:
    log = make_log(notices=(RunNotice.ZERO_CARDS, RunNotice.ZERO_CARDS))

    RunLogFile(tmp_path).write(log)

    assert read(tmp_path)["notices"] == ["zero_cards", "zero_cards"]


def test_write_creates_missing_folder(tmp_path: Path) -> None:
    directory = tmp_path / "data" / "runs"

    RunLogFile(directory).write(make_log())

    assert (directory / "run-1.json").is_file()


def test_write_does_not_overwrite_existing_log(tmp_path: Path) -> None:
    store = RunLogFile(tmp_path)
    store.write(make_log())
    original = (tmp_path / "run-1.json").read_text(encoding="utf-8")

    with pytest.raises(FileExistsError):
        store.write(make_log(result=RunResult.FAILED, error="Boom"))

    assert (tmp_path / "run-1.json").read_text(encoding="utf-8") == original


def test_log_keys_are_whitelisted(tmp_path: Path) -> None:
    RunLogFile(tmp_path).write(make_log())

    data = read(tmp_path)
    assert set(data) == EXPECTED_KEYS
    assert set(data["limits"]) == {
        "max_searches",
        "max_offers_opened",
        "max_profiles_visited",
    }
    assert set(data["counts"]) == {"searches", "offers_opened", "profiles_visited"}
    for page in data["pages"]:
        assert set(page) == {"kind", "at", "linkedin_id"}
