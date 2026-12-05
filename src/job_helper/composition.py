import os
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

from job_helper.application.build_daily_shortlist import (
    BuildDailyShortlist,
    DailyShortlist,
    ShortlistedOffer,
    make_build_daily_shortlist,
)
from job_helper.application.forget_old_offers import (
    ForgetOldOffers,
    ForgottenOffers,
    make_forget_old_offers,
)
from job_helper.application.mark_offer import (
    MarkedOffer,
    MarkOffer,
    make_mark_offer,
)
from job_helper.application.search_offers import (
    FoundOffers,
    SearchOffers,
    make_search_offers,
)
from job_helper.application.start_run import ActiveRun, StartRun, make_start_run
from job_helper.domain.emergency_stop import EmergencySignal
from job_helper.domain.offer_state import OfferStatus
from job_helper.infrastructure.ai.mem0_memory import (
    Mem0SemanticMemory,
    Mem0Settings,
    SemanticMemoryError,
)
from job_helper.infrastructure.browser.chrome_session import (
    ChromeSession,
    ChromeSessionError,
    run_first_login,
)
from job_helper.infrastructure.browser.linkedin_search import (
    BrowserPage,
    LinkedInJobSearch,
    LinkedInSearchError,
)
from job_helper.infrastructure.browser.pacing import wait
from job_helper.infrastructure.storage.criteria_file import (
    CriteriaFileError,
    load_criteria,
)
from job_helper.infrastructure.storage.emergency_lock_file import EmergencyLockFile
from job_helper.infrastructure.storage.offer_state_store import SqliteOfferStateStore
from job_helper.infrastructure.storage.profile_file import (
    ProfileFile,
    ProfileFileError,
)
from job_helper.infrastructure.storage.run_log_file import RunLogFile
from job_helper.shared.errors import DomainError

CHROME_PATH = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CHROME_PROFILE_DIR = Path(".job-helper/chrome-profile")
CHROME_PORT_FILE = Path("data/chrome-port")
EMERGENCY_LOCK_FILE = Path("data/emergency-stop.lock")
SIGNAL_RECOVERY_TEXT = (
    "La verificación puede ser invisible. Usa la ventana de Chrome que sigue abierta; "
    f"después cierra Chrome, borra {EMERGENCY_LOCK_FILE} y vuelve a ejecutar la celda."
)
RUN_LOG_DIR = Path("data/runs")
PROFILE_FILE = Path("profile.md")
CRITERIA_FILE = Path("criteria.yaml")
OFFER_STATE_FILE = Path("data/offer-state.sqlite")
OLLAMA_URL = "http://127.0.0.1:11434"
CHAT_MODEL = "qwen3:4b-instruct"
EMBEDDING_MODEL = "nomic-embed-text"
EMBEDDING_DIMS = 768
MEMORY_DATA_DIR = Path("data")
TECHNICAL_ERROR_TEXT = "Ha ocurrido un error técnico."
SCORE_LABELS = (
    ("stack_fit", "encaje del stack"),
    ("seniority", "nivel"),
    ("modality_and_location", "modalidad y ubicación"),
    ("salary", "salario"),
    ("company_trust", "confianza en la empresa"),
    ("company_size", "tamaño de la empresa"),
)


def chrome_session() -> ChromeSession:
    return ChromeSession(
        chrome_path=CHROME_PATH,
        profile_dir=CHROME_PROFILE_DIR,
        port_file=CHROME_PORT_FILE,
    )


def first_login() -> None:
    run_first_login(chrome_path=CHROME_PATH, profile_dir=CHROME_PROFILE_DIR)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@cache
def _semantic_memory() -> Mem0SemanticMemory:
    return Mem0SemanticMemory(
        Mem0Settings(
            data_dir=MEMORY_DATA_DIR,
            ollama_url=OLLAMA_URL,
            chat_model=CHAT_MODEL,
            embedding_model=EMBEDDING_MODEL,
            embedding_dims=EMBEDDING_DIMS,
        )
    )


def start_run(command: StartRun) -> ActiveRun:
    return make_start_run(
        lock_store=EmergencyLockFile(EMERGENCY_LOCK_FILE),
        log_writer=RunLogFile(RUN_LOG_DIR),
        clock=_utc_now,
    )(command)


def search_offers(
    page: BrowserPage, run: ActiveRun
) -> Callable[[SearchOffers], Awaitable[FoundOffers]]:
    return make_search_offers(
        search_page=LinkedInJobSearch(page, wait=wait),
        run=run,
        rng=random.Random(),
    )


def build_daily_shortlist(
    page: BrowserPage,
) -> Callable[[BuildDailyShortlist], Awaitable[DailyShortlist]]:
    return make_build_daily_shortlist(
        start_run=start_run,
        search_offers=lambda run: search_offers(page, run),
        profile_source=ProfileFile(PROFILE_FILE),
        offer_state=SqliteOfferStateStore(OFFER_STATE_FILE, clock=_utc_now),
        memory=_semantic_memory(),
        clock=_utc_now,
        wait=wait,
    )


def forget_old_offers() -> Callable[[ForgetOldOffers], ForgottenOffers]:
    return make_forget_old_offers(memory=_semantic_memory(), clock=_utc_now)


def mark_offer() -> Callable[[MarkOffer], MarkedOffer]:
    return make_mark_offer(
        offer_state=SqliteOfferStateStore(OFFER_STATE_FILE, clock=_utc_now)
    )


class NotebookError(Exception):
    def __init__(self, reason: str, missing: tuple[str, ...] = ()) -> None:
        messages = {
            "project_root_not_found": "Falta pyproject.toml en el directorio de "
            "trabajo y en sus carpetas superiores.",
            "missing_requirements": f"Falta: {', '.join(missing)}.",
            "invalid_offer_id": "El ID de LinkedIn no puede estar vacío ni "
            "tener espacios.",
        }
        super().__init__(messages[reason])
        self.reason = reason
        self.missing = missing


def find_project_root(start: Path) -> Path | None:
    start = start.resolve()
    for folder in (start, *start.parents):
        if (folder / "pyproject.toml").is_file():
            return folder
    return None


def find_missing_requirements() -> tuple[str, ...]:
    missing = [
        str(path) for path in (PROFILE_FILE, CRITERIA_FILE) if not path.is_file()
    ]
    try:
        _semantic_memory().connect()
    except SemanticMemoryError as error:
        if error.reason == "ollama_unavailable":
            missing.append("Ollama")
        elif error.reason == "model_not_found":
            missing.append(
                CHAT_MODEL if error.field == "chat_model" else EMBEDDING_MODEL
            )
        else:
            raise
    return tuple(missing)


_SIGNAL_STOP_CODES = frozenset(
    f"run.emergency_stop.{signal.value}" for signal in EmergencySignal
)


def _is_signal_stop(error: BaseException) -> bool:
    return isinstance(error, DomainError) and error.code in _SIGNAL_STOP_CODES


def describe_error(error: Exception) -> str:
    if _is_signal_stop(error):
        return f"{error.code}: {error.message} {SIGNAL_RECOVERY_TEXT}"
    if isinstance(error, DomainError):
        return f"{error.code}: {error.message}"
    if isinstance(
        error,
        NotebookError
        | CriteriaFileError
        | ProfileFileError
        | ChromeSessionError
        | LinkedInSearchError
        | SemanticMemoryError,
    ):
        return f"{error.reason}: {error}"
    return TECHNICAL_ERROR_TEXT


def check_requirements(start: Path | None = None) -> str:
    try:
        root = find_project_root(start or Path.cwd())
        if root is None:
            raise NotebookError("project_root_not_found")
        os.chdir(root)
        missing = find_missing_requirements()
        if missing:
            raise NotebookError("missing_requirements", missing)
        return "Todo listo: perfil, criterios, Ollama y modelos."
    except Exception as error:  # noqa: BLE001
        return describe_error(error)


async def run_daily_shortlist() -> DailyShortlist:
    missing = find_missing_requirements()
    if missing:
        raise NotebookError("missing_requirements", missing)
    criteria = load_criteria(CRITERIA_FILE)
    session = chrome_session()
    await session.open()
    keep_chrome = False
    try:
        return await build_daily_shortlist(session.page)(BuildDailyShortlist(criteria))
    except DomainError as error:
        keep_chrome = _is_signal_stop(error)
        if keep_chrome:
            try:
                await session.keep_open()
            except Exception as release_error:  # noqa: BLE001
                error.add_note(
                    f"No se pudo soltar Chrome: {type(release_error).__name__}"
                )
        raise
    finally:
        if not keep_chrome:
            await session.close()


def _offer_lines(position: int, shortlisted: ShortlistedOffer) -> list[str]:
    offer, score = shortlisted.offer, shortlisted.score
    lines = [f"{position}. {offer.title}", f"   Empresa: {offer.company}"]
    if offer.location:
        lines.append(f"   Ubicación: {offer.location}")
    lines.append(f"   URL: {offer.url}")
    for attribute, label in SCORE_LABELS:
        lines.append(f"   {label}: {getattr(score, attribute)}")
    lines.append(f"   Total: {score.total}")
    signals = []
    if offer.verified_page:
        signals.append("verified_page")
    if offer.employee_range is not None:
        low, high = offer.employee_range
        signals.append(f"employee_count: {low}-{high}")
    if offer.founded_year is not None:
        signals.append(f"company_age: {offer.founded_year}")
    if offer.staffing_agency_or_consultancy:
        signals.append("staffing_agency_or_consultancy")
    if offer.repost:
        signals.append("repost")
    if signals:
        lines.append(f"   Señales: {', '.join(signals)}")
    return lines


def format_daily_shortlist(shortlist: DailyShortlist) -> str:
    if not shortlist.offers:
        return "Ninguna oferta llega al umbral."
    blocks = [
        "\n".join(_offer_lines(position, shortlisted))
        for position, shortlisted in enumerate(shortlist.offers, start=1)
    ]
    return "\n\n".join(blocks)


async def list_daily_shortlist() -> str:
    try:
        return format_daily_shortlist(await run_daily_shortlist())
    except Exception as error:  # noqa: BLE001
        return describe_error(error)


def _mark(linkedin_id: str, status: OfferStatus) -> str:
    try:
        if not linkedin_id or linkedin_id != linkedin_id.strip() or " " in linkedin_id:
            raise NotebookError("invalid_offer_id")
        marked = mark_offer()(MarkOffer(linkedin_id, status))
        return f"Oferta {marked.linkedin_id} marcada como {marked.status.value}."
    except Exception as error:  # noqa: BLE001
        return describe_error(error)


def mark_offer_rejected(linkedin_id: str) -> str:
    return _mark(linkedin_id, OfferStatus.REJECTED)


def mark_offer_applied(linkedin_id: str) -> str:
    return _mark(linkedin_id, OfferStatus.APPLIED)


def forget_old_offers_now() -> str:
    try:
        forgotten = forget_old_offers()(ForgetOldOffers())
        return f"Ofertas olvidadas: {forgotten.count}."
    except Exception as error:  # noqa: BLE001
        return describe_error(error)
