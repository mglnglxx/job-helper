from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.store.sqlite import SqliteStore

from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    StageChange,
    TrackedApplication,
)

NAMESPACE = ("tracked_applications",)
PAGE_SIZE = 100


class SqliteTrackedApplicationStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def find(self, linkedin_id: str) -> TrackedApplication | None:
        with self._open() as store:
            item = store.get(NAMESPACE, linkedin_id)
        if item is None:
            return None
        return _to_application(item.key, item.value)

    def save(self, application: TrackedApplication) -> None:
        if not application.linkedin_id:
            raise ValueError("El ID de la oferta no puede estar vacío")
        if not application.changes:
            raise ValueError("La solicitud no tiene cambios")
        value = {
            "title": application.title,
            "company": application.company,
            "url": application.url,
            "changes": [
                {
                    "stage": change.stage.value,
                    "next_step": change.next_step.value,
                    "changed_at": change.changed_at.astimezone(UTC).isoformat(),
                }
                for change in application.changes
            ],
        }
        with self._open() as store:
            store.put(NAMESPACE, application.linkedin_id, value)

    def list_all(self) -> tuple[TrackedApplication, ...]:
        applications: list[TrackedApplication] = []
        offset = 0
        with self._open() as store:
            while True:
                page = store.search(NAMESPACE, limit=PAGE_SIZE, offset=offset)
                applications.extend(_to_application(i.key, i.value) for i in page)
                if len(page) < PAGE_SIZE:
                    return tuple(applications)
                offset += PAGE_SIZE

    @contextmanager
    def _open(self) -> Iterator[SqliteStore]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with SqliteStore.from_conn_string(str(self._path)) as store:
            store.setup()
            yield store


def _to_application(linkedin_id: str, value: dict[str, Any]) -> TrackedApplication:
    try:
        raw_changes = value["changes"]
        if not isinstance(raw_changes, list) or not raw_changes:
            raise ValueError
        changes = tuple(_to_change(raw) for raw in raw_changes)
        fields = [value[key] for key in ("title", "company", "url")]
        if not all(isinstance(field, str) for field in fields):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError(
            f"Solicitud en seguimiento no válida para la oferta {linkedin_id!r}"
        ) from None
    title, company, url = fields
    return TrackedApplication(linkedin_id, title, company, url, changes)


def _to_change(raw: dict[str, Any]) -> StageChange:
    changed_at = datetime.fromisoformat(raw["changed_at"])
    if changed_at.tzinfo is None:
        raise ValueError
    return StageChange(
        ApplicationStage(raw["stage"]),
        NextStep(raw["next_step"]),
        changed_at.astimezone(UTC),
    )
