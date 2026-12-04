from pathlib import Path

import pytest

from job_helper import composition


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
