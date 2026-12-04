from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC
from pathlib import Path

from langgraph.store.sqlite import SqliteStore

from job_helper.application.ports import Clock
from job_helper.domain.offer_state import OfferStatus

NAMESPACE = ("offer_state",)
PAGE_SIZE = 100


class SqliteOfferStateStore:
    def __init__(self, path: Path, *, clock: Clock) -> None:
        self._path = path
        self._clock = clock

    def load_known_ids(self) -> frozenset[str]:
        ids: set[str] = set()
        offset = 0
        with self._open() as store:
            while True:
                page = store.search(NAMESPACE, limit=PAGE_SIZE, offset=offset)
                for item in page:
                    _validated_status(item.value.get("status"))
                    ids.add(item.key)
                if len(page) < PAGE_SIZE:
                    return frozenset(ids)
                offset += PAGE_SIZE

    def mark(self, linkedin_id: str, status: str) -> None:
        if not linkedin_id:
            raise ValueError("El ID de la oferta no puede estar vacío")
        valid = _validated_status(status)
        value = {
            "status": valid.value,
            "marked_at": self._clock().astimezone(UTC).isoformat(),
        }
        with self._open() as store:
            store.put(NAMESPACE, linkedin_id, value)

    def mark_seen(self, linkedin_id: str) -> None:
        self.mark(linkedin_id, OfferStatus.SEEN)

    def mark_rejected(self, linkedin_id: str) -> None:
        self.mark(linkedin_id, OfferStatus.REJECTED)

    def mark_applied(self, linkedin_id: str) -> None:
        self.mark(linkedin_id, OfferStatus.APPLIED)

    @contextmanager
    def _open(self) -> Iterator[SqliteStore]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with SqliteStore.from_conn_string(str(self._path)) as store:
            store.setup()
            yield store


def _validated_status(status: object) -> OfferStatus:
    try:
        return OfferStatus(status)
    except ValueError:
        raise ValueError(f"Estado de oferta no válido: {status!r}") from None
