import json
from datetime import UTC, datetime
from pathlib import Path

from job_helper.domain.emergency_stop import EmergencyLock, EmergencySignal
from job_helper.infrastructure.storage.emergency_lock_file import EmergencyLockFile

DETECTED_AT = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)


def make_lock(run_id: str = "run-1") -> EmergencyLock:
    return EmergencyLock(EmergencySignal.CAPTCHA, DETECTED_AT, run_id)


def test_not_locked_without_file(tmp_path: Path) -> None:
    assert EmergencyLockFile(tmp_path / "emergency-stop.lock").is_locked() is False


def test_lock_writes_signal_time_and_run_id(tmp_path: Path) -> None:
    path = tmp_path / "emergency-stop.lock"
    store = EmergencyLockFile(path)

    store.lock(make_lock())

    assert store.is_locked() is True
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "signal": "captcha",
        "detected_at": DETECTED_AT.isoformat(),
        "run_id": "run-1",
    }


def test_lock_creates_missing_folder(tmp_path: Path) -> None:
    path = tmp_path / "data" / "emergency-stop.lock"

    EmergencyLockFile(path).lock(make_lock())

    assert path.is_file()


def test_lock_does_not_overwrite_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "emergency-stop.lock"
    store = EmergencyLockFile(path)
    store.lock(make_lock("first"))
    original = path.read_text(encoding="utf-8")

    store.lock(make_lock("second"))

    assert path.read_text(encoding="utf-8") == original


def test_any_existing_file_locks(tmp_path: Path) -> None:
    empty = tmp_path / "empty.lock"
    empty.write_text("")
    broken = tmp_path / "broken.lock"
    broken.write_bytes(b"\xff\xfe{not json")

    assert EmergencyLockFile(empty).is_locked() is True
    assert EmergencyLockFile(broken).is_locked() is True


def test_lock_keeps_empty_file_intact(tmp_path: Path) -> None:
    path = tmp_path / "empty.lock"
    path.write_text("")

    EmergencyLockFile(path).lock(make_lock())

    assert path.read_text() == ""


def test_store_has_no_delete_operation() -> None:
    public = {name for name in dir(EmergencyLockFile) if not name.startswith("_")}

    assert public == {"is_locked", "lock"}
