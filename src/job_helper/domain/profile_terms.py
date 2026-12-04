import re
from dataclasses import dataclass

MASTERED_HEADING = "### Lo que domino"
LEARNING_HEADING = "### Lo que estoy aprendiendo"


@dataclass(frozen=True, slots=True)
class StackTerms:
    mastered: tuple[str, ...]
    learning: tuple[str, ...]


def _section_lines(lines: list[str], heading: str) -> list[str]:
    for index, line in enumerate(lines):
        if line.strip() == heading:
            body: list[str] = []
            for following in lines[index + 1 :]:
                if following.startswith("#"):
                    break
                body.append(following)
            return body
    return []


def _terms(lines: list[str], heading: str) -> tuple[str, ...]:
    text = " ".join(_section_lines(lines, heading)).strip()
    text = text.removesuffix(".")
    pieces = (
        piece.strip()
        for part in text.split(",")
        for piece in re.split(r"\s+y\s+", part)
    )
    return tuple(piece for piece in pieces if piece)


def extract_stack_terms(profile: str) -> StackTerms:
    lines = profile.splitlines()
    return StackTerms(
        mastered=_terms(lines, MASTERED_HEADING),
        learning=_terms(lines, LEARNING_HEADING),
    )
