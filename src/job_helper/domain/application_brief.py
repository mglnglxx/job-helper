import re
from dataclasses import dataclass
from datetime import datetime

# Las claves son contrato: las guarda el almacén y las pide el esquema del modelo.
BRIEF_SECTIONS = ("role", "pitch", "interviews", "preparation")
MAX_POINTS = 5
MAX_POINT_CHARS = 400

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+", re.IGNORECASE)
_URL = re.compile(r"://|\bwww\.", re.IGNORECASE)


@dataclass(frozen=True)
class BriefContent:
    role: tuple[str, ...]
    pitch: tuple[str, ...]
    interviews: tuple[str, ...]
    preparation: tuple[str, ...]


@dataclass(frozen=True)
class ApplicationBrief:
    linkedin_id: str
    content: BriefContent
    generated_at: datetime


def _is_valid_point(point: object) -> bool:
    if not isinstance(point, str):
        return False
    text = point.strip()
    if not text or len(text) > MAX_POINT_CHARS:
        return False
    return not (_EMAIL.search(text) or _URL.search(text))


def is_valid_brief(content: BriefContent) -> bool:
    for section in BRIEF_SECTIONS:
        points = getattr(content, section)
        if not isinstance(points, tuple | list) or not 1 <= len(points) <= MAX_POINTS:
            return False
        if not all(_is_valid_point(point) for point in points):
            return False
    return True
