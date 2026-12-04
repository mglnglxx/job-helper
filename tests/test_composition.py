import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from job_helper import composition
from job_helper.application.run_log import PageKind
from job_helper.application.start_run import StartRun
from job_helper.domain.criteria import DailyLimits
from job_helper.domain.emergency_stop import EmergencySignal
from job_helper.domain.volume_budget import VolumeBudget
from job_helper.infrastructure.browser import pacing
from job_helper.shared.errors import DomainError


def test_chrome_session_uses_project_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Path]] = []
    sentinel = object()

    def fake_session(**kwargs: Path) -> object:
        calls.append(kwargs)
        return sentinel

    monkeypatch.setattr(composition, "ChromeSession", fake_session)

    assert composition.chrome_session() is sentinel
    assert calls == [
        {
            "chrome_path": composition.CHROME_PATH,
            "profile_dir": Path(".job-helper/chrome-profile"),
            "port_file": Path("data/chrome-port"),
        }
    ]


def test_first_login_uses_project_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Path]] = []

    def fake_first_login(**kwargs: Path) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(composition, "run_first_login", fake_first_login)

    composition.first_login()

    assert calls == [
        {
            "chrome_path": composition.CHROME_PATH,
            "profile_dir": Path(".job-helper/chrome-profile"),
        }
    ]


T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
LIMITS = DailyLimits(5, 50, 5)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    ticks = iter(T0 + timedelta(seconds=n) for n in range(10_000))
    monkeypatch.setattr(composition, "_utc_now", lambda: next(ticks))
    return tmp_path


def command() -> StartRun:
    return StartRun(VolumeBudget(LIMITS))


def complete_run() -> str:
    with composition.start_run(command()) as run:
        run.page_visited(PageKind.SEARCH)
    return run.run_id


def stop_run(signal: EmergencySignal = EmergencySignal.CAPTCHA) -> str:
    with pytest.raises(DomainError), composition.start_run(command()) as run:
        run.page_visited(PageKind.SEARCH)
        run.check_signal(signal)
    return run.run_id


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_start_run_uses_project_paths(project: Path) -> None:
    run_id = complete_run()

    assert (project / "data" / "runs" / f"{run_id}.json").is_file()
    assert not (project / "data" / "emergency-stop.lock").exists()

    stop_run()

    assert (project / "data" / "emergency-stop.lock").is_file()


def test_lock_file_blocks_new_runs(project: Path) -> None:
    lock = project / "data" / "emergency-stop.lock"
    lock.parent.mkdir()
    lock.write_text("")

    with pytest.raises(DomainError) as info:
        composition.start_run(command())

    assert info.value.code == "run.emergency_stop.locked"
    (log_file,) = (project / "data" / "runs").glob("*.json")
    log = read_json(log_file)
    assert log["result"] == "locked"
    assert log["pages"] == []
    assert lock.read_text() == ""


def test_deleting_lock_file_allows_new_run(project: Path) -> None:
    stop_run()
    (project / "data" / "emergency-stop.lock").unlink()

    run_id = complete_run()

    log = read_json(project / "data" / "runs" / f"{run_id}.json")
    assert log["result"] == "completed"


def test_lock_file_is_never_deleted(project: Path) -> None:
    stop_run(EmergencySignal.SESSION_CLOSED)
    lock = project / "data" / "emergency-stop.lock"
    content = lock.read_text(encoding="utf-8")

    for _ in range(3):
        with pytest.raises(DomainError):
            composition.start_run(command())
    assert lock.read_text(encoding="utf-8") == content

    lock.unlink()
    complete_run()
    with pytest.raises(RuntimeError), composition.start_run(command()):
        raise RuntimeError("boom")
    assert not lock.exists()


def test_locked_runs_keep_existing_lock_content(project: Path) -> None:
    stop_run()
    lock = project / "data" / "emergency-stop.lock"
    content = lock.read_text(encoding="utf-8")

    with pytest.raises(DomainError), composition.start_run(command()):
        pass

    assert lock.read_text(encoding="utf-8") == content


def test_logs_are_kept_across_runs(project: Path) -> None:
    first = complete_run()
    second = stop_run()
    (project / "data" / "emergency-stop.lock").unlink()
    third = complete_run()
    with pytest.raises(RuntimeError), composition.start_run(command()):
        raise RuntimeError("boom")

    names = sorted(p.name for p in (project / "data" / "runs").glob("*.json"))
    assert len(names) == 4
    assert {f"{first}.json", f"{second}.json", f"{third}.json"} <= set(names)
    assert read_json(project / "data" / "runs" / f"{first}.json")["result"] == (
        "completed"
    )


def test_stopped_run_files_have_no_secrets(project: Path) -> None:
    (project / ".env").write_text("GITHUB_TOKEN=secret-token-marker\n")
    cookie = "li_at=cookie-marker-123"
    (project / "profile.md").write_text("Nombre: persona-marker")

    with pytest.raises(DomainError), composition.start_run(command()) as run:
        run.page_visited(PageKind.SEARCH)
        run.page_visited(PageKind.OFFER, "999")
        run.check_signal(EmergencySignal.UNUSUAL_ACTIVITY)

    log_file = project / "data" / "runs" / f"{run.run_id}.json"
    lock_file = project / "data" / "emergency-stop.lock"
    assert set(read_json(lock_file)) == {"signal", "detected_at", "run_id"}
    assert set(read_json(log_file)) == {
        "run_id",
        "started_at",
        "finished_at",
        "duration_seconds",
        "limits",
        "counts",
        "pages",
        "paused_seconds",
        "signal",
        "result",
        "error",
    }
    for file in (log_file, lock_file):
        text = file.read_text(encoding="utf-8")
        for marker in (
            "secret-token-marker",
            cookie,
            "cookie-marker",
            "persona-marker",
        ):
            assert marker not in text


def test_first_login_ignores_lock_file(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop_run()
    calls: list[dict[str, Path]] = []
    monkeypatch.setattr(
        composition, "run_first_login", lambda **kwargs: calls.append(kwargs)
    )

    composition.first_login()

    assert len(calls) == 1
    assert (project / "data" / "emergency-stop.lock").is_file()


def test_search_offers_connects_linkedin_adapter_with_pacing_wait(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = object()
    built: list[tuple[object, object]] = []

    class FakeAdapter:
        def __init__(self, page_arg: object, *, wait: object) -> None:
            built.append((page_arg, wait))

    captured: dict[str, object] = {}
    sentinel = object()

    def fake_make(**kwargs: object) -> object:
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(composition, "LinkedInJobSearch", FakeAdapter)
    monkeypatch.setattr(composition, "make_search_offers", fake_make)

    with composition.start_run(command()) as run:
        result = composition.search_offers(page, run)  # type: ignore[arg-type]

    assert result is sentinel
    assert built == [(page, composition.wait)]
    assert composition.wait is pacing.wait
    assert captured["run"] is run
    assert isinstance(captured["search_page"], FakeAdapter)
    assert isinstance(captured["rng"], random.Random)


def test_build_daily_shortlist_uses_project_paths(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = object()
    captured: dict[str, object] = {}
    sentinel = object()

    def fake_make(**kwargs: object) -> object:
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(composition, "make_build_daily_shortlist", fake_make)

    result = composition.build_daily_shortlist(page)  # type: ignore[arg-type]

    assert result is sentinel
    assert captured["start_run"] is composition.start_run
    assert captured["wait"] is composition.wait
    assert composition.PROFILE_FILE == Path("profile.md")
    assert composition.OFFER_STATE_FILE == Path("data/offer-state.sqlite")
    profile = captured["profile_source"]
    assert isinstance(profile, composition.ProfileFile)
    assert profile._path == Path("profile.md")
    state = captured["offer_state"]
    assert isinstance(state, composition.SqliteOfferStateStore)
    assert state._path == Path("data/offer-state.sqlite")
    assert state._clock is composition._utc_now
    assert captured["clock"] is composition._utc_now

    built: list[tuple[object, object]] = []

    class FakeAdapter:
        def __init__(self, page_arg: object, *, wait: object) -> None:
            built.append((page_arg, wait))

    monkeypatch.setattr(composition, "LinkedInJobSearch", FakeAdapter)
    with composition.start_run(command()) as run:
        search = captured["search_offers"](run)  # type: ignore[operator]
    assert callable(search)
    assert built == [(page, composition.wait)]
