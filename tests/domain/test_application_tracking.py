from datetime import UTC, datetime, timedelta

import pytest

from job_helper.domain.application_tracking import (
    FOLLOW_UP_DAYS,
    ApplicationStage,
    NextStep,
    StageChange,
    StageReading,
    TrackedApplication,
    WeeklySummary,
    apply_reading,
    days_in_stage,
    linkedin_offer_url,
    needs_follow_up,
    start_tracking,
    weekly_summary,
)
from job_helper.shared.errors import DomainError, ErrorKind

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
APPLIED = ApplicationStage.APPLIED
RESPONDED = ApplicationStage.RESPONDED
INTERVIEW = ApplicationStage.INTERVIEW
OFFER = ApplicationStage.OFFER
REJECTED = ApplicationStage.REJECTED
WAIT = NextStep.WAIT_FOR_RESPONSE
NONE = NextStep.NONE


def application(*changes, linkedin_id="123"):
    return TrackedApplication(
        linkedin_id,
        "Dev",
        "Acme",
        linkedin_offer_url(linkedin_id),
        tuple(StageChange(stage, step, at) for stage, step, at in changes),
    )


def tracked_at(stage, ago, next_step=NONE):
    return application((stage, next_step, NOW - ago))


def test_stage_order_and_values_are_contract():
    assert [s.value for s in ApplicationStage] == [
        "applied",
        "responded",
        "interview",
        "offer",
        "rejected",
    ]
    assert [s.value for s in NextStep] == [
        "wait_for_response",
        "prepare_interview",
        "send_documents",
        "reply_to_recruiter",
        "negotiate_offer",
        "none",
    ]


def test_linkedin_offer_url():
    assert linkedin_offer_url("42") == "https://www.linkedin.com/jobs/view/42"


def test_start_tracking_creates_applied_wait_change():
    started = start_tracking(
        linkedin_id="123", title="Dev", company="Acme", url="https://x", now=NOW
    )

    assert started.stage is APPLIED
    assert started.next_step is WAIT
    assert started.changes == (StageChange(APPLIED, WAIT, NOW),)
    assert (started.linkedin_id, started.title, started.company, started.url) == (
        "123",
        "Dev",
        "Acme",
        "https://x",
    )


def test_apply_reading_adds_change_with_clock():
    started = start_tracking(
        linkedin_id="123", title="Dev", company="Acme", url="u", now=NOW
    )
    later = NOW + timedelta(days=2)

    moved = apply_reading(
        started, StageReading(INTERVIEW, NextStep.PREPARE_INTERVIEW), later
    )

    assert moved.stage is INTERVIEW
    assert moved.next_step is NextStep.PREPARE_INTERVIEW
    assert moved.changes == (
        *started.changes,
        StageChange(INTERVIEW, NextStep.PREPARE_INTERVIEW, later),
    )
    assert started.stage is APPLIED


def test_apply_reading_same_values_returns_same_application():
    started = start_tracking(
        linkedin_id="123", title="Dev", company="Acme", url="u", now=NOW
    )

    assert apply_reading(started, StageReading(APPLIED, WAIT), NOW) is started


def test_apply_reading_same_stage_new_next_step_is_a_change():
    started = start_tracking(
        linkedin_id="123", title="Dev", company="Acme", url="u", now=NOW
    )

    moved = apply_reading(started, StageReading(APPLIED, NextStep.SEND_DOCUMENTS), NOW)

    assert len(moved.changes) == 2
    assert moved.stage is APPLIED
    assert moved.next_step is NextStep.SEND_DOCUMENTS


@pytest.mark.parametrize("target", [RESPONDED, INTERVIEW, OFFER, REJECTED])
def test_apply_reading_can_skip_stages_forward(target):
    started = start_tracking(
        linkedin_id="123", title="Dev", company="Acme", url="u", now=NOW
    )

    assert apply_reading(started, StageReading(target, NONE), NOW).stage is target


@pytest.mark.parametrize("current", list(ApplicationStage))
def test_any_stage_can_go_to_rejected(current):
    app = tracked_at(current, timedelta(days=1))

    moved = apply_reading(app, StageReading(REJECTED, NONE), NOW)

    assert moved.stage is REJECTED


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (INTERVIEW, RESPONDED),
        (OFFER, APPLIED),
        (RESPONDED, APPLIED),
        (REJECTED, APPLIED),
        (REJECTED, OFFER),
    ],
)
def test_backwards_stage_fails(current, target):
    app = tracked_at(current, timedelta(days=1))

    with pytest.raises(DomainError) as raised:
        apply_reading(app, StageReading(target, NONE), NOW)

    assert raised.value.code == "application.stage.backwards"
    assert raised.value.kind is ErrorKind.CONFLICT
    assert len(app.changes) == 1


def test_rejected_stays_rejected_with_new_next_step_is_allowed():
    app = tracked_at(REJECTED, timedelta(days=1), NextStep.SEND_DOCUMENTS)

    moved = apply_reading(app, StageReading(REJECTED, NONE), NOW)

    assert len(moved.changes) == 2


def test_follow_up_after_seven_days_applied():
    just_before = tracked_at(APPLIED, timedelta(days=6, hours=23), WAIT)
    exactly = tracked_at(APPLIED, timedelta(days=7), WAIT)

    assert not needs_follow_up(just_before, NOW)
    assert needs_follow_up(exactly, NOW)
    assert needs_follow_up(tracked_at(APPLIED, timedelta(days=30), WAIT), NOW)


def test_follow_up_after_five_days_interview():
    just_before = tracked_at(INTERVIEW, timedelta(days=4, hours=23))
    exactly = tracked_at(INTERVIEW, timedelta(days=5))

    assert not needs_follow_up(just_before, NOW)
    assert needs_follow_up(exactly, NOW)


@pytest.mark.parametrize("stage", [RESPONDED, OFFER, REJECTED])
def test_other_stages_never_need_follow_up(stage):
    assert not needs_follow_up(tracked_at(stage, timedelta(days=100)), NOW)


def test_follow_up_limits_match_spec():
    assert FOLLOW_UP_DAYS == {APPLIED: 7, INTERVIEW: 5}


def test_follow_up_counts_from_last_change():
    app = application(
        (APPLIED, WAIT, NOW - timedelta(days=10)),
        (APPLIED, NextStep.SEND_DOCUMENTS, NOW - timedelta(days=2)),
    )

    assert not needs_follow_up(app, NOW)


def test_days_in_stage_counts_full_days_from_entry():
    app = tracked_at(APPLIED, timedelta(days=3, hours=23), WAIT)

    assert days_in_stage(app, NOW) == 3


def test_days_in_stage_ignores_next_step_only_changes():
    app = application(
        (APPLIED, WAIT, NOW - timedelta(days=10)),
        (APPLIED, NextStep.SEND_DOCUMENTS, NOW - timedelta(days=2)),
    )

    assert days_in_stage(app, NOW) == 10


def test_days_in_stage_counts_from_entry_into_current_stage():
    app = application(
        (APPLIED, WAIT, NOW - timedelta(days=10)),
        (RESPONDED, NONE, NOW - timedelta(days=4)),
        (RESPONDED, NextStep.REPLY_TO_RECRUITER, NOW - timedelta(days=1)),
    )

    assert days_in_stage(app, NOW) == 4


def test_weekly_summary_counts_stage_entries():
    old = application(
        (APPLIED, WAIT, NOW - timedelta(days=20)),
        (RESPONDED, NONE, NOW - timedelta(days=3)),
    )
    recent = application(
        (APPLIED, WAIT, NOW - timedelta(days=2)),
        (APPLIED, NextStep.SEND_DOCUMENTS, NOW - timedelta(days=1)),
        (INTERVIEW, NextStep.PREPARE_INTERVIEW, NOW - timedelta(hours=1)),
        (OFFER, NextStep.NEGOTIATE_OFFER, NOW),
        (REJECTED, NONE, NOW),
        linkedin_id="456",
    )

    summary = weekly_summary((old, recent), NOW)

    assert summary == WeeklySummary(
        applied=1, responded=1, interviews=1, offers=1, pending_follow_ups=0
    )


def test_weekly_summary_includes_seven_day_boundary_only():
    on_edge = tracked_at(APPLIED, timedelta(days=7), WAIT)
    outside = tracked_at(APPLIED, timedelta(days=7, seconds=1), WAIT)

    assert weekly_summary((on_edge,), NOW).applied == 1
    assert weekly_summary((outside,), NOW).applied == 0


def test_weekly_summary_next_step_change_is_not_an_entry():
    app = application(
        (APPLIED, WAIT, NOW - timedelta(days=20)),
        (APPLIED, NextStep.SEND_DOCUMENTS, NOW - timedelta(days=1)),
    )

    assert weekly_summary((app,), NOW).applied == 0


def test_weekly_summary_counts_pending_follow_ups_at_now():
    due = tracked_at(APPLIED, timedelta(days=8), WAIT)
    interview_due = tracked_at(INTERVIEW, timedelta(days=5))
    fresh = tracked_at(APPLIED, timedelta(days=1), WAIT)

    summary = weekly_summary((due, interview_due, fresh), NOW)

    assert summary.pending_follow_ups == 2


def test_weekly_summary_empty_is_zero():
    assert weekly_summary((), NOW) == WeeklySummary(0, 0, 0, 0, 0)
