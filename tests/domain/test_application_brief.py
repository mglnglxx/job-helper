from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime

import pytest

from job_helper.domain.application_brief import (
    BRIEF_SECTIONS,
    MAX_POINT_CHARS,
    MAX_POINTS,
    ApplicationBrief,
    BriefContent,
    is_valid_brief,
)

VALID = BriefContent(
    role=("Puesto de datos.",),
    pitch=("Cuenta tu experiencia.",),
    interviews=("Preguntas técnicas.",),
    preparation=("Repasa SQL.",),
)


def test_constants_are_contract():
    assert BRIEF_SECTIONS == ("role", "pitch", "interviews", "preparation")
    assert MAX_POINTS == 5
    assert MAX_POINT_CHARS == 400


def test_content_and_brief_are_immutable():
    brief = ApplicationBrief("123", VALID, datetime(2026, 1, 1, tzinfo=UTC))

    with pytest.raises(FrozenInstanceError):
        VALID.role = ("x",)
    with pytest.raises(FrozenInstanceError):
        brief.linkedin_id = "1"


def _with(section, points):
    return replace(VALID, **{section: points})


@pytest.mark.parametrize("section", BRIEF_SECTIONS)
@pytest.mark.parametrize(
    ("points", "expected"),
    [
        ((), False),
        (("a",), True),
        (("a",) * 5, True),
        (("a",) * 6, False),
        ((""), False),
        (("",), False),
        (("   ",), False),
        (("\t\n",), False),
        (("a", ""), False),
        (("x" * 400,), True),
        (("x" * 401,), False),
        ((" " + "x" * 400 + " ",), True),
        ((" " + "x" * 401 + " ",), False),
        (("escribe a ana@example.com",), False),
        (("ANA@EXAMPLE.COM",), False),
        (("a@b",), True),
        (("ver https://example.com",), False),
        (("ver HTTP://example.com",), False),
        (("ver ftp://example.com",), False),
        (("ver www.example.com",), False),
        (("ver (www.example.com)",), False),
        (("ver WWW.example.com",), False),
        (("www.example.com",), False),
        (("el awww.ejemplo es texto",), True),
        (("texto normal con puntos. Y más.",), True),
    ],
)
def test_valid_brief_rules(section, points, expected):
    assert is_valid_brief(_with(section, points)) is expected


def test_valid_brief_accepts_all_sections_full():
    full = ("punto " * 10,) * 5

    assert is_valid_brief(BriefContent(full, full, full, full)) is True


def test_valid_brief_accepts_lists():
    assert is_valid_brief(_with("role", ["uno", "dos"])) is True
    assert is_valid_brief(_with("role", [])) is False


def test_valid_brief_rejects_non_text_points():
    assert is_valid_brief(_with("pitch", (1,))) is False
    assert is_valid_brief(_with("pitch", (None,))) is False


def test_valid_brief_rejects_non_sequence_section():
    assert is_valid_brief(_with("pitch", "texto")) is False
