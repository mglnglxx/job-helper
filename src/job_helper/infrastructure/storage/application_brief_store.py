from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.store.sqlite import SqliteStore

from job_helper.domain.application_brief import (
    BRIEF_SECTIONS,
    ApplicationBrief,
    BriefContent,
)

NAMESPACE = ("application_briefs",)
PAGE_SIZE = 100


class SqliteApplicationBriefStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def find(self, linkedin_id: str) -> ApplicationBrief | None:
        with self._open() as store:
            item = store.get(NAMESPACE, linkedin_id)
        if item is None:
            return None
        return _to_brief(item.key, item.value)

    def save(self, brief: ApplicationBrief) -> None:
        if not brief.linkedin_id:
            raise ValueError("El ID de la oferta no puede estar vacío")
        value: dict[str, Any] = {
            "generated_at": brief.generated_at.astimezone(UTC).isoformat()
        }
        for section in BRIEF_SECTIONS:
            value[section] = list(getattr(brief.content, section))
        with self._open() as store:
            store.put(NAMESPACE, brief.linkedin_id, value)

    def list_ids(self) -> frozenset[str]:
        ids: set[str] = set()
        offset = 0
        with self._open() as store:
            while True:
                page = store.search(NAMESPACE, limit=PAGE_SIZE, offset=offset)
                ids.update(item.key for item in page)
                if len(page) < PAGE_SIZE:
                    return frozenset(ids)
                offset += PAGE_SIZE

    @contextmanager
    def _open(self) -> Iterator[SqliteStore]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with SqliteStore.from_conn_string(str(self._path)) as store:
            store.setup()
            yield store


def _to_brief(linkedin_id: str, value: dict[str, Any]) -> ApplicationBrief:
    try:
        if set(value) != {"generated_at", *BRIEF_SECTIONS}:
            raise ValueError
        generated_at = datetime.fromisoformat(value["generated_at"])
        if generated_at.tzinfo is None:
            raise ValueError
        sections: dict[str, tuple[str, ...]] = {}
        for section in BRIEF_SECTIONS:
            points = value[section]
            if not isinstance(points, list) or not all(
                isinstance(point, str) for point in points
            ):
                raise ValueError
            sections[section] = tuple(points)
    except (KeyError, TypeError, ValueError):
        raise ValueError(
            f"Hoja de preparación no válida para la oferta {linkedin_id!r}"
        ) from None
    return ApplicationBrief(
        linkedin_id, BriefContent(**sections), generated_at.astimezone(UTC)
    )
