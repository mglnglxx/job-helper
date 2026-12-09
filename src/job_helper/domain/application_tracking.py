from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from job_helper.domain.errors import fail


class ApplicationStage(StrEnum):
    APPLIED = "applied"
    RESPONDED = "responded"
    INTERVIEW = "interview"
    OFFER = "offer"
    REJECTED = "rejected"


class NextStep(StrEnum):
    WAIT_FOR_RESPONSE = "wait_for_response"
    PREPARE_INTERVIEW = "prepare_interview"
    SEND_DOCUMENTS = "send_documents"
    REPLY_TO_RECRUITER = "reply_to_recruiter"
    NEGOTIATE_OFFER = "negotiate_offer"
    NONE = "none"


FOLLOW_UP_DAYS = {ApplicationStage.APPLIED: 7, ApplicationStage.INTERVIEW: 5}
SUMMARY_DAYS = 7

_STAGE_ORDER = tuple(ApplicationStage)


@dataclass(frozen=True)
class StageReading:
    stage: ApplicationStage
    next_step: NextStep


@dataclass(frozen=True)
class StageChange:
    stage: ApplicationStage
    next_step: NextStep
    changed_at: datetime


@dataclass(frozen=True)
class TrackedApplication:
    linkedin_id: str
    title: str
    company: str
    url: str
    changes: tuple[StageChange, ...]

    @property
    def stage(self) -> ApplicationStage:
        return self.changes[-1].stage

    @property
    def next_step(self) -> NextStep:
        return self.changes[-1].next_step


@dataclass(frozen=True)
class WeeklySummary:
    applied: int
    responded: int
    interviews: int
    offers: int
    pending_follow_ups: int


def linkedin_offer_url(linkedin_id: str) -> str:
    return f"https://www.linkedin.com/jobs/view/{linkedin_id}"


def start_tracking(
    *, linkedin_id: str, title: str, company: str, url: str, now: datetime
) -> TrackedApplication:
    first = StageChange(ApplicationStage.APPLIED, NextStep.WAIT_FOR_RESPONSE, now)
    return TrackedApplication(linkedin_id, title, company, url, (first,))


def apply_reading(
    application: TrackedApplication, reading: StageReading, now: datetime
) -> TrackedApplication:
    if (reading.stage, reading.next_step) == (
        application.stage,
        application.next_step,
    ):
        return application
    if _STAGE_ORDER.index(reading.stage) < _STAGE_ORDER.index(application.stage):
        fail("application.stage", "backwards")
    change = StageChange(reading.stage, reading.next_step, now)
    return TrackedApplication(
        application.linkedin_id,
        application.title,
        application.company,
        application.url,
        (*application.changes, change),
    )


def _stage_entries(application: TrackedApplication) -> tuple[StageChange, ...]:
    entries: list[StageChange] = []
    previous: ApplicationStage | None = None
    for change in application.changes:
        if change.stage != previous:
            entries.append(change)
        previous = change.stage
    return tuple(entries)


def days_in_stage(application: TrackedApplication, now: datetime) -> int:
    return (now - _stage_entries(application)[-1].changed_at).days


def needs_follow_up(application: TrackedApplication, now: datetime) -> bool:
    limit = FOLLOW_UP_DAYS.get(application.stage)
    if limit is None:
        return False
    return (now - application.changes[-1].changed_at).days >= limit


def weekly_summary(
    applications: tuple[TrackedApplication, ...], now: datetime
) -> WeeklySummary:
    since = now - timedelta(days=SUMMARY_DAYS)
    counts = dict.fromkeys(ApplicationStage, 0)
    for application in applications:
        for entry in _stage_entries(application):
            if since <= entry.changed_at <= now:
                counts[entry.stage] += 1
    return WeeklySummary(
        applied=counts[ApplicationStage.APPLIED],
        responded=counts[ApplicationStage.RESPONDED],
        interviews=counts[ApplicationStage.INTERVIEW],
        offers=counts[ApplicationStage.OFFER],
        pending_follow_ups=sum(needs_follow_up(a, now) for a in applications),
    )
