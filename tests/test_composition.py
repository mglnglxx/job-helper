import asyncio
import json
import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from job_helper import composition
from job_helper.application.run_log import PageKind
from job_helper.application.start_run import StartRun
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
from job_helper.infrastructure.browser import pacing
from job_helper.infrastructure.browser.emergency_signals import detect_emergency_signal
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


def test_mark_offer_rejected_and_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    state = FakeOfferState()
    monkeypatch.setattr(composition, "SqliteOfferStateStore", lambda *a, **k: state)

    rejected = composition.mark_offer_rejected("123")
    applied = composition.mark_offer_applied("456")

    assert state.calls == [("rejected", "123"), ("applied", "456")]
    assert "123" in rejected
    assert "rejected" in rejected
    assert "456" in applied
    assert "applied" in applied


@pytest.mark.parametrize("bad_id", ["", " ", "12 3", " 123", "123 ", "\t"])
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
