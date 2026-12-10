import asyncio
import getpass
import html
import os
import random
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import cache, partial
from pathlib import Path

from job_helper.application.build_application_board import (
    ApplicationBoard,
    BoardCard,
    BuildApplicationBoard,
    make_build_application_board,
)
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
from job_helper.application.list_preparation_offers import (
    ListPreparationOffers,
    make_list_preparation_offers,
)
from job_helper.application.mark_offer import (
    MarkedOffer,
    MarkOffer,
    make_mark_offer,
)
from job_helper.application.ports import CvPublisher, OfferChoice
from job_helper.application.prepare_application_brief import (
    PrepareApplicationBrief,
    PreparedBrief,
    make_prepare_application_brief,
)
from job_helper.application.prepare_application_cv import (
    PrepareApplicationCv,
    PreparedCv,
    make_prepare_application_cv,
)
from job_helper.application.prepare_cover_letter import (
    CoverLetterProfileError,
    PrepareCoverLetter,
    PreparedCoverLetter,
    make_prepare_cover_letter,
)
from job_helper.application.search_offers import (
    FoundOffers,
    SearchOffers,
    make_search_offers,
)
from job_helper.application.start_run import ActiveRun, StartRun, make_start_run
from job_helper.application.update_application_stage import (
    UpdateApplicationStage,
    UpdatedApplication,
    make_update_application_stage,
)
from job_helper.domain.application_tracking import ApplicationStage, NextStep
from job_helper.domain.emergency_stop import EmergencySignal
from job_helper.domain.offer_state import OfferStatus
from job_helper.infrastructure.ai.mem0_memory import (
    Mem0SemanticMemory,
    Mem0Settings,
    SemanticMemoryError,
)
from job_helper.infrastructure.ai.ollama_brief_generator import (
    BriefGeneratorError,
    BriefGeneratorSettings,
    OllamaBriefGenerator,
)
from job_helper.infrastructure.ai.ollama_cover_letter_generator import (
    CoverLetterGeneratorError,
    CoverLetterGeneratorSettings,
    OllamaCoverLetterGenerator,
)
from job_helper.infrastructure.ai.ollama_cv_adapter import (
    CvAdapterError,
    CvAdapterSettings,
    OllamaCvAdapter,
)
from job_helper.infrastructure.ai.ollama_stage_classifier import (
    OllamaStageClassifier,
    StageClassifierError,
    StageClassifierSettings,
)
from job_helper.infrastructure.browser.chrome_pdf import ChromePdfPrinter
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
from job_helper.infrastructure.storage.application_brief_store import (
    SqliteApplicationBriefStore,
)
from job_helper.infrastructure.storage.application_cv_files import (
    ApplicationCvFiles,
    CvPublicationError,
)
from job_helper.infrastructure.storage.cover_letter_files import (
    CoverLetterFileError,
    CoverLetterFiles,
)
from job_helper.infrastructure.storage.criteria_file import (
    CriteriaFileError,
    load_criteria,
)
from job_helper.infrastructure.storage.cv_file import CvFile, CvFileError
from job_helper.infrastructure.storage.emergency_lock_file import EmergencyLockFile
from job_helper.infrastructure.storage.offer_state_store import SqliteOfferStateStore
from job_helper.infrastructure.storage.profile_file import (
    ProfileFile,
    ProfileFileError,
)
from job_helper.infrastructure.storage.run_log_file import RunLogFile
from job_helper.infrastructure.storage.tracked_application_store import (
    SqliteTrackedApplicationStore,
)
from job_helper.presentation import notebook
from job_helper.presentation.cv_html import (
    CV_CLEANUP_PENDING_TEXT,
    ApplicationCvPreview,
    render_cv_html,
)
from job_helper.shared.errors import DomainError

CHROME_PATH = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CHROME_PROFILE_DIR = Path(".job-helper/chrome-profile")
CHROME_PORT_FILE = Path("data/chrome-port")
EMERGENCY_LOCK_FILE = Path("data/emergency-stop.lock")
_SIGNAL_RECOVERY_STEPS = (
    "La verificación puede ser invisible. Usa la ventana de Chrome que sigue abierta; "
    f"después cierra Chrome, borra {EMERGENCY_LOCK_FILE} y"
)
SIGNAL_RECOVERY_TEXT = f"{_SIGNAL_RECOVERY_STEPS} vuelve a ejecutar la celda."
RUN_LOG_DIR = Path("data/runs")
PROFILE_FILE = Path("profile.md")
CRITERIA_FILE = Path("criteria.yaml")
CV_FILE = Path("cv.md")
APPLICATION_CV_DIR = Path("data/applications")
OFFER_STATE_FILE = Path("data/offer-state.sqlite")
OLLAMA_URL = "http://127.0.0.1:11434"
CHAT_MODEL = "qwen3:4b-instruct"
EMBEDDING_MODEL = "nomic-embed-text"
EMBEDDING_DIMS = 768
MEMORY_DATA_DIR = Path("data")
OFFER_STATUS_LABELS = {
    OfferStatus.SEEN: "vista",
    OfferStatus.REJECTED: "rechazada",
    OfferStatus.APPLIED: "solicitada",
}
STAGE_LABELS = {
    ApplicationStage.APPLIED: "Solicitada",
    ApplicationStage.RESPONDED: "Respondida",
    ApplicationStage.INTERVIEW: "Entrevista",
    ApplicationStage.OFFER: "Oferta",
    ApplicationStage.REJECTED: "Rechazada",
}
NEXT_STEP_LABELS = {
    NextStep.WAIT_FOR_RESPONSE: "esperar respuesta",
    NextStep.PREPARE_INTERVIEW: "preparar la entrevista",
    NextStep.SEND_DOCUMENTS: "enviar documentación",
    NextStep.REPLY_TO_RECRUITER: "responder al reclutador",
    NextStep.NEGOTIATE_OFFER: "negociar la oferta",
    NextStep.NONE: "nada",
}
TECHNICAL_ERROR_TEXT = "Ha ocurrido un error técnico."
BRIEF_SECTION_LABELS = {
    "role": "El puesto",
    "pitch": "Cómo presentarte",
    "interviews": "Entrevistas probables",
    "preparation": "Qué preparar",
}
SCORE_LABELS = (
    ("stack_fit", "encaje del stack"),
    ("seniority", "nivel"),
    ("modality_and_location", "modalidad y ubicación"),
    ("salary", "salario"),
    ("company_trust", "confianza en la empresa"),
    ("company_size", "tamaño de la empresa"),
)
# El cliente local de memoria conserva sus conexiones en el hilo que las abre.
_NOTEBOOK_EXECUTOR = ThreadPoolExecutor(max_workers=1)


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
        offer_state=SqliteOfferStateStore(OFFER_STATE_FILE, clock=_utc_now),
        applications=SqliteTrackedApplicationStore(OFFER_STATE_FILE),
        memory=_semantic_memory(),
        clock=_utc_now,
    )


def update_application_stage() -> Callable[
    [UpdateApplicationStage], UpdatedApplication
]:
    return make_update_application_stage(
        applications=SqliteTrackedApplicationStore(OFFER_STATE_FILE),
        classifier=OllamaStageClassifier(
            StageClassifierSettings(ollama_url=OLLAMA_URL, model=CHAT_MODEL)
        ),
        clock=_utc_now,
    )


def prepare_application_brief() -> Callable[[PrepareApplicationBrief], PreparedBrief]:
    return make_prepare_application_brief(
        applications=SqliteTrackedApplicationStore(OFFER_STATE_FILE),
        briefs=SqliteApplicationBriefStore(OFFER_STATE_FILE),
        memory=_semantic_memory(),
        profile_source=ProfileFile(PROFILE_FILE),
        generator=OllamaBriefGenerator(
            BriefGeneratorSettings(ollama_url=OLLAMA_URL, model=CHAT_MODEL)
        ),
        clock=_utc_now,
    )


def prepare_application_cv(
    *, publisher: CvPublisher | None = None
) -> Callable[[PrepareApplicationCv], PreparedCv]:
    if publisher is None:
        printer = ChromePdfPrinter(chrome_path=CHROME_PATH)
        publisher = ApplicationCvFiles(
            root=APPLICATION_CV_DIR,
            render_html=render_cv_html,
            print_pdf=printer.print_pdf,
        )
    return make_prepare_application_cv(
        memory=_semantic_memory(),
        cv_source=CvFile(CV_FILE),
        adapter=OllamaCvAdapter(
            CvAdapterSettings(ollama_url=OLLAMA_URL, model=CHAT_MODEL)
        ),
        publisher=publisher,
    )


def prepare_cover_letter() -> Callable[[PrepareCoverLetter], PreparedCoverLetter]:
    files = CoverLetterFiles(root=APPLICATION_CV_DIR)
    return make_prepare_cover_letter(
        memory=_semantic_memory(),
        cv_source=CvFile(CV_FILE),
        profile_source=ProfileFile(PROFILE_FILE),
        published_cv=files,
        generator=OllamaCoverLetterGenerator(
            CoverLetterGeneratorSettings(ollama_url=OLLAMA_URL, model=CHAT_MODEL)
        ),
        letters=files,
    )


def list_preparation_offers() -> Callable[
    [ListPreparationOffers], tuple[OfferChoice, ...]
]:
    return make_list_preparation_offers(
        memory=_semantic_memory(),
        applications=SqliteTrackedApplicationStore(OFFER_STATE_FILE),
    )


def build_application_board() -> Callable[[BuildApplicationBoard], ApplicationBoard]:
    return make_build_application_board(
        applications=SqliteTrackedApplicationStore(OFFER_STATE_FILE),
        briefs=SqliteApplicationBriefStore(OFFER_STATE_FILE),
        clock=_utc_now,
    )


class NotebookError(Exception):
    def __init__(self, reason: str, missing: tuple[str, ...] = ()) -> None:
        messages = {
            "project_root_not_found": "Falta pyproject.toml en el directorio de "
            "trabajo y en sus carpetas superiores.",
            "missing_requirements": f"Falta: {', '.join(missing)}.",
            "invalid_offer_id": "El ID de LinkedIn no puede estar vacío ni "
            "tener espacios.",
            "empty_message": "El mensaje no puede estar vacío.",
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


def describe_error(
    error: Exception, *, signal_recovery: str = SIGNAL_RECOVERY_TEXT
) -> str:
    if _is_signal_stop(error):
        return f"{error.code}: {error.message} {signal_recovery}"
    if isinstance(error, DomainError):
        return f"{error.code}: {error.message}"
    if isinstance(error, CvPublicationError) and error.cleanup_pending:
        return f"{error.reason}: {error}\n{CV_CLEANUP_PENDING_TEXT}"
    if isinstance(
        error,
        NotebookError
        | CriteriaFileError
        | ProfileFileError
        | ChromeSessionError
        | LinkedInSearchError
        | SemanticMemoryError
        | StageClassifierError
        | BriefGeneratorError
        | CvFileError
        | CvAdapterError
        | CvPublicationError
        | CoverLetterProfileError
        | CoverLetterGeneratorError
        | CoverLetterFileError,
    ):
        return f"{error.reason}: {error}"
    return TECHNICAL_ERROR_TEXT


def check_requirements(start: Path | None = None, *, include_cv: bool = False) -> str:
    return _NOTEBOOK_EXECUTOR.submit(
        _check_requirements, start, include_cv=include_cv
    ).result()


def _check_requirements(start: Path | None, *, include_cv: bool = False) -> str:
    try:
        root = find_project_root(start or Path.cwd())
        if root is None:
            raise NotebookError("project_root_not_found")
        os.chdir(root)
        missing = find_missing_requirements()
        if missing:
            raise NotebookError("missing_requirements", missing)
        if include_cv:
            CvFile(CV_FILE).read_cv()
            return "Todo listo: perfil, criterios, Ollama, modelos y CV."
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


def _check_offer_id(linkedin_id: str) -> None:
    if not linkedin_id or any(char.isspace() for char in linkedin_id):
        raise NotebookError("invalid_offer_id")


def _mark(linkedin_id: str, status: OfferStatus) -> str:
    _check_offer_id(linkedin_id)
    marked = mark_offer()(MarkOffer(linkedin_id, status))
    label = OFFER_STATUS_LABELS[marked.status]
    text = f"Oferta {marked.linkedin_id} marcada como {label}."
    if marked.tracking_stage is not None:
        stage = STAGE_LABELS[marked.tracking_stage]
        text += f" Está en el seguimiento, en la etapa {stage}."
    return text


def mark_offer_rejected(linkedin_id: str) -> str:
    try:
        return _mark(linkedin_id, OfferStatus.REJECTED)
    except Exception as error:  # noqa: BLE001
        return describe_error(error)


def mark_offer_applied(
    linkedin_id: str, *, brief_hint: str = "Ábrela con show_application_brief."
) -> str:
    try:
        text = _mark(linkedin_id, OfferStatus.APPLIED)
    except Exception as error:  # noqa: BLE001
        return describe_error(error)

    try:
        prepare_application_brief()(PrepareApplicationBrief(linkedin_id))
    except Exception as error:  # noqa: BLE001
        return (
            f"{text} No se pudo generar la hoja de preparación. {describe_error(error)}"
        )
    return f"{text} Hoja lista. {brief_hint}"


def forget_old_offers_now() -> str:
    try:
        forgotten = forget_old_offers()(ForgetOldOffers())
        return f"Ofertas olvidadas: {forgotten.count}."
    except Exception as error:  # noqa: BLE001
        return describe_error(error)


def update_application_from_message(
    linkedin_id: str, read_message: Callable[[str], str] = getpass.getpass
) -> str:
    try:
        _check_offer_id(linkedin_id)
        message = read_message("Pega el correo o la nota (no se muestra): ")
        if not message.strip():
            raise NotebookError("empty_message")
        updated = update_application_stage()(
            UpdateApplicationStage(linkedin_id, message)
        )
        stage = STAGE_LABELS[updated.stage]
        next_step = NEXT_STEP_LABELS[updated.next_step]
        if not updated.changed:
            return (
                f"Solicitud {updated.linkedin_id} sin cambios: etapa {stage}, "
                f"siguiente paso {next_step}."
            )
        return (
            f"Solicitud {updated.linkedin_id}: etapa {stage}, "
            f"siguiente paso {next_step}."
        )
    except Exception as error:  # noqa: BLE001
        return describe_error(error)


class ApplicationBoardHtml:
    def __init__(self, html_text: str) -> None:
        self._html = html_text

    def _repr_html_(self) -> str:
        return self._html


def _offer_link(url: str) -> str:
    if not url.startswith(("https://", "http://")):
        return ""
    return f' <a href="{html.escape(url, quote=True)}">enlace</a>'


def _board_card(card: BoardCard) -> str:
    name = html.escape(card.title or card.linkedin_id)
    company = html.escape(card.company)
    step = html.escape(NEXT_STEP_LABELS[card.next_step])
    brief = "<br>Hoja lista" if card.brief_ready else ""
    return (
        '<div style="border:1px solid #ccc;border-radius:4px;'
        'padding:6px;margin-bottom:6px">'
        f"<strong>{name}</strong><br>{company}{_offer_link(card.url)}<br>"
        f"Siguiente paso: {step}<br>{card.days_in_stage} días en la etapa{brief}</div>"
    )


def format_application_board(board: ApplicationBoard) -> str:
    summary = board.summary
    parts = ['<div style="font-family:sans-serif">']
    if board.follow_ups:
        parts.append("<h4>Seguimientos pendientes</h4><ul>")
        for card in board.follow_ups:
            name = html.escape(card.title or card.linkedin_id)
            stage = html.escape(STAGE_LABELS[card.stage])
            parts.append(
                f"<li>{name} ({html.escape(card.company)}): {stage}, "
                f"{card.days_in_stage} días</li>"
            )
        parts.append("</ul>")
    parts.append(
        "<p>Últimos 7 días: "
        f"solicitadas {summary.applied}, respondidas {summary.responded}, "
        f"entrevistas {summary.interviews}, ofertas {summary.offers}. "
        f"Seguimientos pendientes: {summary.pending_follow_ups}.</p>"
    )
    parts.append('<div style="display:flex;gap:8px;align-items:flex-start">')
    for column in board.columns:
        parts.append(
            '<div style="flex:1;min-width:0">'
            f"<h4>{html.escape(STAGE_LABELS[column.stage])} "
            f"({len(column.cards)})</h4>"
        )
        parts.extend(_board_card(card) for card in column.cards)
        parts.append("</div>")
    parts.append("</div></div>")
    return "".join(parts)


def show_application_board() -> ApplicationBoardHtml:
    try:
        board = build_application_board()(BuildApplicationBoard())
        return ApplicationBoardHtml(format_application_board(board))
    except Exception as error:  # noqa: BLE001
        return ApplicationBoardHtml(f"<p>{html.escape(describe_error(error))}</p>")


class ApplicationBriefHtml:
    def __init__(self, html_text: str) -> None:
        self._html = html_text

    def _repr_html_(self) -> str:
        return self._html


def format_application_brief(prepared: PreparedBrief) -> str:
    title = html.escape(prepared.title or prepared.linkedin_id)
    company = html.escape(prepared.company)
    date = prepared.generated_at.astimezone(UTC).date().isoformat()
    parts = [
        '<article style="font-family:sans-serif;max-width:70ch;overflow-wrap:anywhere">',
        f"<h3>{title}</h3>",
        f"<p>{company}{_offer_link(prepared.url)}<br>",
        f'Generada el <time datetime="{date}">{date}</time> (UTC)</p>',
    ]
    for section, label in BRIEF_SECTION_LABELS.items():
        parts.append(f"<h4>{label}</h4><ul>")
        parts.extend(
            f"<li>{html.escape(point)}</li>" for point in getattr(prepared, section)
        )
        parts.append("</ul>")
    parts.append("</article>")
    return "".join(parts)


def show_application_brief(
    linkedin_id: str, *, include_remembered: bool = False
) -> ApplicationBriefHtml:
    try:
        _check_offer_id(linkedin_id)
        prepared = prepare_application_brief()(
            PrepareApplicationBrief(linkedin_id, include_remembered=include_remembered)
        )
        return ApplicationBriefHtml(format_application_brief(prepared))
    except Exception as error:  # noqa: BLE001
        return ApplicationBriefHtml(f"<p>{html.escape(describe_error(error))}</p>")


def show_application_cv(linkedin_id: str) -> ApplicationCvPreview:
    prepared = prepare_application_cv()(PrepareApplicationCv(linkedin_id))
    return ApplicationCvPreview(
        prepared.html, prepared.pdf_path, cleanup_pending=prepared.cleanup_pending
    )


def show_cover_letter(linkedin_id: str, *, replace_existing: bool = False) -> str:
    try:
        prepared = prepare_cover_letter()(
            PrepareCoverLetter(linkedin_id, replace_existing=replace_existing)
        )
    except DomainError as error:
        if error.code == "cover_letter.draft.replacement_required":
            raise notebook.CoverLetterReplacementRequired(
                describe_error(error)
            ) from error
        raise
    return f"Archivo guardado en {prepared.path}\n\n{prepared.markdown}"


async def _run_notebook_operation[Result](operation: Callable[[], Result]) -> Result:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_NOTEBOOK_EXECUTOR, operation)


def _offer_option(linkedin_id: str, title: str, company: str) -> tuple[str, str]:
    label = f"{title or 'Oferta sin título'} — {company or 'Empresa sin indicar'}"
    return label, linkedin_id


def show_daily_shortlist_interface() -> notebook.VBox:
    async def search() -> tuple[str, notebook.OfferOptions]:
        shortlist = await _run_notebook_operation(
            lambda: asyncio.run(run_daily_shortlist())
        )
        options = tuple(
            _offer_option(item.offer.linkedin_id, item.offer.title, item.offer.company)
            for item in shortlist.offers
        )
        return format_daily_shortlist(shortlist), options

    return notebook.make_daily_shortlist_interface(
        search=search,
        reject=lambda linkedin_id: _run_notebook_operation(
            partial(mark_offer_rejected, linkedin_id)
        ),
        mark_applied=lambda linkedin_id: _run_notebook_operation(
            partial(
                mark_offer_applied,
                linkedin_id,
                brief_hint="Ábrela desde el notebook de preparación.",
            )
        ),
        forget=lambda: _run_notebook_operation(forget_old_offers_now),
        describe_error=partial(
            describe_error,
            signal_recovery=f"{_SIGNAL_RECOVERY_STEPS} pulsa «Buscar ofertas» otra vez.",
        ),
    )


def show_applications_interface() -> notebook.VBox:
    def read_board() -> tuple[ApplicationBoardHtml, notebook.OfferOptions]:
        board = build_application_board()(BuildApplicationBoard())
        options = tuple(
            _offer_option(card.linkedin_id, card.title, card.company)
            for column in board.columns
            for card in column.cards
        )
        return ApplicationBoardHtml(format_application_board(board)), options

    def update(linkedin_id: str, message: str) -> Awaitable[str]:
        return _run_notebook_operation(
            partial(update_application_from_message, linkedin_id, lambda _: message)
        )

    return notebook.make_applications_interface(
        read_board=lambda: _run_notebook_operation(read_board),
        update=update,
        describe_error=describe_error,
    )


def show_prepare_application_interface() -> notebook.VBox:
    def read_options() -> notebook.OfferOptions:
        return tuple(
            _offer_option(offer.linkedin_id, offer.title, offer.company)
            for offer in list_preparation_offers()(ListPreparationOffers())
        )

    return notebook.make_prepare_application_interface(
        read_options=lambda: _run_notebook_operation(read_options),
        show_brief=lambda linkedin_id: _run_notebook_operation(
            partial(show_application_brief, linkedin_id, include_remembered=True)
        ),
        show_cv=lambda linkedin_id: _run_notebook_operation(
            partial(show_application_cv, linkedin_id)
        ),
        show_cover_letter=lambda linkedin_id, replace_existing: _run_notebook_operation(
            partial(show_cover_letter, linkedin_id, replace_existing=replace_existing)
        ),
        describe_error=describe_error,
    )
