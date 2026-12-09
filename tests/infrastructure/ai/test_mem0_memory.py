import dataclasses
import os
import sqlite3
import subprocess
import sys
import types
from datetime import date
from pathlib import Path

import pytest

from job_helper.application.ports import OfferChoice, OfferMemoryRecord, RememberedOffer
from job_helper.infrastructure.ai.mem0_memory import (
    FORGET_BATCH_SIZE,
    OFFER_LIST_BATCH_SIZE,
    Mem0SemanticMemory,
    Mem0Settings,
    SemanticMemoryError,
    _create_mem0_client,
    _list_ollama_models,
    mem0_config,
)

URL = "http://127.0.0.1:11434"
SECRET_PROFILE = "PERFIL-SECRETO-ana"
SECRET_DESCRIPTION = "DESCRIPCION-SECRETA-bob"
MODELS = ("llama3.1:8b", "nomic-embed-text:latest")


class FakeMem0:
    def __init__(self, history_path, *, fail_on=None):
        self.records = {}
        self.add_calls = []
        self.deleted = []
        self.get_all_calls = []
        self.fail_on = fail_on
        self._next = 0
        self.history_path = Path(history_path)
        with sqlite3.connect(self.history_path) as connection:
            connection.execute("CREATE TABLE history (memory_id TEXT, text TEXT)")

    def _history(self, memory_id, text):
        with sqlite3.connect(self.history_path) as connection:
            connection.execute("INSERT INTO history VALUES (?, ?)", (memory_id, text))

    def add(self, content, *, user_id, metadata, infer):
        if self.fail_on == "add":
            raise RuntimeError(f"boom {content}")
        self._next += 1
        memory_id = f"m{self._next}"
        self.add_calls.append(
            {
                "content": content,
                "user_id": user_id,
                "metadata": metadata,
                "infer": infer,
            }
        )
        self.records[memory_id] = {
            "id": memory_id,
            "memory": content,
            "user_id": user_id,
            **metadata,
        }
        self._history(memory_id, content)

    def get_all(self, *, filters, top_k):
        self.get_all_calls.append((filters, top_k))
        matches = []
        for record in self.records.values():
            if all(self._matches(record.get(k), v) for k, v in filters.items()):
                matches.append(dict(record))
        return {"results": matches[:top_k]}

    @staticmethod
    def _matches(value, expected):
        if isinstance(expected, dict):
            return value is not None and value < expected["lt"]
        return value == expected

    def delete(self, memory_id):
        text = self.records.pop(memory_id)["memory"]
        self.deleted.append(memory_id)
        self._history(memory_id, text)

    def history_rows(self):
        with sqlite3.connect(self.history_path) as connection:
            return connection.execute("SELECT memory_id, text FROM history").fetchall()

    def kinds(self):
        return sorted(r["kind"] for r in self.records.values())


def settings_for(data_dir, **overrides):
    values = {
        "data_dir": data_dir,
        "ollama_url": URL,
        "chat_model": "llama3.1:8b",
        "embedding_model": "nomic-embed-text",
        "embedding_dims": 768,
    }
    values.update(overrides)
    return Mem0Settings(**values)


def offer(linkedin_id="1", saved_on=date(2026, 12, 4), **overrides):
    values = {
        "linkedin_id": linkedin_id,
        "title": "Backend Dev",
        "company": "Acme",
        "url": f"https://linkedin.com/jobs/view/{linkedin_id}",
        "description": SECRET_DESCRIPTION,
        "total_score": 42,
        "saved_on": saved_on,
    }
    values.update(overrides)
    return OfferMemoryRecord(**values)


@pytest.fixture(autouse=True)
def mem0_env(monkeypatch):
    monkeypatch.setenv("MEM0_TELEMETRY", "True")
    monkeypatch.setenv("MEM0_DIR", "/elsewhere")


@pytest.fixture
def fake(tmp_path):
    return FakeMem0(tmp_path / "history-fixture.db")


@pytest.fixture
def factory_calls():
    return []


@pytest.fixture
def memory(tmp_path, fake, factory_calls):
    data_dir = tmp_path / "data"
    return build_memory(data_dir, fake, factory_calls)


def build_memory(data_dir, fake, factory_calls, models=MODELS, **overrides):
    def factory(config):
        factory_calls.append(config)
        return fake

    return Mem0SemanticMemory(
        settings_for(data_dir, **overrides),
        client_factory=factory,
        list_models=lambda url: models,
    )


def test_mem0_config_is_local_and_absolute(tmp_path):
    data_dir = tmp_path / "data"
    config = mem0_config(settings_for(data_dir))

    resolved = data_dir.resolve()
    assert config["llm"]["provider"] == "ollama"
    assert config["llm"]["config"]["model"] == "llama3.1:8b"
    assert config["llm"]["config"]["ollama_base_url"] == URL
    assert config["embedder"]["provider"] == "ollama"
    assert config["embedder"]["config"]["model"] == "nomic-embed-text"
    assert config["embedder"]["config"]["ollama_base_url"] == URL
    store = config["vector_store"]
    assert store["provider"] == "qdrant"
    assert store["config"]["path"] == str(resolved / "mem0-qdrant")
    assert store["config"]["on_disk"] is True
    assert store["config"]["embedding_model_dims"] == 768
    assert config["history_db_path"] == str(resolved / "mem0_history.db")
    assert Path(config["history_db_path"]).is_absolute()


def test_mem0_config_resolves_relative_data_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = mem0_config(settings_for(Path("data")))

    assert config["vector_store"]["config"]["path"] == str(
        tmp_path.resolve() / "data" / "mem0-qdrant"
    )


def test_settings_are_immutable(tmp_path):
    settings = settings_for(tmp_path)
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.chat_model = "otro"  # type: ignore[misc]


def test_offer_record_has_no_hiring_contact_field():
    names = {f.name for f in dataclasses.fields(OfferMemoryRecord)}
    assert "hiring_contact" not in names
    assert names == {
        "linkedin_id",
        "title",
        "company",
        "url",
        "description",
        "total_score",
        "saved_on",
    }


def test_client_is_created_lazily_with_environment_set(memory, tmp_path, factory_calls):
    assert factory_calls == []
    assert os.environ["MEM0_TELEMETRY"] == "True"

    memory.save_profile("perfil")

    assert os.environ["MEM0_TELEMETRY"] == "False"
    assert os.environ["MEM0_DIR"] == str((tmp_path / "data").resolve() / "mem0")
    assert (tmp_path / "data").is_dir()
    assert len(factory_calls) == 1
    assert factory_calls[0] == mem0_config(settings_for(tmp_path / "data"))


def test_client_is_reused(memory, factory_calls):
    memory.save_profile("uno")
    memory.save_offer(offer())
    memory.forget_offers_saved_before(date(2026, 1, 1))

    assert len(factory_calls) == 1


def test_client_environment_is_set_before_factory(tmp_path, fake):
    seen = {}

    def factory(config):
        seen["telemetry"] = os.environ["MEM0_TELEMETRY"]
        seen["dir"] = os.environ["MEM0_DIR"]
        return fake

    memory = Mem0SemanticMemory(
        settings_for(tmp_path / "data"),
        client_factory=factory,
        list_models=lambda url: MODELS,
    )
    memory.save_profile("x")

    assert seen == {
        "telemetry": "False",
        "dir": str((tmp_path / "data").resolve() / "mem0"),
    }


def test_importing_composition_does_not_import_mem0():
    code = (
        "import sys\n"
        "import job_helper.composition\n"
        "import job_helper.infrastructure.ai.mem0_memory\n"
        "bad = [m for m in sys.modules if m.split('.')[0] in ('mem0', 'ollama')]\n"
        "print(bad)\n"
        "sys.exit(1 if bad else 0)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"data_dir": Path(".")}, "data_dir"),
        ({"data_dir": Path.home()}, "data_dir"),
        ({"data_dir": "data"}, "data_dir"),
        ({"ollama_url": "https://127.0.0.1:11434"}, "ollama_url"),
        ({"ollama_url": "http://example.com:11434"}, "ollama_url"),
        ({"ollama_url": "http://127.0.0.1"}, "ollama_url"),
        ({"ollama_url": "http://127.0.0.1:99999999"}, "ollama_url"),
        ({"ollama_url": 11434}, "ollama_url"),
        ({"chat_model": ""}, "chat_model"),
        ({"chat_model": "con espacio"}, "chat_model"),
        ({"embedding_model": ""}, "embedding_model"),
        ({"embedding_model": "a b"}, "embedding_model"),
        ({"embedding_model": None}, "embedding_model"),
        ({"embedding_dims": 0}, "embedding_dims"),
        ({"embedding_dims": -3}, "embedding_dims"),
        ({"embedding_dims": True}, "embedding_dims"),
        ({"embedding_dims": "768"}, "embedding_dims"),
    ],
)
def test_invalid_settings_raise_invalid_config(tmp_path, monkeypatch, overrides, field):
    monkeypatch.chdir(tmp_path)
    overrides = dict(overrides)
    if overrides.get("data_dir") is None:
        overrides.pop("data_dir", None)
    calls = []

    with pytest.raises(SemanticMemoryError) as raised:
        build_memory(
            overrides.pop("data_dir", tmp_path / "data"), None, calls, **overrides
        )

    assert raised.value.reason == "invalid_config"
    assert raised.value.field == field
    assert raised.value.__cause__ is None
    assert calls == []


def test_invalid_settings_message_does_not_copy_value(tmp_path):
    with pytest.raises(SemanticMemoryError) as raised:
        build_memory(
            tmp_path / "data",
            None,
            [],
            ollama_url="http://secreto-host.example:1",
        )

    assert "secreto-host" not in str(raised.value)
    assert "ollama_url" in str(raised.value)


def test_invalid_settings_rejects_existing_file(tmp_path):
    file = tmp_path / "fichero"
    file.write_text("x")

    with pytest.raises(SemanticMemoryError) as raised:
        build_memory(file, None, [])

    assert (raised.value.reason, raised.value.field) == ("invalid_config", "data_dir")


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_valid_local_hosts_are_accepted(tmp_path, host):
    build_memory(tmp_path / "data", None, [], ollama_url=f"http://{host}:11434")


def test_ollama_unavailable_keeps_cause_and_creates_no_client(
    tmp_path, fake, factory_calls
):
    original = ConnectionError("down")

    def failing(url):
        raise original

    memory = Mem0SemanticMemory(
        settings_for(tmp_path / "data"),
        client_factory=lambda config: factory_calls.append(config) or fake,
        list_models=failing,
    )

    with pytest.raises(SemanticMemoryError) as raised:
        memory.save_profile(SECRET_PROFILE)

    assert raised.value.reason == "ollama_unavailable"
    assert raised.value.__cause__ is original
    assert SECRET_PROFILE not in str(raised.value)
    assert factory_calls == []


@pytest.mark.parametrize(
    ("models", "field"),
    [
        (("llama3.1:8b",), "embedding_model"),
        (("nomic-embed-text:latest",), "chat_model"),
        ((), "chat_model"),
    ],
)
def test_model_not_found_names_field_and_creates_no_client(
    tmp_path, fake, factory_calls, models, field
):
    memory = build_memory(tmp_path / "data", fake, factory_calls, models=models)

    with pytest.raises(SemanticMemoryError) as raised:
        memory.save_profile("perfil")

    assert raised.value.reason == "model_not_found"
    assert raised.value.field == field
    assert factory_calls == []


def test_model_name_without_tag_matches_latest(tmp_path, fake, factory_calls):
    memory = build_memory(
        tmp_path / "data",
        fake,
        factory_calls,
        models=("llama3.1:8b", "nomic-embed-text:latest"),
        embedding_model="nomic-embed-text",
    )
    memory.save_profile("perfil")
    assert len(factory_calls) == 1


def test_model_with_tag_matches_untagged_listing(tmp_path, fake, factory_calls):
    memory = build_memory(
        tmp_path / "data",
        fake,
        factory_calls,
        models=("llama3.1:8b", "nomic-embed-text"),
        embedding_model="nomic-embed-text:latest",
    )
    memory.save_profile("perfil")
    assert len(factory_calls) == 1


def test_memory_failed_when_factory_fails(tmp_path):
    original = RuntimeError("factory")

    def factory(config):
        raise original

    memory = Mem0SemanticMemory(
        settings_for(tmp_path / "data"),
        client_factory=factory,
        list_models=lambda url: MODELS,
    )

    with pytest.raises(SemanticMemoryError) as raised:
        memory.save_profile("perfil")

    assert raised.value.reason == "memory_failed"
    assert raised.value.__cause__ is original


def test_memory_failed_on_save_profile_hides_text(tmp_path):
    fake = FakeMem0(tmp_path / "h.db", fail_on="add")
    memory = build_memory(tmp_path / "data", fake, [])

    with pytest.raises(SemanticMemoryError) as raised:
        memory.save_profile(SECRET_PROFILE)

    assert raised.value.reason == "memory_failed"
    assert isinstance(raised.value.__cause__, RuntimeError)
    assert SECRET_PROFILE not in str(raised.value)


def test_memory_failed_on_save_offer_hides_text(tmp_path):
    fake = FakeMem0(tmp_path / "h.db", fail_on="add")
    memory = build_memory(tmp_path / "data", fake, [])

    with pytest.raises(SemanticMemoryError) as raised:
        memory.save_offer(offer())

    assert raised.value.reason == "memory_failed"
    assert SECRET_DESCRIPTION not in str(raised.value)
    assert "Acme" not in str(raised.value)


def test_memory_failed_on_forget(tmp_path):
    class Broken(FakeMem0):
        def get_all(self, *, filters, top_k):
            raise OSError("disk")

    memory = build_memory(tmp_path / "data", Broken(tmp_path / "h.db"), [])

    with pytest.raises(SemanticMemoryError) as raised:
        memory.forget_offers_saved_before(date(2026, 1, 1))

    assert raised.value.reason == "memory_failed"
    assert isinstance(raised.value.__cause__, OSError)


def test_memory_failed_when_history_cleanup_fails(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    history = data_dir / "mem0_history.db"
    with sqlite3.connect(history) as connection:
        connection.execute("CREATE TABLE other (x)")
    fake = FakeMem0(tmp_path / "h.db")
    memory = build_memory(data_dir, fake, [])
    memory.save_offer(offer("1", date(2026, 1, 1)))

    with pytest.raises(SemanticMemoryError) as raised:
        memory.forget_offers_saved_before(date(2026, 6, 1))

    assert raised.value.reason == "memory_failed"
    assert isinstance(raised.value.__cause__, sqlite3.Error)


def test_save_profile_replaces_previous_copy(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    fake = FakeMem0(data_dir / "mem0_history.db")
    memory = build_memory(data_dir, fake, [])
    memory.save_offer(offer("9"))
    memory.save_profile("perfil viejo")

    memory.save_profile("perfil nuevo")

    profiles = [r for r in fake.records.values() if r["kind"] == "profile"]
    assert [p["memory"] for p in profiles] == ["perfil nuevo"]
    assert fake.kinds() == ["offer", "profile"]
    assert fake.add_calls[-1]["infer"] is False
    assert fake.add_calls[-1]["metadata"] == {"kind": "profile"}
    assert fake.add_calls[-1]["content"] == "perfil nuevo"
    remaining = {text for _, text in fake.history_rows()}
    assert "perfil viejo" not in remaining
    assert "perfil nuevo" in remaining
    assert any(SECRET_DESCRIPTION in text for text in remaining)


def test_save_offer_content_and_metadata(memory, fake):
    memory.save_offer(offer("77", date(2026, 12, 4)))

    call = fake.add_calls[0]
    assert call["content"] == f"Backend Dev\nAcme\n\n{SECRET_DESCRIPTION}"
    assert call["infer"] is False
    assert call["user_id"] == "job-helper"
    assert call["metadata"]["kind"] == "offer"
    assert call["metadata"]["linkedin_id"] == "77"
    assert call["metadata"]["title"] == "Backend Dev"
    assert call["metadata"]["company"] == "Acme"
    assert call["metadata"]["url"] == "https://linkedin.com/jobs/view/77"
    assert call["metadata"]["total_score"] == 42
    assert call["metadata"]["saved_on"] == "2026-12-04"
    assert "hiring_contact" not in call["metadata"]


def test_save_offer_same_id_replaces_and_clears_history(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    fake = FakeMem0(data_dir / "mem0_history.db")
    memory = build_memory(data_dir, fake, [])
    memory.save_offer(offer("5", description="texto-viejo"))
    memory.save_offer(offer("6", description="otra"))

    memory.save_offer(offer("5", description="texto-nuevo"))

    same = [r for r in fake.records.values() if r.get("linkedin_id") == "5"]
    assert len(same) == 1
    assert "texto-nuevo" in same[0]["memory"]
    assert len(fake.records) == 2
    assert not any("texto-viejo" in text for _, text in fake.history_rows())


def test_forget_offers_deletes_all_batches_and_history(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    fake = FakeMem0(data_dir / "mem0_history.db")
    memory = build_memory(data_dir, fake, [])
    memory.save_profile("perfil-vigente")
    old = FORGET_BATCH_SIZE * 2 + 5
    for n in range(old):
        memory.save_offer(offer(f"old{n}", date(2026, 11, 3), description=f"vieja{n}"))
    for n in range(3):
        memory.save_offer(offer(f"new{n}", date(2026, 11, 4), description=f"nueva{n}"))

    removed = memory.forget_offers_saved_before(date(2026, 11, 4))

    assert removed == old
    assert fake.kinds() == ["offer"] * 3 + ["profile"]
    assert all(
        r["saved_on"] == "2026-11-04"
        for r in fake.records.values()
        if r["kind"] == "offer"
    )
    texts = " ".join(text for _, text in fake.history_rows())
    assert "vieja" not in texts
    assert "perfil-vigente" in texts and "nueva0" in texts
    assert all(top_k == FORGET_BATCH_SIZE for _, top_k in fake.get_all_calls)


def test_forget_without_old_offers_returns_zero_and_deletes_nothing(memory, fake):
    memory.save_profile("perfil")
    memory.save_offer(offer("1", date(2026, 12, 1)))

    assert memory.forget_offers_saved_before(date(2026, 11, 4)) == 0
    assert fake.deleted == []
    assert fake.kinds() == ["offer", "profile"]


def test_missing_history_file_is_not_an_error_nor_created(tmp_path):
    data_dir = tmp_path / "data"
    fake = FakeMem0(tmp_path / "elsewhere.db")
    memory = build_memory(data_dir, fake, [])
    memory.save_offer(offer("1", date(2026, 1, 1)))

    assert memory.forget_offers_saved_before(date(2026, 6, 1)) == 1

    assert not (data_dir / "mem0_history.db").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data", "elsewhere.db"]


def test_empty_linkedin_id_raises_before_calling_mem0(tmp_path, fake):
    factory_calls = []
    memory = build_memory(tmp_path / "data", fake, factory_calls)

    with pytest.raises(ValueError):
        memory.save_offer(offer(""))

    assert factory_calls == []
    assert fake.add_calls == []
    assert fake.get_all_calls == []


def fake_mem0_modules(monkeypatch, *, telemetry, mem0_dir, created):
    class Memory:
        @staticmethod
        def from_config(config):
            created.append(config)
            return "client"

    root = types.ModuleType("mem0")
    root.Memory = Memory
    memory_pkg = types.ModuleType("mem0.memory")
    telemetry_mod = types.ModuleType("mem0.memory.telemetry")
    telemetry_mod.MEM0_TELEMETRY = telemetry
    setup_mod = types.ModuleType("mem0.memory.setup")
    setup_mod.mem0_dir = str(mem0_dir)
    memory_pkg.telemetry = telemetry_mod
    memory_pkg.setup = setup_mod
    root.memory = memory_pkg
    monkeypatch.setitem(sys.modules, "mem0", root)
    monkeypatch.setitem(sys.modules, "mem0.memory", memory_pkg)
    monkeypatch.setitem(sys.modules, "mem0.memory.telemetry", telemetry_mod)
    monkeypatch.setitem(sys.modules, "mem0.memory.setup", setup_mod)


def test_preloaded_mem0_with_telemetry_on_is_rejected(tmp_path, monkeypatch):
    created = []
    monkeypatch.setenv("MEM0_DIR", str(tmp_path / "mem0"))
    fake_mem0_modules(
        monkeypatch, telemetry=True, mem0_dir=tmp_path / "mem0", created=created
    )

    with pytest.raises(SemanticMemoryError) as raised:
        _create_mem0_client({})

    assert (raised.value.reason, raised.value.field) == (
        "invalid_config",
        "mem0_environment",
    )
    assert created == []


def test_preloaded_mem0_with_other_dir_is_rejected(tmp_path, monkeypatch):
    created = []
    monkeypatch.setenv("MEM0_DIR", str(tmp_path / "mem0"))
    fake_mem0_modules(
        monkeypatch, telemetry=False, mem0_dir=tmp_path / "otra", created=created
    )

    with pytest.raises(SemanticMemoryError) as raised:
        _create_mem0_client({})

    assert raised.value.field == "mem0_environment"
    assert created == []


def test_preloaded_mem0_with_matching_environment_creates_client(tmp_path, monkeypatch):
    created = []
    monkeypatch.setenv("MEM0_DIR", str(tmp_path / "mem0"))
    fake_mem0_modules(
        monkeypatch, telemetry=False, mem0_dir=tmp_path / "mem0", created=created
    )

    assert _create_mem0_client({"a": 1}) == "client"
    assert created == [{"a": 1}]


def test_preloaded_mem0_error_surfaces_through_adapter(tmp_path, monkeypatch, fake):
    created = []
    fake_mem0_modules(
        monkeypatch, telemetry=True, mem0_dir=tmp_path / "x", created=created
    )
    memory = Mem0SemanticMemory(
        settings_for(tmp_path / "data"), list_models=lambda url: MODELS
    )

    with pytest.raises(SemanticMemoryError) as raised:
        memory.save_profile("perfil")

    assert (raised.value.reason, raised.value.field) == (
        "invalid_config",
        "mem0_environment",
    )
    assert created == []


def test_list_ollama_models_reads_names(monkeypatch):
    seen = {}

    class Client:
        def __init__(self, host):
            seen["host"] = host

        def list(self):
            model = types.SimpleNamespace
            return model(
                models=[model(model="a:1", name=None), model(model=None, name="b")]
            )

    module = types.ModuleType("ollama")
    module.Client = Client
    monkeypatch.setitem(sys.modules, "ollama", module)

    assert _list_ollama_models(URL) == ("a:1", "b")
    assert seen["host"] == URL


def test_connect_creates_client_once(memory, factory_calls):
    assert factory_calls == []

    memory.connect()
    memory.connect()
    memory.save_profile("perfil")

    assert len(factory_calls) == 1


@pytest.mark.parametrize(
    ("models", "reason", "field"),
    [
        (("llama3.1:8b",), "model_not_found", "embedding_model"),
        (("nomic-embed-text:latest",), "model_not_found", "chat_model"),
        (None, "ollama_unavailable", None),
    ],
)
def test_connect_reports_ollama_and_models(
    tmp_path, fake, factory_calls, models, reason, field
):
    def list_models(url):
        if models is None:
            raise ConnectionError("down")
        return models

    memory = Mem0SemanticMemory(
        settings_for(tmp_path / "data"),
        client_factory=lambda config: factory_calls.append(config) or fake,
        list_models=list_models,
    )

    with pytest.raises(SemanticMemoryError) as raised:
        memory.connect()

    assert raised.value.reason == reason
    assert raised.value.field == field
    assert factory_calls == []


class NestedMetadataMem0(FakeMem0):
    """get_all como el Mem0 real: los metadatos propios van anidados."""

    def get_all(self, *, filters, top_k):
        found = super().get_all(filters=filters, top_k=top_k)
        keys = {"id", "memory", "user_id"}
        return {
            "results": [
                {
                    **{k: v for k, v in r.items() if k in keys},
                    "metadata": {k: v for k, v in r.items() if k not in keys},
                }
                for r in found["results"]
            ]
        }


def nested_memory(tmp_path):
    fake = NestedMetadataMem0(tmp_path / "h.db")
    return build_memory(tmp_path / "data", fake, []), fake


def test_find_offer_returns_description(tmp_path):
    memory, fake = nested_memory(tmp_path)
    memory.save_offer(offer("77"))
    memory.save_offer(offer("78", title="Otro", company="Beta"))

    found = memory.find_offer("77")

    assert found == RememberedOffer(
        "77",
        "Backend Dev",
        "Acme",
        "https://linkedin.com/jobs/view/77",
        SECRET_DESCRIPTION,
    )
    assert not found.description.startswith("Backend Dev")
    assert SECRET_DESCRIPTION not in repr(found)
    assert fake.get_all_calls[-1] == (
        {"user_id": "job-helper", "kind": "offer", "linkedin_id": "77"},
        1,
    )


def test_find_offer_without_result_returns_none(tmp_path):
    memory, _ = nested_memory(tmp_path)

    assert memory.find_offer("404") is None


def test_find_offer_without_metadata_returns_empty_fields(tmp_path):
    class NoMetadata(FakeMem0):
        def get_all(self, *, filters, top_k):
            return {"results": [{"id": "m1", "memory": "x"}]}

    memory = build_memory(tmp_path / "data", NoMetadata(tmp_path / "h.db"), [])

    assert memory.find_offer("5") == RememberedOffer("5", "", "", "", "x")


def test_find_offer_without_text_has_empty_description(tmp_path):
    class NoText(FakeMem0):
        def get_all(self, *, filters, top_k):
            return {"results": [{"id": "m1", "metadata": {"title": "T"}}]}

    memory = build_memory(tmp_path / "data", NoText(tmp_path / "h.db"), [])

    assert memory.find_offer("5").description == ""


def test_find_offer_with_empty_description_returns_empty_string(tmp_path):
    memory, _ = nested_memory(tmp_path)
    memory.save_offer(offer("9", description=""))

    assert memory.find_offer("9").description == ""


def test_find_offer_failure_is_memory_failed_without_leaking(tmp_path):
    class Broken(FakeMem0):
        def get_all(self, *, filters, top_k):
            raise RuntimeError(f"boom {filters['linkedin_id']}")

    memory = build_memory(tmp_path / "data", Broken(tmp_path / "h.db"), [])

    with pytest.raises(SemanticMemoryError) as raised:
        memory.find_offer("12345")

    assert raised.value.reason == "memory_failed"
    assert isinstance(raised.value.__cause__, RuntimeError)
    assert "12345" not in str(raised.value)


def test_list_offers_returns_empty_when_memory_is_empty(tmp_path):
    memory, _ = nested_memory(tmp_path)

    assert memory.list_offers() == ()


def test_list_offers_filters_by_user_and_kind_and_projects_choices(tmp_path):
    memory, fake = nested_memory(tmp_path)
    memory.save_profile(SECRET_PROFILE)
    memory.save_offer(offer("77", title="Analista", company="Beta"))
    fake.add(
        "Oferta de otro usuario",
        user_id="otro-usuario",
        metadata={
            "kind": "offer",
            "linkedin_id": "78",
            "title": "Desarrollador",
            "company": "Acme",
        },
        infer=False,
    )
    fake.get_all_calls.clear()

    assert memory.list_offers() == (OfferChoice("77", "Analista", "Beta"),)
    assert fake.get_all_calls == [
        ({"user_id": "job-helper", "kind": "offer"}, OFFER_LIST_BATCH_SIZE)
    ]


def test_list_offers_grows_limit_until_query_is_incomplete(tmp_path):
    memory, fake = nested_memory(tmp_path)
    linkedin_ids = [str(index) for index in range(2 * OFFER_LIST_BATCH_SIZE)]
    for linkedin_id in linkedin_ids:
        memory.save_offer(offer(linkedin_id))
    fake.get_all_calls.clear()

    choices = memory.list_offers()

    assert sorted(choice.linkedin_id for choice in choices) == sorted(linkedin_ids)
    limits = []
    for filters, limit in fake.get_all_calls:
        assert filters == {"user_id": "job-helper", "kind": "offer"}
        limits.append(limit)
    assert len(limits) >= 2
    assert limits == sorted(set(limits))
    assert limits[-2] <= len(linkedin_ids) < limits[-1]


def test_list_offers_failure_is_memory_failed_without_leaking(tmp_path):
    class Broken(FakeMem0):
        def get_all(self, *, filters, top_k):
            raise RuntimeError(SECRET_DESCRIPTION)

    memory = build_memory(tmp_path / "data", Broken(tmp_path / "h.db"), [])

    with pytest.raises(SemanticMemoryError) as raised:
        memory.list_offers()

    assert raised.value.reason == "memory_failed"
    assert isinstance(raised.value.__cause__, RuntimeError)
    assert SECRET_DESCRIPTION not in str(raised.value)
