import re
from pathlib import Path

from job_helper.domain.application_cv import (
    MIN_ACHIEVEMENTS,
    CvExperience,
    CvSkillCategory,
    MasterCv,
    cv_point_key,
)

_SECTIONS = (
    "Professional Summary",
    "Professional Experience",
    "Skills",
    "Education & Languages",
)
_POSITION = re.compile(r"([^|]+) \| ([^|]+) \(([^|()]+)\) \| ([^|]+)")
_BULLETS = ("- ", "* ", "+ ")
_EMPTY_BULLETS = ("-", "*", "+")
_MESSAGES = {
    "not_found": "Falta cv.md.",
    "unreadable": "No se puede leer cv.md como UTF-8.",
    "invalid_format": "cv.md tiene un formato inválido. Consulta cv.example.md.",
}


class CvFileError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(_MESSAGES[reason])
        self.reason = reason


def _headings(
    lines: list[str], marker: str
) -> tuple[list[str], list[tuple[str, list[str]]]]:
    starts = [index for index, line in enumerate(lines) if line.startswith(marker)]
    if not starts:
        return lines, []
    ends = [*starts[1:], len(lines)]
    return (
        lines[: starts[0]],
        [
            (lines[start].removeprefix(marker).strip(), lines[start + 1 : end])
            for start, end in zip(starts, ends, strict=True)
        ],
    )


def _read_points(lines: list[str]) -> tuple[str, ...]:
    if not lines or any(not line.startswith(_BULLETS) for line in lines):
        raise CvFileError("invalid_format")
    points = tuple(line[2:].strip() for line in lines)
    if not all(points):
        raise CvFileError("invalid_format")
    return points


def _read_position(heading: str, lines: list[str]) -> CvExperience:
    fields = _POSITION.fullmatch(heading)
    if fields is None:
        raise CvFileError("invalid_format")
    title, company, location, years = (value.strip() for value in fields.groups())
    first_point = next(
        (index for index, line in enumerate(lines) if line.startswith(_BULLETS)),
        len(lines),
    )
    context = lines[:first_point]
    if not all((title, company, location, years, context)) or any(
        line.startswith("#") or line in _EMPTY_BULLETS for line in context
    ):
        raise CvFileError("invalid_format")
    achievements = _read_points(lines[first_point:])
    if len({cv_point_key(point) for point in achievements}) < MIN_ACHIEVEMENTS:
        raise CvFileError("invalid_format")
    return CvExperience(
        title, company, location, years, "\n".join(context), achievements
    )


def _read_education(lines: list[str]) -> tuple[str, ...]:
    if not lines or any(
        line.startswith("#") or line in _EMPTY_BULLETS for line in lines
    ):
        raise CvFileError("invalid_format")
    return tuple(
        line[2:].strip() if line.startswith(_BULLETS) else line for line in lines
    )


def _parse_cv(text: str) -> MasterCv:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    header, sections = _headings(lines, "## ")
    if (
        len(header) != 3
        or not header[0].startswith("# ")
        or any(
            line.startswith(("#", *_BULLETS)) or line in _EMPTY_BULLETS
            for line in header[1:]
        )
        or tuple(heading for heading, _ in sections) != _SECTIONS
    ):
        raise CvFileError("invalid_format")
    (_, summary), (_, experience), (_, skills), (_, education) = sections
    experience_intro, positions = _headings(experience, "### ")
    skills_intro, categories = _headings(skills, "### ")
    if (
        experience_intro
        or skills_intro
        or not positions
        or not categories
        or any(heading.startswith("#") for heading, _ in categories)
    ):
        raise CvFileError("invalid_format")
    return MasterCv(
        name=header[0][2:].strip(),
        headline=header[1],
        contact=header[2],
        summary=_read_points(summary),
        experience=tuple(_read_position(heading, body) for heading, body in positions),
        skills=tuple(
            CvSkillCategory(heading, _read_points(body)) for heading, body in categories
        ),
        education_and_languages=_read_education(education),
    )


class CvFile:
    def __init__(self, path: Path) -> None:
        self._path = path

    def read_cv(self) -> MasterCv:
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            reason = "not_found"
        except (OSError, UnicodeDecodeError):
            reason = "unreadable"
        else:
            return _parse_cv(text)
        # Los errores de lectura pueden contener rutas o bytes del CV.
        raise CvFileError(reason) from None
