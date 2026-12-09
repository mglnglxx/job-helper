import logging
from datetime import UTC, datetime, timedelta

import pytest

from job_helper.application.update_application_stage import (
    UpdateApplicationStage,
    UpdatedApplication,
    make_update_application_stage,
)
from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    StageChange,
    StageReading,
    TrackedApplication,
)
from job_helper.infrastructure.ai.ollama_stage_classifier import StageClassifierError
from job_helper.infrastructure.storage.tracked_application_store import (
    SqliteTrackedApplicationStore,
)
from job_helper.shared.errors import DomainError

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NOW = T0 + timedelta(days=3)
MARK = "MARCA-UNICA-7731"


def application(stage=ApplicationStage.APPLIED, step=NextStep.WAIT_FOR_RESPONSE):
    return TrackedApplication(
        "123", "Dev", "Acme", "https://x/123", (StageChange(stage, step, T0),)
    )


class FakeApplications:
    def __init__(self, *existing):
        self.items = {each.linkedin_id: each for each in existing}
        self.saved = []

    def find(self, linkedin_id):
        return self.items.get(linkedin_id)

    def save(self, item):
        self.saved.append(item)
        self.items[item.linkedin_id] = item

    def list_all(self):
        return tuple(self.items.values())


class FakeClassifier:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.messages = []

    def classify(self, message):
        self.messages.append(message)
        if self.error:
            raise self.error
        return self.result


def build(applications, classifier):
    return make_update_application_stage(
        applications=applications, classifier=classifier, clock=lambda: NOW
    )


def test_interview_message_moves_to_interview():
    applications = FakeApplications(application())
    classifier = FakeClassifier(
        StageReading(ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW)
    )

    result = build(applications, classifier)(UpdateApplicationStage("123", "hola"))

    assert result == UpdatedApplication(
        "123", ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW, True
    )
    saved = applications.items["123"]
    assert len(saved.changes) == 2
    assert saved.changes[-1] == StageChange(
        ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW, NOW
    )
    assert classifier.messages == ["hola"]


def test_same_reading_changes_nothing():
    applications = FakeApplications(application())
    classifier = FakeClassifier(
        StageReading(ApplicationStage.APPLIED, NextStep.WAIT_FOR_RESPONSE)
    )

    result = build(applications, classifier)(UpdateApplicationStage("123", "hola"))

    assert result.changed is False
    assert applications.saved == []


def test_untracked_id_fails_before_model():
    classifier = FakeClassifier(StageReading(ApplicationStage.OFFER, NextStep.NONE))

    with pytest.raises(DomainError) as info:
        build(FakeApplications(), classifier)(UpdateApplicationStage("999", "hola"))

    assert info.value.code == "application.linkedin_id.not_tracked"
    assert classifier.messages == []


def test_classifier_error_leaves_application_unchanged():
    original = application()
    applications = FakeApplications(original)
    classifier = FakeClassifier(error=StageClassifierError("invalid_response"))

    with pytest.raises(StageClassifierError) as info:
        build(applications, classifier)(UpdateApplicationStage("123", "hola"))

    assert info.value.reason == "invalid_response"
    assert applications.saved == []
    assert applications.items["123"] is original


def test_backwards_reading_leaves_application_unchanged():
    original = application(ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW)
    applications = FakeApplications(original)
    classifier = FakeClassifier(
        StageReading(ApplicationStage.RESPONDED, NextStep.REPLY_TO_RECRUITER)
    )

    with pytest.raises(DomainError) as info:
        build(applications, classifier)(UpdateApplicationStage("123", "hola"))

    assert info.value.code == "application.stage.backwards"
    assert applications.saved == []
    assert applications.items["123"] is original


def test_message_is_not_stored_logged_or_in_repr(tmp_path, caplog):
    path = tmp_path / "offer-state.sqlite"
    store = SqliteTrackedApplicationStore(path)
    store.save(application())
    message = f"Hola, {MARK}"
    command = UpdateApplicationStage("123", message)
    ok = FakeClassifier(
        StageReading(ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW)
    )
    failing = FakeClassifier(error=StageClassifierError("ollama_unavailable"))

    with caplog.at_level(logging.DEBUG):
        build(store, ok)(command)
        with pytest.raises(StageClassifierError) as info:
            build(store, failing)(command)

    assert MARK not in repr(command)
    assert MARK not in caplog.text
    assert MARK not in str(info.value)
    assert MARK not in repr(info.value)
    assert MARK.encode() not in path.read_bytes()
    for wal in tmp_path.glob("offer-state.sqlite-*"):
        assert MARK.encode() not in wal.read_bytes()
    assert MARK not in repr(store.find("123"))
