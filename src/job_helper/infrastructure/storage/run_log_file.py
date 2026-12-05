import json
from pathlib import Path
from typing import Any

from job_helper.application.run_log import RunLog


class RunLogFile:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def write(self, log: RunLog) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._directory / f"{log.run_id}.json"
        with path.open("x", encoding="utf-8") as file:
            json.dump(_to_json(log), file, ensure_ascii=False, indent=2)


def _to_json(log: RunLog) -> dict[str, Any]:
    return {
        "run_id": log.run_id,
        "started_at": log.started_at.isoformat(),
        "finished_at": log.finished_at.isoformat(),
        "duration_seconds": log.duration_seconds,
        "limits": {
            "max_searches": log.limits.max_searches,
            "max_offers_opened": log.limits.max_offers_opened,
            "max_profiles_visited": log.limits.max_profiles_visited,
        },
        "counts": {
            "searches": log.counts.searches,
            "offers_opened": log.counts.offers_opened,
            "profiles_visited": log.counts.profiles_visited,
        },
        "pages": [
            {
                "kind": page.kind.value,
                "at": page.at.isoformat(),
                "linkedin_id": page.linkedin_id,
            }
            for page in log.pages
        ],
        "paused_seconds": log.paused_seconds,
        "signal": log.signal.value if log.signal is not None else None,
        "signal_mark": log.signal_mark,
        "signal_origin": (
            log.signal_origin.value if log.signal_origin is not None else None
        ),
        "notices": [notice.value for notice in log.notices],
        "result": log.result.value,
        "error": log.error,
    }
