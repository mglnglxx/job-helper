from collections.abc import Callable
from dataclasses import dataclass

from job_helper.application.ports import (
    ApplicationBriefStore,
    Clock,
    TrackedApplicationStore,
)
from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    TrackedApplication,
    WeeklySummary,
    days_in_stage,
    needs_follow_up,
    weekly_summary,
)


@dataclass(frozen=True, slots=True)
class BuildApplicationBoard:
    pass


@dataclass(frozen=True, slots=True)
class BoardCard:
    linkedin_id: str
    title: str
    company: str
    url: str
    stage: ApplicationStage
    next_step: NextStep
    days_in_stage: int
    needs_follow_up: bool
    brief_ready: bool = False


@dataclass(frozen=True, slots=True)
class BoardColumn:
    stage: ApplicationStage
    cards: tuple[BoardCard, ...]


@dataclass(frozen=True, slots=True)
class BoardSummary:
    applied: int
    responded: int
    interviews: int
    offers: int
    pending_follow_ups: int


@dataclass(frozen=True, slots=True)
class ApplicationBoard:
    columns: tuple[BoardColumn, ...]
    follow_ups: tuple[BoardCard, ...]
    summary: BoardSummary


def _summary(summary: WeeklySummary) -> BoardSummary:
    return BoardSummary(
        summary.applied,
        summary.responded,
        summary.interviews,
        summary.offers,
        summary.pending_follow_ups,
    )


def make_build_application_board(
    *,
    applications: TrackedApplicationStore,
    briefs: ApplicationBriefStore,
    clock: Clock,
) -> Callable[[BuildApplicationBoard], ApplicationBoard]:
    def build_application_board(command: BuildApplicationBoard) -> ApplicationBoard:
        now = clock()
        tracked = applications.list_all()
        ready = briefs.list_ids()

        def card(application: TrackedApplication) -> BoardCard:
            return BoardCard(
                application.linkedin_id,
                application.title,
                application.company,
                application.url,
                application.stage,
                application.next_step,
                days_in_stage(application, now),
                needs_follow_up(application, now),
                application.linkedin_id in ready,
            )

        cards = sorted(
            (card(application) for application in tracked),
            key=lambda each: (-each.days_in_stage, each.linkedin_id),
        )
        columns = tuple(
            BoardColumn(
                stage,
                tuple(each for each in cards if each.stage == stage),
            )
            for stage in ApplicationStage
        )
        follow_ups = tuple(each for each in cards if each.needs_follow_up)
        return ApplicationBoard(
            columns, follow_ups, _summary(weekly_summary(tracked, now))
        )

    return build_application_board
