import json
import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from job_helper.domain.application_brief import ApplicationBrief, BriefContent
from job_helper.infrastructure.storage.application_brief_store import (
    NAMESPACE,
    PAGE_SIZE,
    SqliteApplicationBriefStore,
)

T0 = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
POINT = "PUNTO-UNICO"


def content():
    return BriefContent(
        role=("r1", "r2"),
        pitch=(POINT,),
        interviews=("i1",),
        preparation=("p1", "p2", "p3"),
    )


def brief(linkedin_id="123", generated_at=T0):
    return ApplicationBrief(linkedin_id, content(), generated_at)


def rows(path):
    with sqlite3.connect(path) as connection:
        return connection.execute("SELECT prefix, key, value FROM store").fetchall()


def valid_value(**overrides):
    value = {
        "generated_at": T0.isoformat(),
        "role": ["r"],
        "pitch": ["p"],
        "interviews": ["i"],
        "preparation": ["q"],
    }
    value.update(overrides)
    return value


def corrupt(path, value):
    store = SqliteApplicationBriefStore(path)
    store.save(brief())
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE store SET value = ?", (json.dumps(value),))
    return store


def test_namespace_is_application_briefs():
    assert NAMESPACE == ("application_briefs",)


def test_find_missing_returns_none(tmp_path):
    assert SqliteApplicationBriefStore(tmp_path / "s.sqlite").find("1") is None


def test_list_ids_empty(tmp_path):
    assert SqliteApplicationBriefStore(tmp_path / "s.sqlite").list_ids() == frozenset()


def test_save_then_find_roundtrip(tmp_path):
    store = SqliteApplicationBriefStore(tmp_path / "s.sqlite")

    store.save(brief())

    assert store.find("123") == brief()


def test_save_creates_missing_parent_folder(tmp_path):
    path = tmp_path / "data" / "s.sqlite"

    SqliteApplicationBriefStore(path).save(brief())

    assert path.exists()


def test_record_keeps_only_brief_fields(tmp_path):
    path = tmp_path / "s.sqlite"
    SqliteApplicationBriefStore(path).save(brief())

    [(prefix, key, value)] = rows(path)

    assert prefix == "application_briefs"
    assert key == "123"
    data = json.loads(value)
    assert set(data) == {"generated_at", "role", "pitch", "interviews", "preparation"}
    assert data["role"] == ["r1", "r2"]
    assert data["pitch"] == [POINT]
    assert data["interviews"] == ["i1"]
    assert data["preparation"] == ["p1", "p2", "p3"]


def test_date_is_saved_in_utc(tmp_path):
    path = tmp_path / "s.sqlite"
    local = T0.astimezone(timezone(timedelta(hours=5)))
    store = SqliteApplicationBriefStore(path)
    store.save(brief(generated_at=local))

    saved = datetime.fromisoformat(json.loads(rows(path)[0][2])["generated_at"])

    assert saved.utcoffset() == timedelta(0)
    assert saved == T0
    assert store.find("123").generated_at.utcoffset() == timedelta(0)


def test_save_same_id_replaces_row(tmp_path):
    path = tmp_path / "s.sqlite"
    store = SqliteApplicationBriefStore(path)
    store.save(brief())
    other = BriefContent(("a",), ("b",), ("c",), ("d",))
    store.save(ApplicationBrief("123", other, T0))

    assert len(rows(path)) == 1
    assert store.find("123").content == other


def test_save_rejects_empty_id(tmp_path):
    store = SqliteApplicationBriefStore(tmp_path / "s.sqlite")

    with pytest.raises(ValueError):
        store.save(brief(linkedin_id=""))


def test_does_not_touch_other_namespaces(tmp_path):
    path = tmp_path / "s.sqlite"
    SqliteApplicationBriefStore(path).save(brief())

    assert {prefix for prefix, _, _ in rows(path)} == {"application_briefs"}


def test_list_ids_returns_only_ids(tmp_path):
    store = SqliteApplicationBriefStore(tmp_path / "s.sqlite")
    store.save(brief("1"))
    store.save(brief("2"))

    assert store.list_ids() == frozenset({"1", "2"})


@pytest.mark.parametrize("count", [PAGE_SIZE, PAGE_SIZE + 1, 2 * PAGE_SIZE + 5])
def test_list_ids_reads_more_than_one_page(tmp_path, count):
    store = SqliteApplicationBriefStore(tmp_path / "s.sqlite")
    for number in range(count):
        store.save(brief(str(number)))

    assert store.list_ids() == frozenset(str(n) for n in range(count))


def test_list_ids_does_not_validate_rows(tmp_path):
    store = corrupt(tmp_path / "s.sqlite", {"basura": 1})

    assert store.list_ids() == frozenset({"123"})


@pytest.mark.parametrize(
    "value",
    [
        valid_value(generated_at="ayer"),
        valid_value(generated_at="2026-12-09T10:00:00"),
        valid_value(generated_at=5),
        valid_value(role="x"),
        valid_value(role=None),
        valid_value(pitch=[1]),
        valid_value(interviews=[None]),
        valid_value(preparation={"a": "b"}),
        valid_value(extra="x"),
        {k: v for k, v in valid_value().items() if k != "role"},
        {k: v for k, v in valid_value().items() if k != "generated_at"},
        valid_value(role=[POINT, 3]),
    ],
)
def test_invalid_row_raises_value_error_without_brief_text(tmp_path, value):
    store = corrupt(tmp_path / "s.sqlite", value)

    with pytest.raises(ValueError) as raised:
        store.find("123")

    assert POINT not in str(raised.value)
    assert "ayer" not in str(raised.value)
    assert raised.value.__cause__ is None
