from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from job_helper.domain.emergency_stop import EmergencySignal, SignalOrigin


class PageKind(StrEnum):
    SEARCH = "search"
    OFFER = "offer"
    PROFILE = "profile"
    OTHER = "other"


class RunNotice(StrEnum):
    ZERO_CARDS = "zero_cards"
    OFFER_CARD_NOT_FOUND = "offer_card_not_found"
    OFFER_NOT_LOADED = "offer_not_loaded"
    SEARCH_BOX_NOT_FOUND = "search_box_not_found"
    RESULTS_NOT_LOADED = "results_not_loaded"
    LOCATION_FILTER_NOT_FOUND = "location_filter_not_found"
    LOCATION_MISMATCH = "location_mismatch"
    DATE_FILTER_NOT_FOUND = "date_filter_not_found"


class RunResult(StrEnum):
    COMPLETED = "completed"
    STOPPED = "stopped"
    LOCKED = "locked"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class PageVisit:
    kind: PageKind
    at: datetime
    linkedin_id: str | None


@dataclass(frozen=True, slots=True)
class RunLimits:
    max_searches: int
    max_offers_opened: int
    max_profiles_visited: int


@dataclass(frozen=True, slots=True)
class RunCounts:
    searches: int
    offers_opened: int
    profiles_visited: int


@dataclass(frozen=True, slots=True)
class RunLog:
    run_id: str
    started_at: datetime
    finished_at: datetime
    duration_seconds: float
    limits: RunLimits
    counts: RunCounts
    pages: tuple[PageVisit, ...]
    paused_seconds: float
    signal: EmergencySignal | None
    signal_mark: str | None
    signal_origin: SignalOrigin | None
    notices: tuple[RunNotice, ...]
    result: RunResult
    error: str | None
