import asyncio
import json
import logging
import random
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import Mock

import pytest
from langgraph.store.sqlite import SqliteStore

from job_helper import composition
from job_helper.application.build_application_board import (
    ApplicationBoard,
    BoardCard,
    BoardColumn,
    BoardSummary,
    BuildApplicationBoard,
)
from job_helper.application.ports import RememberedOffer
from job_helper.application.prepare_application_brief import (
    PrepareApplicationBrief,
    PreparedBrief,
)
from job_helper.application.prepare_application_cv import PrepareApplicationCv
from job_helper.application.prepare_cover_letter import (
    CoverLetterProfileError,
    PrepareCoverLetter,
    PreparedCoverLetter,
)
from job_helper.application.run_log import PageKind
from job_helper.application.start_run import StartRun
from job_helper.domain.application_brief import BriefContent
from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    StageReading,
)
from job_helper.domain.criteria import DailyLimits
from job_helper.domain.emergency_stop import (
    EmergencyDetection,
    EmergencySignal,
    SignalOrigin,
    emergency_stop_error,
    ensure_not_locked,
)
from job_helper.domain.job_offer import JobOffer, Modality
from job_helper.domain.offer_scoring import OfferScore
from job_helper.domain.volume_budget import VolumeBudget
from job_helper.infrastructure.ai import ollama_cv_adapter
from job_helper.infrastructure.ai.ollama_brief_generator import BriefGeneratorError
from job_helper.infrastructure.ai.ollama_stage_classifier import StageClassifierError
from job_helper.infrastructure.browser import chrome_pdf, pacing
from job_helper.infrastructure.browser.emergency_signals import detect_emergency_signal
from job_helper.infrastructure.storage.cover_letter_files import CoverLetterFileError
from job_helper.shared.errors import DomainError, ErrorKind


def test_chrome_session_uses_project_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Path]] = []
    sentinel = object()

    def fake_session(**kwargs: Path) -> object:
        calls.append(kwargs)
        return sentinel

    monkeypatch.setattr(composition, "ChromeSession", fake_session)

    assert composition.chrome_session() is sentinel
    assert calls == [
        {
            "chrome_path": composition.CHROME_PATH,
            "profile_dir": Path(".job-helper/chrome-profile"),
            "port_file": Path("data/chrome-port"),
        }
    ]


def test_first_login_uses_project_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Path]] = []

    def fake_first_login(**kwargs: Path) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(composition, "run_first_login", fake_first_login)

    composition.first_login()

    assert calls == [
        {
            "chrome_path": composition.CHROME_PATH,
            "profile_dir": Path(".job-helper/chrome-profile"),
        }
    ]


T0 = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
LIMITS = DailyLimits(5, 50, 5)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    ticks = iter(T0 + timedelta(seconds=n) for n in range(10_000))
    monkeypatch.setattr(composition, "_utc_now", lambda: next(ticks))
    return tmp_path


def command() -> StartRun:
    return StartRun(VolumeBudget(LIMITS))


def complete_run() -> str:
    with composition.start_run(command()) as run:
        run.page_visited(PageKind.SEARCH)
    return run.run_id


def detection(signal: EmergencySignal = EmergencySignal.CAPTCHA) -> EmergencyDetection:
    return EmergencyDetection(signal, "captcha", SignalOrigin.IFRAME)


def stop_run(signal: EmergencySignal = EmergencySignal.CAPTCHA) -> str:
    with pytest.raises(DomainError), composition.start_run(command()) as run:
        run.page_visited(PageKind.SEARCH)
        run.check_signal(detection(signal))
    return run.run_id


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_start_run_uses_project_paths(project: Path) -> None:
    run_id = complete_run()

    assert (project / "data" / "runs" / f"{run_id}.json").is_file()
    assert not (project / "data" / "emergency-stop.lock").exists()

    stop_run()

    assert (project / "data" / "emergency-stop.lock").is_file()


def test_lock_file_blocks_new_runs(project: Path) -> None:
    lock = project / "data" / "emergency-stop.lock"
    lock.parent.mkdir()
    lock.write_text("")

    with pytest.raises(DomainError) as info:
        composition.start_run(command())

    assert info.value.code == "run.emergency_stop.locked"
    (log_file,) = (project / "data" / "runs").glob("*.json")
    log = read_json(log_file)
    assert log["result"] == "locked"
    assert log["pages"] == []
    assert lock.read_text() == ""


def test_deleting_lock_file_allows_new_run(project: Path) -> None:
    stop_run()
    (project / "data" / "emergency-stop.lock").unlink()

    run_id = complete_run()

    log = read_json(project / "data" / "runs" / f"{run_id}.json")
    assert log["result"] == "completed"


def test_lock_file_is_never_deleted(project: Path) -> None:
    stop_run(EmergencySignal.SESSION_CLOSED)
    lock = project / "data" / "emergency-stop.lock"
    content = lock.read_text(encoding="utf-8")

    for _ in range(3):
        with pytest.raises(DomainError):
            composition.start_run(command())
    assert lock.read_text(encoding="utf-8") == content

    lock.unlink()
    complete_run()
    with pytest.raises(RuntimeError), composition.start_run(command()):
        raise RuntimeError("boom")
    assert not lock.exists()


def test_locked_runs_keep_existing_lock_content(project: Path) -> None:
    stop_run()
    lock = project / "data" / "emergency-stop.lock"
    content = lock.read_text(encoding="utf-8")

    with pytest.raises(DomainError), composition.start_run(command()):
        pass

    assert lock.read_text(encoding="utf-8") == content


def test_logs_are_kept_across_runs(project: Path) -> None:
    first = complete_run()
    second = stop_run()
    (project / "data" / "emergency-stop.lock").unlink()
    third = complete_run()
    with pytest.raises(RuntimeError), composition.start_run(command()):
        raise RuntimeError("boom")

    names = sorted(p.name for p in (project / "data" / "runs").glob("*.json"))
    assert len(names) == 4
    assert {f"{first}.json", f"{second}.json", f"{third}.json"} <= set(names)
    assert read_json(project / "data" / "runs" / f"{first}.json")["result"] == (
        "completed"
    )


def test_stopped_run_files_have_no_secrets(project: Path) -> None:
    (project / ".env").write_text("GITHUB_TOKEN=secret-token-marker\n")
    cookie = "li_at=cookie-marker-123"
    (project / "profile.md").write_text("Nombre: persona-marker")
    page_url = "https://www.linkedin.com/jobs/search/?session=page-url-marker"
    frame_url = "https://client-api.arkoselabs.com/fc/gc/?token=frame-url-marker"
    found = detect_emergency_signal(
        url=page_url, title="Empleos", visible_frame_urls=[frame_url]
    )
    assert found is not None

    with (
        pytest.raises(DomainError) as stopped,
        composition.start_run(command()) as run,
    ):
        run.page_visited(PageKind.SEARCH)
        run.page_visited(PageKind.OFFER, "999")
        run.check_signal(found)

    log_file = project / "data" / "runs" / f"{run.run_id}.json"
    lock_file = project / "data" / "emergency-stop.lock"
    assert set(read_json(lock_file)) == {"signal", "detected_at", "run_id"}
    assert set(read_json(log_file)) == {
        "run_id",
        "started_at",
        "finished_at",
        "duration_seconds",
        "limits",
        "counts",
        "pages",
        "paused_seconds",
        "signal",
        "signal_mark",
        "signal_origin",
        "notices",
        "result",
        "error",
    }
    log = read_json(log_file)
    assert (log["signal"], log["signal_mark"], log["signal_origin"]) == (
        "captcha",
        "arkoselabs",
        "iframe",
    )
    for file in (log_file, lock_file):
        text = file.read_text(encoding="utf-8")
        for marker in (
            "secret-token-marker",
            cookie,
            "cookie-marker",
            "persona-marker",
            "page-url-marker",
            "frame-url-marker",
        ):
            assert marker not in text
    error_text = f"{stopped.value} {stopped.value.__notes__ if hasattr(stopped.value, '__notes__') else ''}"
    assert "url-marker" not in error_text


def test_first_login_ignores_lock_file(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop_run()
    calls: list[dict[str, Path]] = []
    monkeypatch.setattr(
        composition, "run_first_login", lambda **kwargs: calls.append(kwargs)
    )

    composition.first_login()

    assert len(calls) == 1
    assert (project / "data" / "emergency-stop.lock").is_file()


def test_search_offers_connects_linkedin_adapter_with_pacing_wait(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = object()
    built: list[tuple[object, object]] = []

    class FakeAdapter:
        def __init__(self, page_arg: object, *, wait: object) -> None:
            built.append((page_arg, wait))

    captured: dict[str, object] = {}
    sentinel = object()

    def fake_make(**kwargs: object) -> object:
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(composition, "LinkedInJobSearch", FakeAdapter)
    monkeypatch.setattr(composition, "make_search_offers", fake_make)

    with composition.start_run(command()) as run:
        result = composition.search_offers(page, run)  # type: ignore[arg-type]

    assert result is sentinel
    assert built == [(page, composition.wait)]
    assert composition.wait is pacing.wait
    assert captured["run"] is run
    assert isinstance(captured["search_page"], FakeAdapter)
    assert isinstance(captured["rng"], random.Random)


def test_build_daily_shortlist_uses_project_paths(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = object()
    captured: dict[str, object] = {}
    sentinel = object()

    def fake_make(**kwargs: object) -> object:
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(composition, "make_build_daily_shortlist", fake_make)
    memory = object()
    monkeypatch.setattr(composition, "_semantic_memory", lambda: memory)

    result = composition.build_daily_shortlist(page)  # type: ignore[arg-type]

    assert result is sentinel
    assert captured["start_run"] is composition.start_run
    assert captured["wait"] is composition.wait
    assert composition.PROFILE_FILE == Path("profile.md")
    assert composition.OFFER_STATE_FILE == Path("data/offer-state.sqlite")
    profile = captured["profile_source"]
    assert isinstance(profile, composition.ProfileFile)
    assert profile._path == Path("profile.md")
    state = captured["offer_state"]
    assert isinstance(state, composition.SqliteOfferStateStore)
    assert state._path == Path("data/offer-state.sqlite")
    assert state._clock is composition._utc_now
    assert captured["clock"] is composition._utc_now
    assert captured["memory"] is memory

    built: list[tuple[object, object]] = []

    class FakeAdapter:
        def __init__(self, page_arg: object, *, wait: object) -> None:
            built.append((page_arg, wait))

    monkeypatch.setattr(composition, "LinkedInJobSearch", FakeAdapter)
    with composition.start_run(command()) as run:
        search = captured["search_offers"](run)  # type: ignore[operator]
    assert callable(search)
    assert built == [(page, composition.wait)]


def test_forget_old_offers_uses_shared_memory(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}
    sentinel = object()

    def fake_make(**kwargs: object) -> object:
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(composition, "make_forget_old_offers", fake_make)
    composition._semantic_memory.cache_clear()
    created: list[composition.Mem0Settings] = []

    class FakeMemory:
        def __init__(self, settings: composition.Mem0Settings) -> None:
            created.append(settings)

    monkeypatch.setattr(composition, "Mem0SemanticMemory", FakeMemory)
    try:
        assert composition.forget_old_offers() is sentinel
        forget_memory = captured["memory"]
        assert captured["clock"] is composition._utc_now

        monkeypatch.setattr(
            composition,
            "make_build_daily_shortlist",
            lambda **kwargs: captured.update(kwargs) or sentinel,
        )
        composition.build_daily_shortlist(object())  # type: ignore[arg-type]
        assert captured["memory"] is forget_memory
    finally:
        composition._semantic_memory.cache_clear()

    assert len(created) == 1
    assert created[0] == composition.Mem0Settings(
        data_dir=Path("data"),
        ollama_url="http://127.0.0.1:11434",
        chat_model="qwen3:4b-instruct",
        embedding_model="nomic-embed-text",
        embedding_dims=768,
    )
    assert not (project / "data").exists()
    assert not (project / ".mem0").exists()


class FakeSession:
    def __init__(self):
        self.opened = 0
        self.closed = 0
        self.kept_open = 0
        self.page = object()

    async def open(self):
        self.opened += 1

    async def close(self):
        self.closed += 1

    async def keep_open(self):
        self.kept_open += 1


SECRET = "VALOR-SECRETO"


def semantic_error(reason: str, field: str | None = None):
    return composition.SemanticMemoryError(reason, field)


def make_shortlisted(
    n: int = 1, total: int = 80, **offer_overrides: object
) -> composition.ShortlistedOffer:
    values: dict[str, object] = {
        "linkedin_id": str(n),
        "title": f"Titulo {n}",
        "company": f"Empresa {n}",
        "modality": Modality.REMOTE,
        "description": "DESCRIPCION-PRIVADA",
        "url": f"https://linkedin.com/jobs/view/{n}",
        "hiring_contact": "CONTACTO-PRIVADO",
    }
    values.update(offer_overrides)
    return composition.ShortlistedOffer(
        JobOffer(**values),  # type: ignore[arg-type]
        OfferScore(11, 12, 13, 14, 15, 16, total),
    )


def shortlist(*offers: composition.ShortlistedOffer) -> composition.DailyShortlist:
    return composition.DailyShortlist(offers)


def test_find_project_root_without_pyproject(tmp_path: Path) -> None:
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)

    assert composition.find_project_root(nested) != tmp_path.resolve()
    (tmp_path / "pyproject.toml").write_text("")
    assert composition.find_project_root(nested) == tmp_path.resolve()
    assert composition.find_project_root(tmp_path) == tmp_path.resolve()


def test_check_requirements_moves_to_project_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "pyproject.toml").write_text("")
    sub = tmp_path / "notebooks"
    sub.mkdir()
    monkeypatch.chdir(sub)
    monkeypatch.setattr(composition, "find_missing_requirements", lambda: ())

    text = composition.check_requirements()

    assert Path.cwd().resolve() == tmp_path.resolve()
    assert "listo" in text


def test_check_requirements_without_project_root_keeps_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(composition, "find_project_root", lambda start: None)

    text = composition.check_requirements()

    assert "pyproject.toml" in text
    assert Path.cwd().resolve() == tmp_path.resolve()


def test_check_requirements_lists_missing_without_file_contents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "pyproject.toml").write_text("")
    (tmp_path / "profile.md").write_text(SECRET)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(composition, "find_missing_requirements", lambda: ("Ollama",))

    text = composition.check_requirements(tmp_path)

    assert "Ollama" in text
    assert SECRET not in text


@pytest.mark.parametrize(
    ("contents", "reason"),
    [
        (None, "not_found"),
        (b"marca-ficticia-de-cv\xff", "unreadable"),
        (b"# marca-ficticia-de-cv", "invalid_format"),
    ],
)
def test_check_requirements_only_checks_cv_when_requested(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, contents, reason
) -> None:
    (tmp_path / "pyproject.toml").touch()
    if contents is not None:
        (tmp_path / "cv.md").write_bytes(contents)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(composition, "find_missing_requirements", lambda: ())

    warning = composition.check_requirements(tmp_path, include_cv=True)
    default = composition.check_requirements(tmp_path)

    assert warning.startswith(f"{reason}:")
    assert "cv.md" in warning
    assert "marca-ficticia-de-cv" not in warning
    assert "listo" in default


def test_check_requirements_accepts_valid_cv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    example = Path(__file__).resolve().parents[1] / "cv.example.md"
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / "cv.md").write_bytes(example.read_bytes())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(composition, "find_missing_requirements", lambda: ())

    status = composition.check_requirements(tmp_path, include_cv=True)

    assert "listo" in status and "CV" in status


def test_prepare_application_cv_wires_root_cv_and_local_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ports = Mock()
    assemble = Mock(return_value=ports.prepare)
    cv_file = Mock(return_value=ports.cv_source)
    adapter = Mock(return_value=ports.adapter)
    monkeypatch.setattr(composition, "_semantic_memory", lambda: ports.memory)
    monkeypatch.setattr(composition, "CvFile", cv_file)
    monkeypatch.setattr(composition, "OllamaCvAdapter", adapter)
    monkeypatch.setattr(composition, "make_prepare_application_cv", assemble)

    assert (
        composition.prepare_application_cv(publisher=ports.publisher) is ports.prepare
    )

    cv_file.assert_called_once_with(Path("cv.md"))
    [invocation] = adapter.call_args_list
    [settings] = invocation.args
    assert settings.ollama_url == "http://127.0.0.1:11434"
    assert settings.model == "qwen3:4b-instruct"
    assemble.assert_called_once_with(
        memory=ports.memory,
        cv_source=ports.cv_source,
        adapter=ports.adapter,
        publisher=ports.publisher,
    )


def test_show_cover_letter_passes_confirmation_and_formats_the_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = Path("data/applications/22/cover_letter.md")
    markdown = "Hola, equipo de Acme\n\nMe interesa el puesto.\n\nAlba Robles\n"
    prepare = Mock(return_value=PreparedCoverLetter("22", markdown, path))
    monkeypatch.setattr(composition, "prepare_cover_letter", lambda: prepare)

    text = composition.show_cover_letter("22", replace_existing=True)

    prepare.assert_called_once_with(PrepareCoverLetter("22", replace_existing=True))
    assert str(path) in text
    assert markdown in text


@pytest.mark.parametrize(
    ("error", "reason", "message"),
    [
        (CoverLetterProfileError(), "profile_unreadable", "perfil"),
        (
            CoverLetterFileError("adapted_cv_unreadable"),
            "adapted_cv_unreadable",
            "CV adaptado",
        ),
        (
            CoverLetterFileError("publication_failed"),
            "publication_failed",
            "publicar",
        ),
    ],
)
def test_describe_cover_letter_error_shows_fixed_reason(
    error: Exception, reason: str, message: str
) -> None:
    text = composition.describe_error(error)

    assert text.startswith(f"{reason}:")
    assert message in text


def test_prepare_application_cv_publishes_and_regenerates_local_pair(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    master_path = project / "cv.md"
    master = """# Alba <Prueba> & Robles

Analista de datos
alba@example.test

## Professional Summary
- Documenté los informes internos.
- Automaticé los informes de inventario.

## Professional Experience
### Analista | Archivo & Datos (Valencia) | 2021–2025
Colaboración con el equipo <Inventario>.

- Elaboré informes para compras & ventas.
- Mantuve el catálogo de datos.

### Técnica | Taller Ficticio (Alicante) | 2018–2021
Apoyo al equipo de operaciones.

- Creé un diccionario de datos.
- Revisé informes de compras.

## Skills
### Prácticas <datos>
- Validación de <datos> & controles

### Tecnologías & herramientas
- Python
- SQL

## Education & Languages
- Grado en Informática & español.
"""
    master_path.write_text(master, encoding="utf-8")
    memory = Mock()
    memory.find_offer.return_value = RememberedOffer(
        "123",
        "Analista",
        "Empresa Ficticia",
        "https://example.test/123",
        "Buscamos a alguien que prepare informes de inventario.",
    )
    use_memory(monkeypatch, memory)
    verified_text = []

    def chat(*, model, messages, format, **_options):
        assert model == "qwen3:4b-instruct"
        assert format["type"] == "object"
        request = json.loads(messages[1]["content"])
        if "offer" in request:
            assert request["offer"] == {
                "title": "Analista",
                "company": "Empresa Ficticia",
                "description": memory.find_offer.return_value.description,
            }
            response = {
                "language": "en",
                "headline": None,
                "summary": [{"index": 1, "text": None}, {"index": 0, "text": None}],
                "skills": [
                    {"category_index": 1, "index": 1, "text": "SQL queries"},
                    {"category_index": 0, "index": 0, "text": None},
                    {"category_index": 1, "index": 0, "text": "Python programming"},
                ],
                "experience": [
                    {
                        "index": index,
                        "achievements": [
                            {"index": 0, "text": None},
                            {"index": 1, "text": None},
                        ],
                    }
                    for index in (1, 0)
                ],
            }
        else:
            assert request["language"] == "en"
            verified_text.append([item["proposed"] for item in request["fragments"]])
            response = {
                "checks": [
                    {
                        "id": item["id"],
                        "language_ok": True,
                        "claims_supported": item["source"] != "Python",
                    }
                    for item in request["fragments"]
                ]
            }
        return {"message": {"content": json.dumps(response)}}

    fake_chat = Mock(side_effect=chat)
    connect = Mock(return_value=fake_chat)
    monkeypatch.setattr(ollama_cv_adapter, "make_local_ollama_chat", connect)

    profiles = []
    printed_html = []
    chrome_path = project / "Chrome de prueba"
    monkeypatch.setattr(composition, "CHROME_PATH", chrome_path)
    offer_directory = project / "data" / "applications" / "123"

    def run_chrome(command, *, check, timeout, **_output):
        assert command[0] == str(chrome_path)
        assert "--headless" in command
        assert check is True and timeout > 0
        (profile,) = (
            Path(arg.removeprefix("--user-data-dir="))
            for arg in command
            if arg.startswith("--user-data-dir=")
        )
        assert profile.is_dir() and not list(profile.iterdir())
        assert not profile.is_relative_to(project / ".job-helper")
        profiles.append(profile)
        (pdf,) = (
            Path(arg.removeprefix("--print-to-pdf="))
            for arg in command
            if arg.startswith("--print-to-pdf=")
        )
        source = Path.from_uri(command[-1])
        stage = source.parent.parent
        assert source.parent == pdf.parent
        assert stage.parent == offer_directory.parent
        assert profile.parent == stage
        assert profile != source.parent
        for directory in (offer_directory.parent, stage, source.parent, profile):
            assert directory.stat().st_mode & 0o777 == 0o700
        assert source.stat().st_mode & 0o777 == 0o600
        (profile / "archivo-temporal").touch()
        printed_html.append(source.read_text(encoding="utf-8"))
        pdf.write_bytes(f"%PDF-prueba {len(printed_html)}".encode())

    monkeypatch.setattr(chrome_pdf.subprocess, "run", run_chrome)
    prepare = composition.prepare_application_cv()
    first = prepare(PrepareApplicationCv("123"))

    pdf_path = offer_directory / "cv.pdf"
    html_path = offer_directory / "cv.html"
    assert first.linkedin_id == "123"
    assert not first.cleanup_pending
    assert first.pdf_path.resolve() == pdf_path
    assert first.html == html_path.read_text(encoding="utf-8") == printed_html[0]
    assert pdf_path.read_bytes() == b"%PDF-prueba 1"
    assert set(offer_directory.iterdir()) == {html_path, pdf_path}
    markup = BriefMarkup(first.html)
    assert [tag for tag, _ in markup.tags].count("h1") == 1
    assert [tag for tag, _ in markup.tags].count("section") == 4
    assert {"prueba", "inventario", "datos"}.isdisjoint(tag for tag, _ in markup.tags)
    labels = (
        "Alba <Prueba> & Robles",
        "Analista de datos",
        "alba@example.test",
        "Professional Summary",
        "Automaticé los informes de inventario.",
        "Documenté los informes internos.",
        "Professional Experience",
        "Analista",
        "Archivo & Datos (Valencia) · 2021–2025",
        "Colaboración con el equipo <Inventario>.",
        "Elaboré informes para compras & ventas.",
        "Técnica",
        "Skills",
        "Tecnologías & herramientas",
        "Education & Languages",
        "Grado en Informática & español.",
    )
    indexes = [markup.text.index(label) for label in labels]
    assert indexes == sorted(indexes)
    expected_rewrites = ["SQL queries", "Python programming"]
    assert verified_text == [expected_rewrites]

    master_path.write_text(
        master.replace("informes internos", "informes de logística"), encoding="utf-8"
    )
    second = prepare(PrepareApplicationCv("123"))

    assert second.pdf_path == first.pdf_path
    assert not second.cleanup_pending
    assert second.html == html_path.read_text(encoding="utf-8") == printed_html[1]
    assert "informes de logística" in second.html
    assert "informes internos" not in second.html
    assert pdf_path.read_bytes() == b"%PDF-prueba 2"
    assert len(profiles) == 2 and not any(
        profile.parent.exists() for profile in profiles
    )
    assert verified_text == [expected_rewrites, expected_rewrites]
    for html in printed_html:
        _, _, section = html.partition("Skills</h2>")
        skills = BriefMarkup(section.partition("</section>")[0])
        assert [tag for tag, _ in skills.tags].count("li") == 2
        assert [item.strip().removeprefix("· ") for item in skills.text] == [
            "Tecnologías & herramientas",
            "SQL queries, Python",
            "Prácticas <datos>",
            "Validación de <datos> & controles",
        ]
    assert set(offer_directory.iterdir()) == {html_path, pdf_path}
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in (html_path, pdf_path))
    connect.assert_called_once_with("http://127.0.0.1:11434")
    assert fake_chat.call_count == 4
    assert memory.find_offer.call_count == 2


class FakeConnectMemory:
    def __init__(self, error: Exception | None = None):
        self.error = error

    def connect(self) -> None:
        if self.error:
            raise self.error


def use_memory(monkeypatch: pytest.MonkeyPatch, memory: object) -> None:
    monkeypatch.setattr(composition, "_semantic_memory", lambda: memory)


def test_find_missing_requirements_names_files_and_models(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_memory(monkeypatch, FakeConnectMemory())
    assert composition.find_missing_requirements() == ("profile.md", "criteria.yaml")

    (project / "profile.md").write_text(SECRET)
    assert composition.find_missing_requirements() == ("criteria.yaml",)

    (project / "criteria.yaml").write_text(SECRET)
    assert composition.find_missing_requirements() == ()

    use_memory(monkeypatch, FakeConnectMemory(semantic_error("ollama_unavailable")))
    assert composition.find_missing_requirements() == ("Ollama",)

    use_memory(
        monkeypatch, FakeConnectMemory(semantic_error("model_not_found", "chat_model"))
    )
    assert composition.find_missing_requirements() == (composition.CHAT_MODEL,)

    use_memory(
        monkeypatch,
        FakeConnectMemory(semantic_error("model_not_found", "embedding_model")),
    )
    assert composition.find_missing_requirements() == (composition.EMBEDDING_MODEL,)


@pytest.mark.parametrize("reason", ["invalid_config", "memory_failed"])
def test_find_missing_requirements_reraises_other_memory_errors(
    project: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    use_memory(monkeypatch, FakeConnectMemory(semantic_error(reason)))

    with pytest.raises(composition.SemanticMemoryError) as raised:
        composition.find_missing_requirements()

    assert raised.value.reason == reason


@pytest.mark.parametrize("reason", ["invalid_config", "memory_failed"])
def test_check_requirements_shows_memory_error_with_code(
    project: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    (project / "pyproject.toml").write_text("")
    use_memory(monkeypatch, FakeConnectMemory(semantic_error(reason)))

    text = composition.check_requirements(project)

    assert text.startswith(f"{reason}:")
    assert "Falta" not in text


class RunDoubles:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.session = FakeSession()
        self.criteria = object()
        self.loaded: list[Path] = []
        self.commands: list[object] = []
        self.pages: list[object] = []
        self.result: object = shortlist()
        self.error: BaseException | None = None
        self.missing: tuple[str, ...] = ()
        monkeypatch.setattr(composition, "chrome_session", lambda: self.session)
        monkeypatch.setattr(composition, "find_missing_requirements", self._missing)
        monkeypatch.setattr(composition, "load_criteria", self._load)
        monkeypatch.setattr(composition, "build_daily_shortlist", self._build)

    def _missing(self) -> tuple[str, ...]:
        return self.missing

    def _load(self, path: Path) -> object:
        self.loaded.append(path)
        return self.criteria

    def _build(self, page: object):
        self.pages.append(page)

        async def run(command: object) -> object:
            self.commands.append(command)
            if self.error:
                raise self.error
            return self.result

        return run


@pytest.fixture
def run_doubles(monkeypatch: pytest.MonkeyPatch) -> RunDoubles:
    return RunDoubles(monkeypatch)


def test_run_daily_shortlist_closes_chrome(run_doubles: RunDoubles) -> None:
    result = asyncio.run(composition.run_daily_shortlist())

    assert result is run_doubles.result
    assert run_doubles.session.opened == 1
    assert run_doubles.session.closed == 1
    assert run_doubles.pages == [run_doubles.session.page]
    assert run_doubles.loaded == [Path("criteria.yaml")]
    assert run_doubles.commands == [
        composition.BuildDailyShortlist(run_doubles.criteria)
    ]


def test_run_daily_shortlist_closes_chrome_on_failure(run_doubles: RunDoubles) -> None:
    run_doubles.error = RuntimeError("fallo de la lista")

    with pytest.raises(RuntimeError, match="fallo de la lista"):
        asyncio.run(composition.run_daily_shortlist())

    assert run_doubles.session.opened == 1
    assert run_doubles.session.closed == 1


def test_run_daily_shortlist_closes_chrome_on_interrupt(
    run_doubles: RunDoubles,
) -> None:
    run_doubles.error = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        asyncio.run(composition.list_daily_shortlist())

    assert run_doubles.session.closed == 1


@pytest.mark.parametrize("signal", list(EmergencySignal))
def test_run_daily_shortlist_keeps_chrome_open_on_signal(
    run_doubles: RunDoubles, signal: EmergencySignal
) -> None:
    error = emergency_stop_error(signal)
    run_doubles.error = error

    with pytest.raises(DomainError) as raised:
        asyncio.run(composition.run_daily_shortlist())

    assert raised.value is error
    assert run_doubles.session.opened == 1
    assert run_doubles.session.kept_open == 1
    assert run_doubles.session.closed == 0


def test_run_daily_shortlist_closes_chrome_on_locked(run_doubles: RunDoubles) -> None:
    with pytest.raises(DomainError) as locked:
        ensure_not_locked(True)
    run_doubles.error = locked.value

    with pytest.raises(DomainError):
        asyncio.run(composition.run_daily_shortlist())

    assert run_doubles.session.kept_open == 0
    assert run_doubles.session.closed == 1


def test_run_daily_shortlist_closes_chrome_on_other_domain_error(
    run_doubles: RunDoubles,
) -> None:
    run_doubles.error = DomainError(
        kind=ErrorKind.VALIDATION,
        code="entity.field.bad",
        message="otro",
        entity="entity",
        field="field",
    )

    with pytest.raises(DomainError):
        asyncio.run(composition.run_daily_shortlist())

    assert run_doubles.session.kept_open == 0
    assert run_doubles.session.closed == 1


def test_keep_open_failure_keeps_signal_error_with_note(
    run_doubles: RunDoubles,
) -> None:
    error = emergency_stop_error(EmergencySignal.CAPTCHA)
    run_doubles.error = error

    async def failing_keep_open() -> None:
        run_doubles.session.kept_open += 1
        raise OSError("detalle-interno")

    run_doubles.session.keep_open = failing_keep_open  # type: ignore[method-assign]

    with pytest.raises(DomainError) as raised:
        asyncio.run(composition.run_daily_shortlist())

    assert raised.value is error
    assert any("OSError" in note for note in raised.value.__notes__)
    assert not any("detalle-interno" in note for note in raised.value.__notes__)
    assert run_doubles.session.kept_open == 1
    assert run_doubles.session.closed == 0


def test_run_daily_shortlist_does_not_open_chrome_without_requirements(
    run_doubles: RunDoubles, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_doubles.missing = ("profile.md",)
    with pytest.raises(composition.NotebookError) as raised:
        asyncio.run(composition.run_daily_shortlist())
    assert raised.value.reason == "missing_requirements"
    assert "profile.md" in str(raised.value)

    run_doubles.missing = ()

    def bad_criteria(path: Path) -> object:
        raise composition.CriteriaFileError(
            path=path, field="searches", reason="missing"
        )

    monkeypatch.setattr(composition, "load_criteria", bad_criteria)
    with pytest.raises(composition.CriteriaFileError):
        asyncio.run(composition.run_daily_shortlist())

    def memory_down() -> tuple[str, ...]:
        raise semantic_error("memory_failed")

    monkeypatch.setattr(composition, "find_missing_requirements", memory_down)
    with pytest.raises(composition.SemanticMemoryError):
        asyncio.run(composition.run_daily_shortlist())

    assert run_doubles.session.opened == 0
    assert run_doubles.session.closed == 0
    assert run_doubles.pages == []


def test_run_daily_shortlist_without_files_does_not_open_chrome(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = FakeSession()
    monkeypatch.setattr(composition, "chrome_session", lambda: session)
    use_memory(monkeypatch, FakeConnectMemory())

    text = asyncio.run(composition.list_daily_shortlist())

    assert "profile.md" in text
    assert "criteria.yaml" in text
    assert session.opened == 0


def test_list_daily_shortlist_returns_text(run_doubles: RunDoubles) -> None:
    run_doubles.result = shortlist(make_shortlisted())

    text = asyncio.run(composition.list_daily_shortlist())

    assert "Titulo 1" in text


def test_list_daily_shortlist_returns_error_text(run_doubles: RunDoubles) -> None:
    run_doubles.error = RuntimeError(SECRET)

    text = asyncio.run(composition.list_daily_shortlist())

    assert text == composition.TECHNICAL_ERROR_TEXT
    assert SECRET not in text
    assert run_doubles.session.closed == 1


def test_format_daily_shortlist_shows_offer_fields_in_order() -> None:
    first = make_shortlisted(
        1,
        total=90,
        location="Madrid",
        verified_page=True,
        employee_range=(51, 200),
        founded_year=2010,
        staffing_agency_or_consultancy=True,
        repost=True,
    )
    second = make_shortlisted(2, total=70)

    text = composition.format_daily_shortlist(shortlist(first, second))

    assert text.index("1. Titulo 1") < text.index("2. Titulo 2")
    for expected in (
        "Empresa 1",
        "Madrid",
        "https://linkedin.com/jobs/view/1",
        "encaje del stack: 11",
        "nivel: 12",
        "modalidad y ubicación: 13",
        "salario: 14",
        "confianza en la empresa: 15",
        "tamaño de la empresa: 16",
        "Total: 90",
        "verified_page",
        "employee_count: 51-200",
        "company_age: 2010",
        "staffing_agency_or_consultancy",
        "repost",
    ):
        assert expected in text
    second_block = text[text.index("2. Titulo 2") :]
    assert "Ubicación" not in second_block
    assert "Señales" not in second_block
    assert "None" not in text


def test_format_daily_shortlist_omits_missing_optional_data() -> None:
    text = composition.format_daily_shortlist(shortlist(make_shortlisted()))

    for absent in ("Ubicación", "employee_count", "company_age", "None", "Señales"):
        assert absent not in text


def test_format_daily_shortlist_hides_contact_and_description() -> None:
    text = composition.format_daily_shortlist(shortlist(make_shortlisted()))

    assert "CONTACTO-PRIVADO" not in text
    assert "DESCRIPCION-PRIVADA" not in text


def test_format_empty_daily_shortlist() -> None:
    assert "Ninguna oferta llega al umbral" in composition.format_daily_shortlist(
        shortlist()
    )


class OtherReasonError(Exception):
    def __init__(self) -> None:
        super().__init__(SECRET)
        self.reason = "interno"


def test_describe_error_shows_own_code_and_message() -> None:
    domain = DomainError(
        kind=ErrorKind.VALIDATION,
        code="entity.field.bad",
        message="mensaje propio",
        entity="entity",
        field="field",
    )
    assert composition.describe_error(domain) == "entity.field.bad: mensaje propio"

    notebook = composition.NotebookError("missing_requirements", ("profile.md",))
    text = composition.describe_error(notebook)
    assert text.startswith("missing_requirements:")
    assert "profile.md" in text

    adapters = [
        composition.CriteriaFileError(
            path=Path("criteria.yaml"), field="searches", reason="missing"
        ),
        composition.ProfileFileError(Path("profile.md"), "no existe"),
        composition.ChromeSessionError(reason="not_logged_in", message="sin sesión"),
        composition.LinkedInSearchError(reason="results_not_loaded"),
        semantic_error("ollama_unavailable"),
    ]
    for error in adapters:
        text = composition.describe_error(error)
        assert text.startswith(f"{error.reason}:")
        assert str(error) in text
        assert "Traceback" not in text


def test_describe_error_adds_recovery_to_signal_stops() -> None:
    for signal in EmergencySignal:
        error = emergency_stop_error(signal)

        text = composition.describe_error(error)

        assert text.startswith(f"run.emergency_stop.{signal.value}: {error.message}")
        assert str(composition.EMERGENCY_LOCK_FILE) in text
        assert "data/emergency-stop.lock" in text
        assert composition.SIGNAL_RECOVERY_TEXT in text

    with pytest.raises(DomainError) as locked:
        ensure_not_locked(True)
    text = composition.describe_error(locked.value)
    assert text == f"run.emergency_stop.locked: {locked.value.message}"


def test_describe_error_hides_technical_details() -> None:
    try:
        try:
            raise ValueError("CAUSA-INTERNA")
        except ValueError as cause:
            raise RuntimeError(SECRET) from cause
    except RuntimeError as error:
        text = composition.describe_error(error)

    assert text == composition.TECHNICAL_ERROR_TEXT
    assert SECRET not in text
    assert "CAUSA-INTERNA" not in text

    foreign = composition.describe_error(OtherReasonError())
    assert foreign == composition.TECHNICAL_ERROR_TEXT
    assert SECRET not in foreign


class FakeOfferState:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def mark_seen(self, linkedin_id: str) -> None:
        self.calls.append(("seen", linkedin_id))

    def mark_rejected(self, linkedin_id: str) -> None:
        self.calls.append(("rejected", linkedin_id))

    def mark_applied(self, linkedin_id: str) -> None:
        self.calls.append(("applied", linkedin_id))


class FakeApplications:
    def __init__(self) -> None:
        self.items: dict[str, object] = {}

    def find(self, linkedin_id: str) -> object | None:
        return self.items.get(linkedin_id)

    def save(self, application: object) -> None:
        self.items[application.linkedin_id] = application  # type: ignore[attr-defined]

    def list_all(self) -> tuple[object, ...]:
        return tuple(self.items.values())


class FakeOfferMemory:
    def find_offer(self, linkedin_id: str) -> None:
        return None


def test_mark_offer_rejected_and_applied(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = FakeOfferState()
    applications = FakeApplications()
    monkeypatch.setattr(composition, "SqliteOfferStateStore", lambda *a, **k: state)
    monkeypatch.setattr(
        composition, "SqliteTrackedApplicationStore", lambda *a, **k: applications
    )
    use_memory(monkeypatch, FakeOfferMemory())

    rejected = composition.mark_offer_rejected("123")
    applied = composition.mark_offer_applied("456")

    assert state.calls == [("rejected", "123"), ("applied", "456")]
    assert rejected.startswith("Oferta 123 marcada como rechazada.")
    assert applied.startswith("Oferta 456 marcada como solicitada.")
    assert list(applications.items) == ["456"]


def test_mark_offer_wires_tracking_with_project_paths(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_memory(monkeypatch, FakeOfferMemory())

    composition.mark_offer_applied("789")
    board = composition.build_application_board()(BuildApplicationBoard())

    assert [card.linkedin_id for card in board.columns[0].cards] == ["789"]
    assert (project / "data" / "offer-state.sqlite").is_file()


def test_update_application_stage_factory_wires_adapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    applications = FakeApplications()
    seen: dict[str, object] = {}

    class FakeClassifier:
        def __init__(self, settings: object) -> None:
            seen["settings"] = settings

        def classify(self, message: str) -> object:
            raise AssertionError("not called")

    monkeypatch.setattr(
        composition, "SqliteTrackedApplicationStore", lambda *a, **k: applications
    )
    monkeypatch.setattr(composition, "OllamaStageClassifier", FakeClassifier)

    use_case = composition.update_application_stage()

    settings = seen["settings"]
    assert settings.ollama_url == composition.OLLAMA_URL  # type: ignore[attr-defined]
    assert settings.model == composition.CHAT_MODEL  # type: ignore[attr-defined]
    assert callable(use_case)


def test_build_application_board_factory_returns_empty_board(project: Path) -> None:
    board = composition.build_application_board()(BuildApplicationBoard())

    assert len(board.columns) == 5
    assert board.follow_ups == ()


def test_prepare_application_brief_factory_reads_profile_and_wires_board(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Memory:
        def find_offer(self, linkedin_id):
            return RememberedOffer(
                linkedin_id, "Backend", "Acme", "", "Oferta en memoria"
            )

    requests = []

    class Generator:
        def __init__(self, settings):
            assert settings.ollama_url == composition.OLLAMA_URL
            assert settings.model == composition.CHAT_MODEL

        def generate(self, request):
            requests.append(request)
            return BriefContent(
                ("Puesto",), ("Experiencia",), ("Pregunta",), ("Tarea",)
            )

    use_memory(monkeypatch, Memory())
    monkeypatch.setattr(composition, "OllamaBriefGenerator", Generator)
    (project / "profile.md").write_text("Perfil de prueba", encoding="utf-8")
    composition.mark_offer()(
        composition.MarkOffer("789", composition.OfferStatus.APPLIED)
    )

    command = PrepareApplicationBrief("789")
    prepared = composition.prepare_application_brief()(command)
    existing = composition.prepare_application_brief()(command)
    board = composition.build_application_board()(BuildApplicationBoard())

    assert prepared.generated and not existing.generated
    assert existing.generated_at == prepared.generated_at == T0 + timedelta(seconds=2)
    assert existing.role == prepared.role == ("Puesto",)
    [request] = requests
    assert (request.description, request.profile) == (
        "Oferta en memoria",
        "Perfil de prueba",
    )
    [card] = board.columns[0].cards
    assert card.linkedin_id == "789"
    assert card.brief_ready is True


@pytest.mark.parametrize("bad_id", ["", " ", "12 3", " 123", "123 ", "\t", "12\t3"])
def test_mark_offer_rejects_invalid_id(
    project: Path, monkeypatch: pytest.MonkeyPatch, bad_id: str
) -> None:
    created: list[object] = []
    monkeypatch.setattr(
        composition, "SqliteOfferStateStore", lambda *a, **k: created.append(a)
    )

    for function in (composition.mark_offer_rejected, composition.mark_offer_applied):
        text = function(bad_id)
        assert text.startswith("invalid_offer_id:")

    assert created == []
    assert not (project / "data").exists()


def test_mark_offer_returns_error_text_on_store_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing(*args: object, **kwargs: object) -> object:
        raise OSError(SECRET)

    monkeypatch.setattr(composition, "SqliteOfferStateStore", failing)

    text = composition.mark_offer_rejected("123")

    assert text == composition.TECHNICAL_ERROR_TEXT


def test_forget_old_offers_now_reports_count(monkeypatch: pytest.MonkeyPatch) -> None:
    cutoffs: list[date] = []

    class FakeMemory:
        def forget_offers_saved_before(self, cutoff: date) -> int:
            cutoffs.append(cutoff)
            return 7

    use_memory(monkeypatch, FakeMemory())

    text = composition.forget_old_offers_now()

    assert "7" in text
    assert len(cutoffs) == 1


def test_forget_old_offers_now_returns_error_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingMemory:
        def forget_offers_saved_before(self, cutoff: date) -> int:
            raise semantic_error("memory_failed")

    use_memory(monkeypatch, FailingMemory())

    assert composition.forget_old_offers_now().startswith("memory_failed:")


def test_technical_error_text_points_nowhere() -> None:
    text = composition.TECHNICAL_ERROR_TEXT.lower()

    for place in ("terminal", "kernel", "log", "consola", "traza", "trace"):
        assert place not in text


def _track(monkeypatch: pytest.MonkeyPatch, linkedin_id: str, title: str = "T") -> None:
    class Memory:
        def find_offer(self, offer_id: str) -> RememberedOffer:
            return RememberedOffer(offer_id, title, "Acme", "https://x.test/1")

    use_memory(monkeypatch, Memory())
    composition.mark_offer_applied(linkedin_id)


def test_mark_offer_applied_reports_tracking_stage(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_memory(monkeypatch, FakeOfferMemory())

    text = composition.mark_offer_applied("5")

    assert "Está en el seguimiento, en la etapa Solicitada." in text
    assert "seguimiento" not in composition.mark_offer_rejected("6")


def test_update_application_from_message_reports_stage(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _track(monkeypatch, "5")

    class Classifier:
        def __init__(self, settings: object) -> None: ...

        def classify(self, message: str) -> StageReading:
            return StageReading(ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW)

    monkeypatch.setattr(composition, "OllamaStageClassifier", Classifier)
    prompts: list[str] = []

    def read(prompt: str) -> str:
        prompts.append(prompt)
        return "MARCA-UNICA"

    text = composition.update_application_from_message("5", read)
    again = composition.update_application_from_message("5", read)

    assert "Entrevista" in text
    assert "preparar la entrevista" in text
    assert "sin cambios" in again
    assert "MARCA-UNICA" not in text + "".join(prompts)


def test_update_application_from_message_rejects_bad_input(
    project: Path,
) -> None:
    def read(prompt: str) -> str:
        raise AssertionError("not asked")

    assert composition.update_application_from_message("", read).startswith(
        "invalid_offer_id:"
    )
    assert composition.update_application_from_message(" 1", read).startswith(
        "invalid_offer_id:"
    )
    assert composition.update_application_from_message(
        "1", lambda prompt: "  "
    ).startswith("empty_message:")


def test_update_application_from_message_reports_not_tracked_and_classifier(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = composition.update_application_from_message("9", lambda prompt: "hola")
    assert text.startswith("application.linkedin_id.not_tracked:")

    _track(monkeypatch, "9")

    class Down:
        def __init__(self, settings: object) -> None: ...

        def classify(self, message: str) -> StageReading:
            raise StageClassifierError("ollama_unavailable")

    monkeypatch.setattr(composition, "OllamaStageClassifier", Down)
    text = composition.update_application_from_message("9", lambda prompt: "hola")
    assert text.startswith("ollama_unavailable:")


def test_show_application_board_renders_escaped_html(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _track(monkeypatch, "7", title="<script>x</script>")

    html_text = composition.show_application_board()._repr_html_()

    assert "<script" not in html_text
    assert "&lt;script&gt;" in html_text
    assert html_text.count("<h4>") == 5
    assert html_text.index("Últimos 7 días") < html_text.index("Solicitada (1)")
    assert "Solicitada (1)" in html_text
    assert "Rechazada (0)" in html_text


def test_show_application_board_empty_and_error(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = composition.show_application_board()._repr_html_()
    assert empty.count("<h4>") == 5
    assert "Seguimientos pendientes: 0" in empty

    def failing(*args: object, **kwargs: object) -> object:
        raise DomainError(
            kind=ErrorKind.CONFLICT,
            code="x.y.z",
            message="<b>no</b>",
            entity="x",
            field="y",
        )

    monkeypatch.setattr(composition, "build_application_board", failing)
    text = composition.show_application_board()._repr_html_()
    assert "<b>" not in text
    assert "&lt;b&gt;no&lt;/b&gt;" in text


def test_format_application_board_blocks_unsafe_links() -> None:
    card = BoardCard(
        "1",
        "",
        "Acme",
        'javascript:"x"',
        ApplicationStage.APPLIED,
        NextStep.NONE,
        0,
        False,
    )
    board = ApplicationBoard(
        (BoardColumn(ApplicationStage.APPLIED, (card,)),),
        (),
        BoardSummary(0, 0, 0, 0, 0),
    )

    assert "href" not in composition.format_application_board(board)
    assert "<strong>1</strong>" in composition.format_application_board(board)


def _stage_classifier(monkeypatch: pytest.MonkeyPatch, outcome: object) -> list[str]:
    seen: list[str] = []

    class Classifier:
        def __init__(self, settings: object) -> None: ...

        def classify(self, message: str) -> StageReading:
            seen.append(message)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome  # type: ignore[return-value]

    monkeypatch.setattr(composition, "OllamaStageClassifier", Classifier)
    return seen


def test_update_from_message_hides_message(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    marker = "MARCA-UNICA-7731"
    _track(monkeypatch, "5")
    caplog.set_level(logging.DEBUG)
    outcomes = [
        StageReading(ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW),
        StageClassifierError("invalid_response"),
        StageClassifierError("ollama_unavailable"),
        StageReading(ApplicationStage.RESPONDED, NextStep.NONE),
    ]
    results = []
    for outcome in outcomes:
        _stage_classifier(monkeypatch, outcome)
        results.append(
            composition.update_application_from_message("5", lambda prompt: marker)
        )
    results.append(composition.update_application_from_message("77", lambda p: marker))
    results.append(
        composition.update_application_from_message("bad id", lambda p: marker)
    )
    board = composition.show_application_board()._repr_html_()

    assert any(result.startswith("invalid_response:") for result in results)
    assert any(result.startswith("application.stage.backwards:") for result in results)
    assert marker not in "".join(results)
    assert marker not in board
    assert marker not in caplog.text
    stored = b"".join(p.read_bytes() for p in (project / "data").glob("*"))
    assert stored
    assert marker.encode() not in stored


def test_update_from_message_skips_model_on_bad_input(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _stage_classifier(
        monkeypatch, StageReading(ApplicationStage.OFFER, NextStep.NONE)
    )

    assert composition.update_application_from_message(" ", lambda p: "x").startswith(
        "invalid_offer_id:"
    )
    assert composition.update_application_from_message("1", lambda p: " \n").startswith(
        "empty_message:"
    )
    assert composition.update_application_from_message("404", lambda p: "x").startswith(
        "application.linkedin_id.not_tracked:"
    )
    assert seen == []


def test_update_from_message_default_reader_is_getpass() -> None:
    import getpass
    import inspect

    default = (
        inspect.signature(composition.update_application_from_message)
        .parameters["read_message"]
        .default
    )
    assert default is getpass.getpass


def _card(
    linkedin_id: str, stage: ApplicationStage, days: int, **kw: object
) -> BoardCard:
    return BoardCard(
        linkedin_id,
        str(kw.get("title", f"Titulo {linkedin_id}")),
        str(kw.get("company", f"Empresa {linkedin_id}")),
        str(kw.get("url", f"https://www.linkedin.com/jobs/view/{linkedin_id}")),
        stage,
        NextStep.PREPARE_INTERVIEW,
        days,
        bool(kw.get("follow", False)),
    )


def test_board_html_has_columns_and_follow_ups_first() -> None:
    a1 = _card("1", ApplicationStage.APPLIED, 9, follow=True)
    a2 = _card("2", ApplicationStage.APPLIED, 2)
    i3 = _card("3", ApplicationStage.INTERVIEW, 6, follow=True)
    board = ApplicationBoard(
        tuple(
            BoardColumn(stage, cards)
            for stage, cards in zip(
                ApplicationStage,
                [(a1, a2), (), (i3,), (), ()],
                strict=True,
            )
        ),
        (a1, i3),
        BoardSummary(2, 0, 1, 0, 2),
    )

    text = composition.format_application_board(board)

    labels = [
        "Solicitada (2)",
        "Respondida (0)",
        "Entrevista (1)",
        "Oferta (0)",
        "Rechazada (0)",
    ]
    positions = [text.index(label) for label in labels]
    assert positions == sorted(positions)
    assert text.index("Seguimientos pendientes</h4>") < positions[0]
    assert text.index("Últimos 7 días") < positions[0]
    assert "solicitadas 2" in text
    assert "entrevistas 1" in text
    assert "Seguimientos pendientes: 2." in text
    assert text.index("Titulo 1") < text.index("Titulo 2")
    for fragment in ("Empresa 3", "preparar la entrevista", "6 días en la etapa"):
        assert fragment in text
    assert 'href="https://www.linkedin.com/jobs/view/3"' in text


def test_board_html_escapes_text() -> None:
    card = _card(
        "1",
        ApplicationStage.APPLIED,
        0,
        title="<script>alert(1)</script>",
        company='<img src=x onerror="y">',
        url='https://x.test/?a="><script>z</script>',
        follow=True,
    )
    board = ApplicationBoard(
        (BoardColumn(ApplicationStage.APPLIED, (card,)),),
        (card,),
        BoardSummary(1, 0, 0, 0, 1),
    )

    text = composition.format_application_board(board)

    assert "<script" not in text
    assert "<img" not in text
    assert "&lt;script&gt;" in text
    assert "&quot;" in text


def test_board_html_has_no_scripts_or_external_resources(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _track(monkeypatch, "1")
    text = composition.show_application_board()._repr_html_()

    for forbidden in ("<script", "<link", "<img", "<iframe", "src=", "@import", "url("):
        assert forbidden not in text


def test_board_html_card_without_title_shows_id() -> None:
    card = _card("42", ApplicationStage.OFFER, 1, title="")
    board = ApplicationBoard(
        (BoardColumn(ApplicationStage.OFFER, (card,)),), (), BoardSummary(0, 0, 0, 1, 0)
    )

    assert "<strong>42</strong>" in composition.format_application_board(board)


def test_show_application_board_error_is_escaped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing(*args: object, **kwargs: object) -> object:
        raise DomainError(
            kind=ErrorKind.CONFLICT,
            code="x.y.z",
            message="<b>no</b>",
            entity="x",
            field="y",
        )

    monkeypatch.setattr(composition, "build_application_board", failing)

    text = composition.show_application_board()._repr_html_()

    assert "x.y.z:" in text
    assert "&lt;b&gt;no&lt;/b&gt;" in text


def test_describe_error_knows_stage_classifier_error() -> None:
    text = composition.describe_error(StageClassifierError("model_not_found"))

    assert text.startswith("model_not_found:")
    assert text != composition.TECHNICAL_ERROR_TEXT


@pytest.fixture
def brief_generator(project: Path, monkeypatch: pytest.MonkeyPatch) -> Mock:
    memory = Mock()
    memory.find_offer.side_effect = lambda linkedin_id: RememberedOffer(
        linkedin_id,
        "Backend",
        "Acme",
        "https://example.test/123",
        "Describe el puesto.",
    )
    use_memory(monkeypatch, memory)
    (project / "profile.md").write_text("Experiencia de prueba", encoding="utf-8")
    generator = Mock()
    generator.generate.return_value = BriefContent(
        ("Puesto",), ("Experiencia",), ("Pregunta",), ("Tarea",)
    )
    monkeypatch.setattr(composition, "OllamaBriefGenerator", lambda settings: generator)
    return generator


def _assert_offer_is_applied(linkedin_id: str) -> None:
    path = composition.OFFER_STATE_FILE
    with SqliteStore.from_conn_string(str(path)) as store:
        marked = store.get(("offer_state",), linkedin_id)
    assert marked is not None
    assert marked.value["status"] == "applied"
    tracked = composition.SqliteTrackedApplicationStore(path).find(linkedin_id)
    assert tracked is not None
    assert tracked.stage is ApplicationStage.APPLIED


def test_mark_applied_prepares_brief(brief_generator: Mock) -> None:
    path = composition.OFFER_STATE_FILE
    briefs = composition.SqliteApplicationBriefStore(path)

    text = composition.mark_offer_applied("123")

    assert "Hoja lista" in text
    assert "show_application_brief" in text
    _assert_offer_is_applied("123")
    brief = briefs.find("123")
    assert brief is not None
    assert brief.content == brief_generator.generate.return_value
    assert brief.generated_at == T0 + timedelta(seconds=2)

    assert "Hoja lista" in composition.mark_offer_applied("123")
    assert briefs.find("123") == brief
    assert brief_generator.generate.call_count == 1


@pytest.mark.parametrize(
    "reason",
    ["invalid_config", "ollama_unavailable", "model_not_found", "invalid_response"],
)
def test_mark_applied_keeps_marking_when_brief_fails(
    brief_generator: Mock, reason: str
) -> None:
    brief_generator.generate.side_effect = BriefGeneratorError(reason)

    text = composition.mark_offer_applied("123")

    assert "No se pudo generar la hoja" in text
    assert f"{reason}:" in text
    assert "Hoja lista" not in text
    _assert_offer_is_applied("123")
    assert (
        composition.SqliteApplicationBriefStore(composition.OFFER_STATE_FILE).find(
            "123"
        )
        is None
    )


@pytest.mark.parametrize("reason", ["memory_failed", "ollama_unavailable"])
def test_mark_applied_skips_brief_when_tracking_fails(
    project: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    memory = Mock()
    memory.find_offer.side_effect = semantic_error(reason)
    use_memory(monkeypatch, memory)
    prepare = Mock()
    monkeypatch.setattr(composition, "prepare_application_brief", prepare)

    text = composition.mark_offer_applied("123")

    assert text.startswith(f"{reason}:")
    prepare.assert_not_called()
    path = composition.OFFER_STATE_FILE
    assert composition.SqliteTrackedApplicationStore(path).find("123") is None
    state = composition.SqliteOfferStateStore(path, clock=lambda: T0)
    assert state.load_known_ids() == frozenset()


def test_marking_rejected_or_seen_skips_brief(
    monkeypatch: pytest.MonkeyPatch, brief_generator: Mock
) -> None:
    prepare = Mock()
    monkeypatch.setattr(composition, "prepare_application_brief", prepare)
    composition.mark_offer_rejected("123")
    composition.mark_offer()(composition.MarkOffer("456", composition.OfferStatus.SEEN))

    prepare.assert_not_called()
    brief_generator.generate.assert_not_called()


class BriefMarkup(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.text: list[str] = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


def test_brief_html_has_header_and_sections_in_order(brief_generator: Mock) -> None:
    composition.mark_offer_applied("123")

    parsed = BriefMarkup(composition.show_application_brief("123")._repr_html_())

    assert parsed.text == [
        "Backend",
        "Acme ",
        "enlace",
        "Generada el ",
        "2026-12-04",
        " (UTC)",
        "El puesto",
        "Puesto",
        "Cómo presentarte",
        "Experiencia",
        "Entrevistas probables",
        "Pregunta",
        "Qué preparar",
        "Tarea",
    ]
    assert ("a", {"href": "https://example.test/123"}) in parsed.tags
    assert ("time", {"datetime": "2026-12-04"}) in parsed.tags
    assert [tag for tag, _ in parsed.tags].count("ul") == 4
    assert [tag for tag, _ in parsed.tags].count("li") == 4
    assert brief_generator.generate.call_count == 1


def test_show_application_brief_generates_missing_brief(brief_generator: Mock) -> None:
    composition.mark_offer()(
        composition.MarkOffer("123", composition.OfferStatus.APPLIED)
    )
    briefs = composition.SqliteApplicationBriefStore(composition.OFFER_STATE_FILE)
    assert briefs.find("123") is None

    parsed = BriefMarkup(composition.show_application_brief("123")._repr_html_())

    assert "Qué preparar" in parsed.text
    brief = briefs.find("123")
    assert brief is not None
    assert brief.content == brief_generator.generate.return_value
    assert brief_generator.generate.call_count == 1


@pytest.mark.parametrize("bad_id", ["", "12 3", "12\t3"])
def test_show_application_brief_rejects_bad_id_before_factory(
    monkeypatch: pytest.MonkeyPatch, bad_id: str
) -> None:
    prepare = Mock()
    monkeypatch.setattr(composition, "prepare_application_brief", prepare)

    output = composition.show_application_brief(bad_id)._repr_html_()

    assert output.startswith("<p>invalid_offer_id:")
    prepare.assert_not_called()


def test_show_application_brief_reports_untracked_id(brief_generator: Mock) -> None:
    output = composition.show_application_brief("101")._repr_html_()

    assert output.startswith("<p>application.linkedin_id.not_tracked:")
    brief_generator.generate.assert_not_called()


def test_brief_html_escapes_text_and_blocks_unsafe_links() -> None:
    quote = '<script src="https://example.test/code">"'
    prepared = PreparedBrief(
        linkedin_id="123",
        title=quote,
        company="<img src=x>",
        url='javascript:"not-a-link"',
        role=(quote,),
        pitch=("<b>Experiencia</b>",),
        interviews=("Pregunta",),
        preparation=("Tarea",),
        generated_at=datetime(2026, 12, 4, 1, tzinfo=timezone(timedelta(hours=2))),
        generated=False,
    )

    output = composition.format_application_brief(prepared)
    parsed = BriefMarkup(output)

    assert parsed.text.count(quote) == 2
    assert "<img src=x>" in parsed.text
    assert "<b>Experiencia</b>" in parsed.text
    assert ("time", {"datetime": "2026-12-03"}) in parsed.tags
    assert "&lt;script" in output and "&quot;" in output
    allowed = {"article", "h3", "p", "br", "time", "h4", "ul", "li"}
    assert {tag for tag, _ in parsed.tags} <= allowed
    assert all(not attrs.keys() - {"style", "datetime"} for _, attrs in parsed.tags)

    safe_url = 'http://example.test/123?q="oferta"&lang=es'
    output = composition.format_application_brief(
        replace(prepared, title="", url=safe_url)
    )
    parsed = BriefMarkup(output)
    assert parsed.text[0] == "123"
    assert ("a", {"href": safe_url}) in parsed.tags
    assert "q=&quot;oferta&quot;&amp;lang=es" in output


def test_board_html_shows_brief_ready(brief_generator: Mock) -> None:
    composition.mark_offer_applied("123")
    composition.mark_offer()(
        composition.MarkOffer("456", composition.OfferStatus.APPLIED)
    )

    parsed = BriefMarkup(composition.show_application_board()._repr_html_())

    assert parsed.text.count("Hoja lista") == 1
    ready = parsed.text.index("Hoja lista")
    names = [index for index, value in enumerate(parsed.text) if value == "Backend"]
    assert names[0] < ready < names[1]
