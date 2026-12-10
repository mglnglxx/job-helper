import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from typing import Literal

from job_helper.domain.errors import fail

MIN_ACHIEVEMENTS = 2
MAX_ACHIEVEMENTS = 4
CvLanguage = Literal["es", "en"]
CV_LANGUAGES = ("es", "en")
CV_ADAPTATION_LANGUAGE = "en"
HeadlineSection = Literal["headline", "summary", "skills", "experience"]
HEADLINE_SECTIONS = ("headline", "summary", "skills", "experience")

_QUANTITY_SPACES = " \u00a0\u2009\u202f"
_QUANTITY_SYMBOL = r"[$¢£¤¥฿₠-₿￥￦%٪‰‱°]"
_NUMBER_SEPARATOR = "[.,'’\u066b\u066c]"
_QUANTITY = re.compile(
    rf"(?P<sign>[+\-−±])?[{_QUANTITY_SPACES}]*"
    rf"(?:(?P<prefix>{_QUANTITY_SYMBOL})[{_QUANTITY_SPACES}]*"
    rf"(?P<inner_sign>[+\-−±])?[{_QUANTITY_SPACES}]*)?"
    rf"(?P<number>\d+(?:{_NUMBER_SEPARATOR}\d+|[{_QUANTITY_SPACES}]\d{{3}}(?!\d))*"
    r"|[.,\u066b]\d+)"
    rf"(?:[{_QUANTITY_SPACES}]*(?P<suffix>{_QUANTITY_SYMBOL})(?!\d))?"
)
_NORMALIZE_QUANTITY_SPACES = str.maketrans("\u00a0\u2009\u202f", "   ")
_CV_GROUPED_NUMBER = re.compile(
    r"(?P<integer>\d{1,3}(?P<separator>[., ])\d{3}(?:(?P=separator)\d{3})*)"
    r"(?P<fraction>(?!(?P=separator))[.,]\d+)?"
)
_SKILL_SEPARATOR = re.compile(
    r" \| |(?<!\d),|,(?!\d)|(?<!\S)(?:y|and)(?!\S)", re.IGNORECASE
)


@dataclass(frozen=True, slots=True, repr=False)
class CvExperience:
    title: str
    company: str
    location: str
    years: str
    context: str
    achievements: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CvSkillCategory:
    name: str
    points: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CvSkill:
    category: str
    text: str


@dataclass(frozen=True, slots=True, repr=False)
class MasterCv:
    name: str
    headline: str
    contact: str
    summary: tuple[str, ...]
    experience: tuple[CvExperience, ...]
    skills: tuple[CvSkillCategory, ...]
    education_and_languages: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class AdaptedCv:
    name: str
    headline: str
    contact: str
    summary: tuple[str, ...]
    experience: tuple[CvExperience, ...]
    skills: tuple[CvSkill, ...]
    education_and_languages: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class PointSelection:
    index: int
    text: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class SkillSelection:
    category_index: int
    index: int
    text: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class ExperienceSelection:
    index: int
    achievements: tuple[PointSelection, ...]


@dataclass(frozen=True, slots=True, repr=False)
class HeadlineReference:
    section: HeadlineSection
    group_index: int | None
    index: int


@dataclass(frozen=True, slots=True, repr=False)
class HeadlineSelection:
    text: str
    sources: tuple[HeadlineReference, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CvSelection:
    language: CvLanguage
    headline: HeadlineSelection | None
    summary: tuple[PointSelection, ...]
    skills: tuple[SkillSelection, ...]
    experience: tuple[ExperienceSelection, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CvVerificationFragment:
    proposed: str
    source: str
    skill_index: int | None = None


@dataclass(frozen=True, slots=True, repr=False)
class CvAdaptation:
    cv: AdaptedCv
    fragments: tuple[CvVerificationFragment, ...]


def is_valid_cv_offer_id(linkedin_id: str) -> bool:
    return (
        isinstance(linkedin_id, str)
        and linkedin_id.isascii()
        and linkedin_id.isdecimal()
    )


def cv_point_key(text: str) -> str:
    return (
        " ".join(unicodedata.normalize("NFC", text).split())
        .removesuffix(".")
        .casefold()
    )


def digit_quantities(text: str) -> Counter[tuple[str, str, str]]:
    return Counter(
        (
            match["number"].translate(_NORMALIZE_QUANTITY_SPACES),
            ((match["sign"] or "") + (match["inner_sign"] or "")).replace("−", "-"),
            (match["prefix"] or "") + (match["suffix"] or ""),
        )
        for match in _QUANTITY.finditer(text)
    )


def _cv_digit_quantities(text: str) -> Counter[tuple[str, str, str]]:
    quantities: Counter[tuple[str, str, str]] = Counter()
    for (number, sign, symbol), count in digit_quantities(text).items():
        grouped = _CV_GROUPED_NUMBER.fullmatch(number)
        if grouped:
            integer = grouped["integer"].replace(grouped["separator"], "")
            number = integer + (grouped["fraction"] or "")
        quantities[number, sign, symbol] += count
    return quantities


def _skill_item_count(text: str) -> int:
    return sum(bool(item.strip()) for item in _SKILL_SEPARATOR.split(text))


def _resolve_point(
    source: str, text: str | None, *, skill_index: int | None = None
) -> CvVerificationFragment:
    if text is None:
        return CvVerificationFragment(source, source, skill_index)
    if not isinstance(text, str) or not text.strip() or len(text.splitlines()) != 1:
        fail("application_cv.selection", "invalid_response")
    if skill_index is not None and (
        " | " in text or _skill_item_count(text) > _skill_item_count(source)
    ):
        return CvVerificationFragment(source, source, skill_index)
    if _cv_digit_quantities(text) - _cv_digit_quantities(source):
        fail("application_cv.selection", "invalid_response")
    return CvVerificationFragment(text.strip(), source, skill_index)


def _at[T](items: tuple[T, ...], index: int | None) -> T:
    if type(index) is not int or not 0 <= index < len(items):
        fail("application_cv.selection", "invalid_response")
    return items[index]


def _resolve_points(
    points: tuple[str, ...], selected: tuple[PointSelection, ...]
) -> tuple[CvVerificationFragment, ...]:
    if not selected or len({point.index for point in selected}) != len(selected):
        fail("application_cv.selection", "invalid_response")
    return tuple(
        _resolve_point(_at(points, point.index), point.text) for point in selected
    )


def _resolve_skills(
    categories: tuple[CvSkillCategory, ...], selected: tuple[SkillSelection, ...]
) -> tuple[tuple[str, CvVerificationFragment], ...]:
    keys = {(point.category_index, point.index) for point in selected}
    if len(keys) != len(selected):
        fail("application_cv.selection", "invalid_response")
    ordered = []
    for skill_index, point in enumerate(selected):
        category = _at(categories, point.category_index)
        source = _at(category.points, point.index)
        fragment = _resolve_point(source, point.text, skill_index=skill_index)
        ordered.append((category.name, fragment))
    for category_index, category in enumerate(categories):
        for index, source in enumerate(category.points):
            if (category_index, index) not in keys:
                fragment = _resolve_point(source, None, skill_index=len(ordered))
                ordered.append((category.name, fragment))
    return tuple(ordered)


def _resolve_experience(
    experience: tuple[CvExperience, ...], selected: tuple[ExperienceSelection, ...]
) -> tuple[tuple[CvVerificationFragment, ...], ...]:
    resolved: dict[int, tuple[CvVerificationFragment, ...]] = {}
    for selection in selected:
        position = _at(experience, selection.index)
        if selection.index in resolved or not (
            MIN_ACHIEVEMENTS <= len(selection.achievements) <= MAX_ACHIEVEMENTS
        ):
            fail("application_cv.selection", "invalid_response")
        achievements = _resolve_points(position.achievements, selection.achievements)
        source_keys = {cv_point_key(point.source) for point in achievements}
        if len(source_keys) != len(achievements) or len(
            {cv_point_key(point.proposed) for point in achievements}
        ) != len(achievements):
            fail("application_cv.selection", "invalid_response")
        resolved[selection.index] = achievements
    for index, position in enumerate(experience):
        if index not in resolved:
            resolved[index] = tuple(
                _resolve_point(source, None)
                for source in position.achievements[:MIN_ACHIEVEMENTS]
            )
    return tuple(resolved[index] for index in range(len(experience)))


def _optional_at[T](items: tuple[T, ...], index: int | None) -> T | None:
    if type(index) is not int or not 0 <= index < len(items):
        return None
    return items[index]


def _headline_source(master: MasterCv, reference: HeadlineReference) -> str | None:
    if reference.section == "skills":
        category = _optional_at(master.skills, reference.group_index)
        return (
            None if category is None else _optional_at(category.points, reference.index)
        )
    if reference.section == "experience":
        position = _optional_at(master.experience, reference.group_index)
        if position is None:
            return None
        return _optional_at(position.achievements, reference.index)
    if reference.group_index is not None:
        return None
    if reference.section == "headline":
        return _optional_at((master.headline,), reference.index)
    if reference.section == "summary":
        return _optional_at(master.summary, reference.index)
    return None


def _resolve_headline(
    master: MasterCv, selected: HeadlineSelection | None
) -> tuple[CvVerificationFragment, ...]:
    original = (_resolve_point(master.headline, None),)
    if selected is None:
        return original
    if not isinstance(selected.text, str):
        fail("application_cv.selection", "invalid_response")
    fragments = selected.text.split(" | ")
    sources = tuple(_headline_source(master, ref) for ref in selected.sources)
    # A 4B model often miscites headline sources; the original headline is still valid.
    if (
        not sources
        or None in sources
        or len(fragments) != len(sources)
        or len(set(selected.sources)) != len(selected.sources)
    ):
        return original
    return tuple(
        _resolve_point(source, fragment)
        for source, fragment in zip(sources, fragments, strict=True)
    )


def adapt_master_cv(master: MasterCv, selected: CvSelection) -> CvAdaptation:
    if selected.language != CV_ADAPTATION_LANGUAGE:
        fail("application_cv.selection", "invalid_response")
    headline = _resolve_headline(master, selected.headline)
    summary = _resolve_points(master.summary, selected.summary)
    skills = _resolve_skills(master.skills, selected.skills)
    experience = _resolve_experience(master.experience, selected.experience)
    cv = AdaptedCv(
        name=master.name,
        headline=" | ".join(fragment.proposed for fragment in headline),
        contact=master.contact,
        summary=tuple(fragment.proposed for fragment in summary),
        experience=tuple(
            replace(position, achievements=tuple(point.proposed for point in points))
            for position, points in zip(master.experience, experience, strict=True)
        ),
        skills=tuple(CvSkill(category, point.proposed) for category, point in skills),
        education_and_languages=master.education_and_languages,
    )
    return CvAdaptation(
        cv,
        (
            *headline,
            *summary,
            *(point for points in experience for point in points),
            *(point for _, point in skills),
        ),
    )
