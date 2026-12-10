from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal, Protocol

from job_helper.application.run_log import RunLog
from job_helper.domain.application_brief import ApplicationBrief, BriefContent
from job_helper.domain.application_cv import (
    CV_ADAPTATION_LANGUAGE,
    AdaptedCv,
    CvLanguage,
    CvSelection,
    CvSkillCategory,
    CvVerificationFragment,
    MasterCv,
)
from job_helper.domain.application_tracking import StageReading, TrackedApplication
from job_helper.domain.cover_letter import CoverLetterDraft
from job_helper.domain.emergency_stop import EmergencyDetection, EmergencyLock
from job_helper.domain.human_typing import Keystroke
from job_helper.domain.job_offer import JobOffer

Clock = Callable[[], datetime]
Wait = Callable[[float], None]


class EmergencyLockStore(Protocol):
    def is_locked(self) -> bool: ...

    def lock(self, lock: EmergencyLock) -> None: ...


class ProfileSource(Protocol):
    def read_profile(self) -> str: ...


class OfferStateStore(Protocol):
    def load_known_ids(self) -> frozenset[str]: ...

    def mark_seen(self, linkedin_id: str) -> None: ...

    def mark_rejected(self, linkedin_id: str) -> None: ...

    def mark_applied(self, linkedin_id: str) -> None: ...


@dataclass(frozen=True, slots=True)
class OfferMemoryRecord:
    linkedin_id: str
    title: str
    company: str
    url: str
    description: str
    total_score: int
    saved_on: date


@dataclass(frozen=True, slots=True)
class RememberedOffer:
    linkedin_id: str
    title: str
    company: str
    url: str
    description: str = field(default="", repr=False)


@dataclass(frozen=True, slots=True)
class OfferChoice:
    linkedin_id: str
    title: str
    company: str


class SemanticMemory(Protocol):
    def save_profile(self, profile: str) -> None: ...

    def save_offer(self, record: OfferMemoryRecord) -> None: ...

    def forget_offers_saved_before(self, cutoff: date) -> int: ...

    def find_offer(self, linkedin_id: str) -> RememberedOffer | None: ...

    def list_offers(self) -> tuple[OfferChoice, ...]: ...


class TrackedApplicationStore(Protocol):
    def find(self, linkedin_id: str) -> TrackedApplication | None: ...

    def save(self, application: TrackedApplication) -> None: ...

    def list_all(self) -> tuple[TrackedApplication, ...]: ...


class StageClassifier(Protocol):
    def classify(self, message: str) -> StageReading: ...


@dataclass(frozen=True, slots=True)
class BriefRequest:
    title: str
    company: str
    description: str = field(repr=False)
    profile: str = field(repr=False)


class BriefGenerator(Protocol):
    def generate(self, request: BriefRequest) -> BriefContent: ...


class ApplicationBriefStore(Protocol):
    def find(self, linkedin_id: str) -> ApplicationBrief | None: ...

    def save(self, brief: ApplicationBrief) -> None: ...

    def list_ids(self) -> frozenset[str]: ...


class CvSource(Protocol):
    def read_cv(self) -> MasterCv: ...


@dataclass(frozen=True, slots=True, repr=False)
class CvAdaptationRequest:
    title: str
    company: str
    description: str
    headline: str
    summary: tuple[str, ...]
    achievements: tuple[tuple[str, ...], ...]
    skills: tuple[CvSkillCategory, ...]
    language: Literal["en"] = field(default=CV_ADAPTATION_LANGUAGE, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class CvVerificationRequest:
    language: CvLanguage
    fragments: tuple[CvVerificationFragment, ...]


_CV_ADAPTER_MESSAGES = {
    "invalid_config": "La configuración de Ollama para el CV es inválida.",
    "ollama_unavailable": "Ollama no está disponible.",
    "model_not_found": "Falta el modelo de Ollama para adaptar el CV.",
    "invalid_response": "Ollama devolvió una adaptación de CV inválida.",
}


class CvAdapterError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(_CV_ADAPTER_MESSAGES[reason])
        self.reason = reason


class CvAdapter(Protocol):
    def adapt_cv(self, request: CvAdaptationRequest) -> CvSelection: ...

    def verify_cv(self, request: CvVerificationRequest) -> frozenset[int]:
        """Devuelve los identificadores rechazados de una respuesta completa."""
        ...


@dataclass(frozen=True, slots=True, repr=False)
class PublishedCv:
    html: str
    pdf_path: Path
    cleanup_pending: bool = False


class CvPublisher(Protocol):
    def publish_cv(self, linkedin_id: str, cv: AdaptedCv) -> PublishedCv: ...


@dataclass(frozen=True, slots=True, repr=False)
class CoverLetterRequest:
    title: str
    company: str
    description: str
    profile: str
    cv: str
    corrections: tuple[str, ...] = ()
    language: CvLanguage = "en"


class CoverLetterGenerator(Protocol):
    def generate_cover_letter(
        self, request: CoverLetterRequest
    ) -> CoverLetterDraft: ...


class PublishedCvSource(Protocol):
    def read_published_cv(self, linkedin_id: str) -> str | None: ...


class CoverLetterStore(Protocol):
    def has_cover_letter(self, linkedin_id: str) -> bool: ...

    def publish_cover_letter(
        self, linkedin_id: str, markdown: str, *, replace_existing: bool
    ) -> Path: ...


class RunLogWriter(Protocol):
    def write(self, log: RunLog) -> None: ...


@dataclass(frozen=True, slots=True)
class OfferDetail:
    description: str
    employee_range: tuple[int, int] | None = None
    founded_year: int | None = None
    verified_page: bool = False
    staffing_agency_or_consultancy: bool = False
    repost: bool = False
    hiring_contact: str | None = field(default=None, repr=False)
    title: str | None = None
    company: str | None = None


OfferNotOpenedReason = Literal["offer_card_not_found", "offer_not_loaded"]


class OfferNotOpenedError(Exception):
    reason: OfferNotOpenedReason


class SearchFailedError(Exception):
    reason: str


class JobSearchPage(Protocol):
    async def open_jobs_page(self) -> None: ...

    async def read_signal(self) -> EmergencyDetection | None: ...

    def check_locations(self, locations: Sequence[str]) -> None: ...

    async def type_query(self, plan: Sequence[Keystroke]) -> None: ...

    async def submit_search(self) -> None: ...

    async def pick_location(self, location: str, plan: Sequence[Keystroke]) -> None: ...

    async def filter_last_24_hours(self) -> None: ...

    async def pause(self, seconds: float) -> None: ...

    async def scroll_results(self, pauses: Sequence[float]) -> None: ...

    async def read_job_cards(self) -> tuple[JobOffer, ...]: ...

    async def open_offer(self, linkedin_id: str) -> None: ...

    async def read_offer_detail(self) -> OfferDetail: ...
