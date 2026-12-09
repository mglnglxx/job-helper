from datetime import UTC, datetime, timedelta

from job_helper.application.build_application_board import (
    BoardSummary,
    BuildApplicationBoard,
    make_build_application_board,
)
from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    StageChange,
    TrackedApplication,
)

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def tracked(linkedin_id, stage, days, title="T"):
    change = StageChange(stage, NextStep.NONE, NOW - timedelta(days=days))
    return TrackedApplication(
        linkedin_id, title, "Acme", f"https://x/{linkedin_id}", (change,)
    )


class FakeApplications:
    def __init__(self, *items):
        self.items = items

    def list_all(self):
        return self.items


class FakeBriefs:
    def __init__(self, ids):
        self.ids = frozenset(ids)

    def list_ids(self):
        return self.ids


def build(*items, ready=()):
    return make_build_application_board(
        applications=FakeApplications(*items),
        briefs=FakeBriefs(ready),
        clock=lambda: NOW,
    )(BuildApplicationBoard())


def test_board_orders_columns_and_follow_ups():
    board = build(
        tracked("1", ApplicationStage.APPLIED, 2),
        tracked("2", ApplicationStage.APPLIED, 9),
        tracked("4", ApplicationStage.APPLIED, 7),
        tracked("3", ApplicationStage.INTERVIEW, 6),
        tracked("5", ApplicationStage.REJECTED, 30),
    )

    assert [column.stage for column in board.columns] == list(ApplicationStage)
    by_stage = {column.stage: column for column in board.columns}
    assert [card.linkedin_id for card in by_stage[ApplicationStage.APPLIED].cards] == [
        "2",
        "4",
        "1",
    ]
    assert by_stage[ApplicationStage.RESPONDED].cards == ()
    assert [card.linkedin_id for card in board.follow_ups] == ["2", "4", "3"]
    first = by_stage[ApplicationStage.APPLIED].cards[0]
    assert (first.title, first.company, first.url) == ("T", "Acme", "https://x/2")
    assert first.days_in_stage == 9
    assert first.needs_follow_up is True
    assert by_stage[ApplicationStage.APPLIED].cards[2].needs_follow_up is False
    assert board.summary == BoardSummary(
        applied=2, responded=0, interviews=1, offers=0, pending_follow_ups=3
    )


def test_ties_break_by_id():
    board = build(
        tracked("b", ApplicationStage.OFFER, 3), tracked("a", ApplicationStage.OFFER, 3)
    )

    cards = board.columns[3].cards
    assert [card.linkedin_id for card in cards] == ["a", "b"]


def test_empty_board_has_five_empty_columns_and_zero_summary():
    board = build()

    assert len(board.columns) == 5
    assert all(column.cards == () for column in board.columns)
    assert board.follow_ups == ()
    assert board.summary == BoardSummary(0, 0, 0, 0, 0)


def test_cards_mark_brief_ready():
    board = build(
        tracked("1", ApplicationStage.APPLIED, 9),
        tracked("2", ApplicationStage.APPLIED, 8),
        ready={"1", "unknown"},
    )

    for cards in (board.columns[0].cards, board.follow_ups):
        assert [(card.linkedin_id, card.brief_ready) for card in cards] == [
            ("1", True),
            ("2", False),
        ]
