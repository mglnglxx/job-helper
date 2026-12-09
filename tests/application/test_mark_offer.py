from datetime import UTC, datetime

import pytest

from job_helper.application.mark_offer import MarkedOffer, MarkOffer, make_mark_offer
from job_helper.application.ports import RememberedOffer
from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    StageChange,
    TrackedApplication,
    start_tracking,
)
from job_helper.domain.offer_state import OfferStatus

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


class FakeOfferState:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def mark_seen(self, linkedin_id):
        self.calls.append(("seen", linkedin_id))

    def mark_rejected(self, linkedin_id):
        self.calls.append(("rejected", linkedin_id))

    def mark_applied(self, linkedin_id):
        self.calls.append(("applied", linkedin_id))


class FakeApplications:
    def __init__(self, *existing: TrackedApplication):
        self.items = {each.linkedin_id: each for each in existing}
        self.saved: list[TrackedApplication] = []

    def find(self, linkedin_id):
        return self.items.get(linkedin_id)

    def save(self, application):
        self.saved.append(application)
        self.items[application.linkedin_id] = application

    def list_all(self):
        return tuple(self.items.values())


class FakeMemory:
    def __init__(self, offer: RememberedOffer | None = None, error=None):
        self.offer = offer
        self.error = error
        self.lookups: list[str] = []

    def find_offer(self, linkedin_id):
        self.lookups.append(linkedin_id)
        if self.error:
            raise self.error
        return self.offer


def build(state=None, applications=None, memory=None):
    state = state or FakeOfferState()
    applications = applications or FakeApplications()
    memory = memory or FakeMemory()
    use_case = make_mark_offer(
        offer_state=state,
        applications=applications,
        memory=memory,
        clock=lambda: NOW,
    )
    return use_case, state, applications, memory


@pytest.mark.parametrize("status", list(OfferStatus))
def test_mark_offer_sets_status(status):
    use_case, state, _, _ = build()

    result = use_case(MarkOffer("123", status))

    assert result.linkedin_id == "123"
    assert result.status == status
    assert state.calls == [(status.value, "123")]


def test_mark_applied_starts_tracking_with_memory_data():
    remembered = RememberedOffer("123", "Dev", "Acme", "https://example.com/123")
    use_case, state, applications, _ = build(memory=FakeMemory(remembered))

    result = use_case(MarkOffer("123", OfferStatus.APPLIED))

    assert result == MarkedOffer("123", OfferStatus.APPLIED, ApplicationStage.APPLIED)
    assert state.calls == [("applied", "123")]
    assert applications.saved == [
        TrackedApplication(
            "123",
            "Dev",
            "Acme",
            "https://example.com/123",
            (StageChange(ApplicationStage.APPLIED, NextStep.WAIT_FOR_RESPONSE, NOW),),
        )
    ]


def test_mark_applied_without_memory_uses_id_and_url():
    use_case, _, applications, _ = build()

    use_case(MarkOffer("123", OfferStatus.APPLIED))

    saved = applications.saved[0]
    assert saved.linkedin_id == "123"
    assert saved.url == "https://www.linkedin.com/jobs/view/123"
    assert saved.title == ""
    assert saved.company == ""


def test_mark_applied_twice_keeps_one_application():
    interview = TrackedApplication(
        "123",
        "Dev",
        "Acme",
        "u",
        (
            StageChange(ApplicationStage.APPLIED, NextStep.WAIT_FOR_RESPONSE, NOW),
            StageChange(ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW, NOW),
        ),
    )
    applications = FakeApplications(interview)
    use_case, state, _, memory = build(applications=applications)

    result = use_case(MarkOffer("123", OfferStatus.APPLIED))

    assert result.tracking_stage == ApplicationStage.INTERVIEW
    assert applications.saved == []
    assert applications.list_all() == (interview,)
    assert memory.lookups == []
    assert state.calls == [("applied", "123")]


@pytest.mark.parametrize("status", [OfferStatus.REJECTED, OfferStatus.SEEN])
def test_mark_rejected_or_seen_does_not_track(status):
    use_case, _, applications, memory = build()

    result = use_case(MarkOffer("123", status))

    assert result.tracking_stage is None
    assert applications.list_all() == ()
    assert memory.lookups == []


def test_memory_failure_writes_nothing_and_retry_completes():
    boom = RuntimeError("memory_failed")
    memory = FakeMemory(error=boom)
    use_case, state, applications, _ = build(memory=memory)

    with pytest.raises(RuntimeError):
        use_case(MarkOffer("123", OfferStatus.APPLIED))

    assert state.calls == []
    assert applications.list_all() == ()

    memory.error = None
    use_case(MarkOffer("123", OfferStatus.APPLIED))

    assert state.calls == [("applied", "123")]
    assert len(applications.list_all()) == 1


def test_retry_after_failed_tracking_save_creates_application_once():
    class FlakyApplications(FakeApplications):
        fail_next = True

        def save(self, application):
            if self.fail_next:
                self.fail_next = False
                raise OSError("disk")
            super().save(application)

    applications = FlakyApplications()
    use_case, state, _, _ = build(applications=applications)

    with pytest.raises(OSError):
        use_case(MarkOffer("123", OfferStatus.APPLIED))
    use_case(MarkOffer("123", OfferStatus.APPLIED))

    assert len(applications.list_all()) == 1
    assert applications.list_all()[0] == start_tracking(
        linkedin_id="123",
        title="",
        company="",
        url="https://www.linkedin.com/jobs/view/123",
        now=NOW,
    )
    assert state.calls == [("applied", "123"), ("applied", "123")]
