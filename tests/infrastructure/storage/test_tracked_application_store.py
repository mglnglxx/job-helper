import json
import sqlite3
from datetime import UTC, datetime, timedelta, timezone

import pytest

from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    StageChange,
    TrackedApplication,
)
from job_helper.infrastructure.storage.tracked_application_store import (
    NAMESPACE,
    PAGE_SIZE,
    SqliteTrackedApplicationStore,
)

T0 = datetime(2026, 12, 4, 9, 30, tzinfo=UTC)
TITLE = "TITULO-UNICO"
COMPANY = "EMPRESA-UNICA"
URL = "https://example.test/URL-UNICA"


def application(linkedin_id="123", changes=None):
    return TrackedApplication(
        linkedin_id,
        TITLE,
        COMPANY,
        URL,
        changes
        or (
            StageChange(ApplicationStage.APPLIED, NextStep.WAIT_FOR_RESPONSE, T0),
            StageChange(
                ApplicationStage.INTERVIEW,
                NextStep.PREPARE_INTERVIEW,
                T0 + timedelta(days=3),
            ),
        ),
    )


def rows(path):
    with sqlite3.connect(path) as connection:
        return connection.execute("SELECT prefix, key, value FROM store").fetchall()


def corrupt(path, value):
    store = SqliteTrackedApplicationStore(path)
    store.save(application())
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE store SET value = ?", (json.dumps(value),))
    return store


def valid_value(**overrides):
    value = {
        "title": TITLE,
        "company": COMPANY,
        "url": URL,
        "changes": [
            {
                "stage": "applied",
                "next_step": "wait_for_response",
                "changed_at": T0.isoformat(),
            }
        ],
    }
    value.update(overrides)
    return value


def test_namespace_is_tracked_applications():
    assert NAMESPACE == ("tracked_applications",)


def test_find_missing_returns_none(tmp_path):
    assert SqliteTrackedApplicationStore(tmp_path / "s.sqlite").find("1") is None


def test_list_all_empty(tmp_path):
    assert SqliteTrackedApplicationStore(tmp_path / "s.sqlite").list_all() == ()


def test_save_then_find_roundtrip(tmp_path):
    store = SqliteTrackedApplicationStore(tmp_path / "s.sqlite")

    store.save(application())

    assert store.find("123") == application()


def test_save_creates_missing_parent_folder(tmp_path):
    path = tmp_path / "data" / "s.sqlite"

    SqliteTrackedApplicationStore(path).save(application())

    assert path.exists()


def test_record_keeps_only_tracking_fields(tmp_path):
    path = tmp_path / "s.sqlite"
    SqliteTrackedApplicationStore(path).save(application())

    [(prefix, key, value)] = rows(path)

    assert prefix == "tracked_applications"
    assert key == "123"
    data = json.loads(value)
    assert set(data) == {"title", "company", "url", "changes"}
    assert data["title"] == TITLE
    assert data["company"] == COMPANY
    assert data["url"] == URL
    assert [set(c) for c in data["changes"]] == [
        {"stage", "next_step", "changed_at"}
    ] * 2
    assert [c["stage"] for c in data["changes"]] == ["applied", "interview"]
    assert [c["next_step"] for c in data["changes"]] == [
        "wait_for_response",
        "prepare_interview",
    ]


def test_dates_are_saved_in_utc(tmp_path):
    path = tmp_path / "s.sqlite"
    local = T0.astimezone(timezone(timedelta(hours=5)))
    change = StageChange(ApplicationStage.APPLIED, NextStep.WAIT_FOR_RESPONSE, local)
    store = SqliteTrackedApplicationStore(path)
    store.save(application(changes=(change,)))

    saved = json.loads(rows(path)[0][2])["changes"][0]["changed_at"]

    assert datetime.fromisoformat(saved).utcoffset() == timedelta(0)
    assert datetime.fromisoformat(saved) == T0
    assert store.find("123").changes[0].changed_at.utcoffset() == timedelta(0)


def test_save_same_id_replaces_row(tmp_path):
    path = tmp_path / "s.sqlite"
    store = SqliteTrackedApplicationStore(path)
    store.save(application())
    store.save(application(changes=application().changes[:1]))

    assert len(rows(path)) == 1
    assert len(store.find("123").changes) == 1


def test_save_rejects_empty_id_and_empty_changes(tmp_path):
    store = SqliteTrackedApplicationStore(tmp_path / "s.sqlite")

    with pytest.raises(ValueError):
        store.save(application(linkedin_id=""))
    with pytest.raises(ValueError):
        store.save(TrackedApplication("1", TITLE, COMPANY, URL, changes=()))


@pytest.mark.parametrize("count", [PAGE_SIZE, PAGE_SIZE + 1, 2 * PAGE_SIZE + 5])
def test_list_all_reads_more_than_one_page(tmp_path, count):
    store = SqliteTrackedApplicationStore(tmp_path / "s.sqlite")
    for number in range(count):
        store.save(application(str(number)))

    assert {a.linkedin_id for a in store.list_all()} == {str(n) for n in range(count)}


def test_does_not_touch_offer_state_namespace(tmp_path):
    path = tmp_path / "s.sqlite"
    store = SqliteTrackedApplicationStore(path)
    store.save(application())

    assert {prefix for prefix, _, _ in rows(path)} == {"tracked_applications"}


@pytest.mark.parametrize(
    "value",
    [
        valid_value(changes=[]),
        valid_value(changes="x"),
        valid_value(
            changes=[
                {"stage": "nope", "next_step": "none", "changed_at": T0.isoformat()}
            ]
        ),
        valid_value(
            changes=[
                {"stage": "applied", "next_step": "nope", "changed_at": T0.isoformat()}
            ]
        ),
        valid_value(
            changes=[{"stage": "applied", "next_step": "none", "changed_at": "ayer"}]
        ),
        valid_value(
            changes=[
                {
                    "stage": "applied",
                    "next_step": "none",
                    "changed_at": "2026-12-04T09:30:00",
                }
            ]
        ),
        valid_value(changes=[{"stage": "applied", "next_step": "none"}]),
        valid_value(changes=[None]),
        valid_value(title=5),
        valid_value(company=None),
        valid_value(url=["x"]),
        {k: v for k, v in valid_value().items() if k != "changes"},
        {k: v for k, v in valid_value().items() if k != "title"},
    ],
)
@pytest.mark.parametrize("read", ["find", "list_all"])
def test_invalid_row_raises_value_error_without_personal_text(tmp_path, value, read):
    store = corrupt(tmp_path / "s.sqlite", value)

    with pytest.raises(ValueError) as raised:
        store.find("123") if read == "find" else store.list_all()

    for secret in (TITLE, COMPANY, URL):
        assert secret not in str(raised.value)
    assert raised.value.__cause__ is None
