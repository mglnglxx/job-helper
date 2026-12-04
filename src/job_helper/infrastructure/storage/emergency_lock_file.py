import json
from pathlib import Path

from job_helper.domain.emergency_stop import EmergencyLock


class EmergencyLockFile:
    def __init__(self, path: Path) -> None:
        self._path = path

    def is_locked(self) -> bool:
        return self._path.exists()

    def lock(self, lock: EmergencyLock) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        content = {
            "signal": lock.signal.value,
            "detected_at": lock.detected_at.isoformat(),
            "run_id": lock.run_id,
        }
        try:
            with self._path.open("x", encoding="utf-8") as file:
                json.dump(content, file, ensure_ascii=False, indent=2)
        except FileExistsError:
            # El bloqueo ya está puesto: se deja como está.
            return
