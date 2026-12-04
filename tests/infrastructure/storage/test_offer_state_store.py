import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from job_helper.infrastructure.storage.offer_state_store import (
    NAMESPACE,
    PAGE_SIZE,
    SqliteOfferStateStore,
)

T0 = datetime(2026, 12, 4, 9, 30, tzinfo=UTC)


def store_at(path, moment=T0):
    return SqliteOfferStateStore(path, clock=lambda: moment)


def rows(path):
    with sqlite3.connect(path) as connection:
        return connection.execute("SELECT key, value FROM store").fetchall()


def raw_insert(path, key, value):
    store_at(path).mark_seen("seed")
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE store SET value = ? WHERE key = ?", (value, "seed"))
        connection.execute(
            "INSERT INTO store (prefix, key, value, created_at, updated_at) "
            "SELECT prefix, ?, ?, created_at, updated_at FROM store WHERE key = ?",
            (key, value, "seed"),
        )


def test_load_known_ids_empty_store(tmp_path):
    assert store_at(tmp_path / "state.sqlite").load_known_ids() == frozenset()


def test_load_known_ids_returns_ids_of_every_status(tmp_path):
    store = store_at(tmp_path / "state.sqlite")
    store.mark_seen("1")
    store.mark_rejected("2")
    store.mark_applied("3")

    assert store.load_known_ids() == {"1", "2", "3"}


@pytest.mark.parametrize("count", [PAGE_SIZE, PAGE_SIZE + 1, 2 * PAGE_SIZE + 5])
def test_load_known_ids_reads_more_than_one_page(tmp_path, count):
    store = store_at(tmp_path / "state.sqlite")
    for number in range(count):
        store.mark_seen(f"id-{number}")

    assert store.load_known_ids() == {f"id-{n}" for n in range(count)}


def test_record_keeps_only_status_and_marked_at(tmp_path):
    path = tmp_path / "state.sqlite"
    moment = datetime(2026, 12, 4, 11, 0, tzinfo=timezone(timedelta(hours=2)))
    store = store_at(path, moment)
    store.mark_seen("1")
    store.mark_rejected("2")
    store.mark_applied("3")

    import json

    records = {key: json.loads(value) for key, value in rows(path)}
    assert set(records) == {"1", "2", "3"}
    assert {key: record["status"] for key, record in records.items()} == {
        "1": "seen",
        "2": "rejected",
        "3": "applied",
    }
    for record in records.values():
        assert set(record) == {"status", "marked_at"}
        assert datetime.fromisoformat(record["marked_at"]) == moment
        assert record["marked_at"].endswith("+00:00")
    assert NAMESPACE == ("offer_state",)


def test_state_survives_reopen(tmp_path):
    path = tmp_path / "state.sqlite"
    store_at(path).mark_seen("1")
    store_at(path).mark_applied("2")

    assert store_at(path).load_known_ids() == {"1", "2"}


def test_marking_again_updates_status_and_date(tmp_path):
    import json

    path = tmp_path / "state.sqlite"
    store_at(path, T0).mark_seen("1")
    store_at(path, T0).mark_seen("2")
    later = T0 + timedelta(days=1)

    store_at(path, later).mark_applied("1")

    records = {key: json.loads(value) for key, value in rows(path)}
    assert records["1"] == {"status": "applied", "marked_at": later.isoformat()}
    assert records["2"] == {"status": "seen", "marked_at": T0.isoformat()}
    assert store_at(path).load_known_ids() == {"1", "2"}


def test_creates_missing_folder(tmp_path):
    path = tmp_path / "data" / "nested" / "state.sqlite"

    store_at(path).mark_seen("1")

    assert path.is_file()


@pytest.mark.parametrize("status", ["done", "", "SEEN", None])
def test_invalid_status_raises_and_writes_nothing(tmp_path, status):
    path = tmp_path / "data" / "state.sqlite"

    with pytest.raises(ValueError):
        store_at(path).mark("1", status)

    assert not path.exists()
    assert not path.parent.exists()


def test_empty_id_raises_and_writes_nothing(tmp_path):
    path = tmp_path / "state.sqlite"

    with pytest.raises(ValueError):
        store_at(path).mark_seen("")

    assert not path.exists()


def test_invalid_status_keeps_previous_record(tmp_path):
    path = tmp_path / "state.sqlite"
    store = store_at(path)
    store.mark_seen("1")
    before = rows(path)

    with pytest.raises(ValueError):
        store.mark("1", "done")

    assert rows(path) == before


def test_invalid_status_in_stored_record_raises_on_load(tmp_path):
    import json

    path = tmp_path / "state.sqlite"
    raw_insert(path, "2", json.dumps({"status": "done", "marked_at": "x"}))

    with pytest.raises(ValueError):
        store_at(path).load_known_ids()
