import os
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from job_helper.application.ports import OfferChoice, OfferMemoryRecord, RememberedOffer

COLLECTION_NAME = "job_helper"
USER_ID = "job-helper"
QDRANT_DIR = "mem0-qdrant"
HISTORY_DB = "mem0_history.db"
MEM0_DIR = "mem0"
FORGET_BATCH_SIZE = 100
OFFER_LIST_BATCH_SIZE = 100
PROFILE_KIND = "profile"
OFFER_KIND = "offer"

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MESSAGES = {
    "invalid_config": "Invalid semantic memory configuration",
    "ollama_unavailable": "Ollama is not available",
    "model_not_found": "Ollama model not found",
    "memory_failed": "Semantic memory operation failed",
}


@dataclass(frozen=True, slots=True)
class Mem0Settings:
    data_dir: Path
    ollama_url: str
    chat_model: str
    embedding_model: str
    embedding_dims: int


class SemanticMemoryError(Exception):
    def __init__(self, reason: str, field: str | None = None) -> None:
        message = _MESSAGES[reason]
        if field is not None:
            message = f"{message}: {field}"
        super().__init__(message)
        self.reason = reason
        self.field = field


def mem0_config(settings: Mem0Settings) -> dict[str, Any]:
    data_dir = settings.data_dir.resolve()
    return {
        "vector_store": {
            "provider": "qdrant",
            "config": {
                "collection_name": COLLECTION_NAME,
                "path": str(data_dir / QDRANT_DIR),
                "embedding_model_dims": settings.embedding_dims,
                "on_disk": True,
            },
        },
        "llm": {
            "provider": "ollama",
            "config": {
                "model": settings.chat_model,
                "ollama_base_url": settings.ollama_url,
            },
        },
        "embedder": {
            "provider": "ollama",
            "config": {
                "model": settings.embedding_model,
                "ollama_base_url": settings.ollama_url,
                "embedding_dims": settings.embedding_dims,
            },
        },
        "history_db_path": str(data_dir / HISTORY_DB),
    }


def _list_ollama_models(url: str) -> tuple[str, ...]:
    import ollama

    response = ollama.Client(host=url).list()
    names = (model.model or model.name for model in response.models)
    return tuple(name for name in names if name)


def _create_mem0_client(config: dict[str, Any]) -> Any:
    from mem0 import Memory
    from mem0.memory import setup, telemetry

    expected_dir = Path(os.environ["MEM0_DIR"]).resolve()
    if telemetry.MEM0_TELEMETRY or Path(setup.mem0_dir).resolve() != expected_dir:
        raise SemanticMemoryError("invalid_config", "mem0_environment")
    return Memory.from_config(config)


def _with_tag(model: str) -> str:
    return model if ":" in model else f"{model}:latest"


def _validate(settings: Mem0Settings) -> None:
    data_dir = settings.data_dir
    if not isinstance(data_dir, Path):
        raise SemanticMemoryError("invalid_config", "data_dir")
    resolved = data_dir.resolve()
    if resolved in (Path.cwd().resolve(), Path.home().resolve()) or resolved.is_file():
        raise SemanticMemoryError("invalid_config", "data_dir")

    url = settings.ollama_url
    try:
        parsed = urlparse(url) if isinstance(url, str) else None
        valid_url = (
            parsed is not None
            and parsed.scheme == "http"
            and parsed.hostname in _LOCAL_HOSTS
            and parsed.port is not None
        )
    except ValueError:
        valid_url = False
    if not valid_url:
        raise SemanticMemoryError("invalid_config", "ollama_url")

    for field in ("chat_model", "embedding_model"):
        name = getattr(settings, field)
        if not isinstance(name, str) or not name or any(c.isspace() for c in name):
            raise SemanticMemoryError("invalid_config", field)

    dims = settings.embedding_dims
    if isinstance(dims, bool) or not isinstance(dims, int) or dims <= 0:
        raise SemanticMemoryError("invalid_config", "embedding_dims")


class Mem0SemanticMemory:
    def __init__(
        self,
        settings: Mem0Settings,
        *,
        client_factory: Callable[[dict[str, Any]], Any] = _create_mem0_client,
        list_models: Callable[[str], Sequence[str]] = _list_ollama_models,
    ) -> None:
        _validate(settings)
        self._settings = settings
        self._client_factory = client_factory
        self._list_models = list_models
        self._memory: Any = None

    def connect(self) -> None:
        self._client()

    def save_profile(self, profile: str) -> None:
        client = self._client()
        with self._memory_failures():
            self._replace(client, {"kind": PROFILE_KIND})
            client.add(
                profile,
                user_id=USER_ID,
                metadata={"kind": PROFILE_KIND},
                infer=False,
            )

    def save_offer(self, record: OfferMemoryRecord) -> None:
        if not record.linkedin_id:
            raise ValueError("linkedin_id must not be empty")
        client = self._client()
        with self._memory_failures():
            self._replace(
                client, {"kind": OFFER_KIND, "linkedin_id": record.linkedin_id}
            )
            client.add(
                f"{record.title}\n{record.company}\n\n{record.description}",
                user_id=USER_ID,
                metadata={
                    "kind": OFFER_KIND,
                    "linkedin_id": record.linkedin_id,
                    "title": record.title,
                    "company": record.company,
                    "url": record.url,
                    "total_score": record.total_score,
                    "saved_on": record.saved_on.isoformat(),
                    "saved_on_day": record.saved_on.toordinal(),
                },
                infer=False,
            )

    def forget_offers_saved_before(self, cutoff: date) -> int:
        client = self._client()
        with self._memory_failures():
            return self._replace(
                client,
                {"kind": OFFER_KIND, "saved_on_day": {"lt": cutoff.toordinal()}},
            )

    def find_offer(self, linkedin_id: str) -> RememberedOffer | None:
        client = self._client()
        with self._memory_failures():
            found = client.get_all(
                filters={
                    "user_id": USER_ID,
                    "kind": OFFER_KIND,
                    "linkedin_id": linkedin_id,
                },
                top_k=1,
            )
            results = found["results"]
            if not results:
                return None
            metadata = results[0].get("metadata") or {}
            title = str(metadata.get("title", ""))
            company = str(metadata.get("company", ""))
            text = str(results[0].get("memory") or "")
            prefix = f"{title}\n{company}\n\n"
            description = text.removeprefix(prefix)
            return RememberedOffer(
                linkedin_id=linkedin_id,
                title=title,
                company=company,
                url=str(metadata.get("url", "")),
                description=description,
            )

    def list_offers(self) -> tuple[OfferChoice, ...]:
        client = self._client()
        filters = {"user_id": USER_ID, "kind": OFFER_KIND}
        limit = OFFER_LIST_BATCH_SIZE
        with self._memory_failures():
            while True:
                results = client.get_all(filters=filters, top_k=limit)["results"]
                if len(results) < limit:
                    break
                limit *= 2

            choices = []
            for result in results:
                metadata = result["metadata"]
                choices.append(
                    OfferChoice(
                        linkedin_id=str(metadata["linkedin_id"]),
                        title=str(metadata["title"]),
                        company=str(metadata["company"]),
                    )
                )
            return tuple(choices)

    def _client(self) -> Any:
        if self._memory is not None:
            return self._memory
        settings = self._settings
        try:
            models = {
                _with_tag(name) for name in self._list_models(settings.ollama_url)
            }
        except Exception as exc:
            raise SemanticMemoryError("ollama_unavailable") from exc
        for field in ("chat_model", "embedding_model"):
            if _with_tag(getattr(settings, field)) not in models:
                raise SemanticMemoryError("model_not_found", field)
        data_dir = settings.data_dir.resolve()
        try:
            os.environ["MEM0_TELEMETRY"] = "False"
            os.environ["MEM0_DIR"] = str(data_dir / MEM0_DIR)
            data_dir.mkdir(parents=True, exist_ok=True)
            self._memory = self._client_factory(mem0_config(settings))
        except SemanticMemoryError:
            raise
        except Exception as exc:
            raise SemanticMemoryError("memory_failed") from exc
        return self._memory

    @contextmanager
    def _memory_failures(self) -> Iterator[None]:
        try:
            yield
        except SemanticMemoryError:
            raise
        except Exception as exc:
            raise SemanticMemoryError("memory_failed") from exc

    def _replace(self, client: Any, extra_filters: dict[str, Any]) -> int:
        filters = {"user_id": USER_ID, **extra_filters}
        removed = 0
        while True:
            found = client.get_all(filters=filters, top_k=FORGET_BATCH_SIZE)
            ids = [memory["id"] for memory in found["results"]]
            if not ids:
                return removed
            self._delete(client, ids)
            removed += len(ids)

    def _delete(self, client: Any, ids: list[str]) -> None:
        for memory_id in ids:
            client.delete(memory_id)
        history = self._settings.data_dir.resolve() / HISTORY_DB
        if not history.exists():
            return
        marks = ",".join("?" for _ in ids)
        with closing(sqlite3.connect(history)) as connection, connection:
            connection.execute(f"DELETE FROM history WHERE memory_id IN ({marks})", ids)
