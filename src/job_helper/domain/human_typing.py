import random
from dataclasses import dataclass

BACKSPACE = "Backspace"

KEY_PAUSE_MIN = 0.08
KEY_PAUSE_MAX = 0.28
SPACE_PAUSE_MIN = 0.2
SPACE_PAUSE_MAX = 0.7
MISTAKE_PAUSE_MIN = 0.2
MISTAKE_PAUSE_MAX = 0.8
MISTAKE_PROBABILITY = 0.03

_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")


def _neighbors() -> dict[str, tuple[str, ...]]:
    result: dict[str, tuple[str, ...]] = {}
    for row_index, row in enumerate(_ROWS):
        for column, letter in enumerate(row):
            touching: list[str] = []
            for other_index in (row_index - 1, row_index, row_index + 1):
                if not 0 <= other_index < len(_ROWS):
                    continue
                other_row = _ROWS[other_index]
                for other_column in range(column - 1, column + 2):
                    if not 0 <= other_column < len(other_row):
                        continue
                    if other_index == row_index and other_column == column:
                        continue
                    touching.append(other_row[other_column])
            result[letter] = tuple(touching)
    return result


QWERTY_NEIGHBORS = _neighbors()


@dataclass(frozen=True, slots=True)
class Keystroke:
    key: str
    pause: float


def _can_mistype(char: str) -> bool:
    return char.isascii() and char.isalpha()


def typing_plan(text: str, rng: random.Random) -> tuple[Keystroke, ...]:
    plan: list[Keystroke] = []
    for char in text:
        if _can_mistype(char) and rng.random() < MISTAKE_PROBABILITY:
            wrong = rng.choice(QWERTY_NEIGHBORS[char.lower()])
            if char.isupper():
                wrong = wrong.upper()
            plan.append(
                Keystroke(wrong, rng.uniform(MISTAKE_PAUSE_MIN, MISTAKE_PAUSE_MAX))
            )
            plan.append(Keystroke(BACKSPACE, rng.uniform(KEY_PAUSE_MIN, KEY_PAUSE_MAX)))
        if char == " ":
            pause = rng.uniform(SPACE_PAUSE_MIN, SPACE_PAUSE_MAX)
        else:
            pause = rng.uniform(KEY_PAUSE_MIN, KEY_PAUSE_MAX)
        plan.append(Keystroke(char, pause))
    return tuple(plan)
