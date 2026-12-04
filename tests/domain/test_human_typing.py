import random

import pytest

from job_helper.domain.human_typing import (
    BACKSPACE,
    KEY_PAUSE_MAX,
    KEY_PAUSE_MIN,
    MISTAKE_PAUSE_MAX,
    MISTAKE_PAUSE_MIN,
    QWERTY_NEIGHBORS,
    SPACE_PAUSE_MAX,
    SPACE_PAUSE_MIN,
    typing_plan,
)

TEXT = "Senior developer ágil, ñandú 2024 - C++ / Python (remote)!"


class ForcedMistakes(random.Random):
    def __init__(self, value):
        super().__init__(1)
        self.value = value

    def random(self):
        return self.value


def apply(plan):
    typed = []
    for stroke in plan:
        if stroke.key == BACKSPACE:
            typed.pop()
        else:
            typed.append(stroke.key)
    return "".join(typed)


def split_mistakes(plan):
    """Devuelve (indice, tecla equivocada, letra correcta) por cada error."""
    found = []
    for index, stroke in enumerate(plan[:-2]):
        if plan[index + 1].key == BACKSPACE:
            found.append((index, stroke.key, plan[index + 2].key))
    return found


def test_same_seed_gives_same_plan():
    assert typing_plan(TEXT * 5, random.Random(7)) == typing_plan(
        TEXT * 5, random.Random(7)
    )


def test_empty_text_gives_empty_plan():
    assert typing_plan("", random.Random(1)) == ()


@pytest.mark.parametrize("seed", range(20))
def test_applying_plan_leaves_requested_text(seed):
    assert apply(typing_plan(TEXT * 3, random.Random(seed))) == TEXT * 3


@pytest.mark.parametrize("seed", range(20))
def test_pauses_stay_in_range(seed):
    plan = typing_plan(TEXT * 3, random.Random(seed))
    for index, stroke in enumerate(plan):
        if stroke.key == BACKSPACE:
            assert KEY_PAUSE_MIN <= stroke.pause <= KEY_PAUSE_MAX
        elif stroke.key == " ":
            assert SPACE_PAUSE_MIN <= stroke.pause <= SPACE_PAUSE_MAX
        elif index + 1 < len(plan) and plan[index + 1].key == BACKSPACE:
            assert MISTAKE_PAUSE_MIN <= stroke.pause <= MISTAKE_PAUSE_MAX
        else:
            assert KEY_PAUSE_MIN <= stroke.pause <= KEY_PAUSE_MAX


def test_without_mistakes_one_keystroke_per_character():
    plan = typing_plan(TEXT, ForcedMistakes(0.99))
    assert [stroke.key for stroke in plan] == list(TEXT)


def test_forced_mistakes_only_on_ascii_letters():
    text = "aB ñá1-é"
    plan = typing_plan(text, ForcedMistakes(0.0))
    mistakes = split_mistakes(plan)
    assert [correct for _, _, correct in mistakes] == ["a", "B"]
    assert apply(plan) == text


def test_mistake_is_qwerty_neighbor_with_same_case():
    plan = typing_plan("aBcQ", ForcedMistakes(0.0))
    mistakes = split_mistakes(plan)
    assert [correct for _, _, correct in mistakes] == list("aBcQ")
    for _, wrong, correct in mistakes:
        assert wrong.lower() in QWERTY_NEIGHBORS[correct.lower()]
        assert wrong.isupper() == correct.isupper()
        assert wrong != correct


def test_mistake_order_is_wrong_key_backspace_correct_key():
    plan = typing_plan("q", ForcedMistakes(0.0))
    assert len(plan) == 3
    assert plan[0].key in QWERTY_NEIGHBORS["q"]
    assert plan[1].key == BACKSPACE
    assert plan[2].key == "q"


def test_mistake_pause_and_following_backspace_pause():
    plan = typing_plan("m", ForcedMistakes(0.0))
    assert MISTAKE_PAUSE_MIN <= plan[0].pause <= MISTAKE_PAUSE_MAX
    assert KEY_PAUSE_MIN <= plan[1].pause <= KEY_PAUSE_MAX


def test_neighbors_cover_all_letters_and_are_symmetric():
    letters = "abcdefghijklmnopqrstuvwxyz"
    assert set(QWERTY_NEIGHBORS) == set(letters)
    for letter, neighbors in QWERTY_NEIGHBORS.items():
        assert neighbors
        assert letter not in neighbors
        for other in neighbors:
            assert letter in QWERTY_NEIGHBORS[other]


def test_mistake_rate_is_about_three_percent():
    text = "a" * 20000
    mistakes = len(split_mistakes(typing_plan(text, random.Random(3))))
    assert 0.02 < mistakes / len(text) < 0.04
