import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call

import pytest
from ipywidgets import Textarea, Widget

from job_helper import composition
from job_helper.application.build_application_board import (
    ApplicationBoard,
    BoardCard,
    BoardColumn,
    BoardSummary,
    BuildApplicationBoard,
)
from job_helper.application.build_daily_shortlist import (
    DailyShortlist,
    ShortlistedOffer,
)
from job_helper.application.forget_old_offers import ForgetOldOffers, ForgottenOffers
from job_helper.application.list_preparation_offers import ListPreparationOffers
from job_helper.application.mark_offer import MarkedOffer, MarkOffer
from job_helper.application.ports import OfferChoice, RememberedOffer
from job_helper.application.prepare_application_brief import (
    PrepareApplicationBrief,
    PreparedBrief,
)
from job_helper.application.prepare_application_cv import (
    PrepareApplicationCv,
    PreparedCv,
)
from job_helper.application.update_application_stage import (
    UpdateApplicationStage,
    UpdatedApplication,
)
from job_helper.domain.application_tracking import ApplicationStage, NextStep
from job_helper.domain.job_offer import JobOffer, Modality
from job_helper.domain.offer_scoring import OfferScore
from job_helper.domain.offer_state import OfferStatus
from job_helper.infrastructure.ai import (
    ollama_cover_letter_generator,
    ollama_cv_adapter,
)
from job_helper.infrastructure.ai.ollama_cv_adapter import CvAdapterError
from job_helper.infrastructure.storage.application_cv_files import CvPublicationError
from job_helper.infrastructure.storage.cover_letter_files import CoverLetterFiles
from job_helper.infrastructure.storage.cv_file import CvFileError
from job_helper.presentation.notebook import (
    make_applications_interface,
    make_daily_shortlist_interface,
    make_prepare_application_interface,
)

TECHNICAL_ERROR = "Ha ocurrido un error técnico."


def offer(linkedin_id, title, company, total):
    return ShortlistedOffer(
        JobOffer(
            linkedin_id,
            title,
            company,
            Modality.REMOTE,
            "Descripción de prueba",
            f"https://example.test/{linkedin_id}",
        ),
        OfferScore(90, 90, 90, 90, 90, 90, total),
    )


def printed(output):
    return "".join(record["text"] for record in output.outputs)


def assert_choices(selector, expected):
    assert [linkedin_id for _, linkedin_id in selector.options] == [
        linkedin_id for linkedin_id, _, _ in expected
    ]
    for (label, _), (_, title, company) in zip(selector.options, expected, strict=True):
        assert title in label
        assert company in label


def test_daily_shortlist_updates_choices_and_output(monkeypatch):
    first = offer("11", "Analista", "Acme", 92)
    second = offer("22", "Ingeniera", "Beta", 81)
    last = offer("33", "Desarrolladora", "Gamma", 73)
    search = AsyncMock(
        side_effect=[
            DailyShortlist((first, second)),
            DailyShortlist((last,)),
            RuntimeError("fallo sintético interno"),
            DailyShortlist(()),
        ]
    )
    monkeypatch.setattr(composition, "run_daily_shortlist", search)
    button, output, selector, *_ = composition.show_daily_shortlist_interface().children

    assert button.description == "Buscar ofertas"
    search.assert_not_called()
    button.click()

    search.assert_awaited_once_with()
    assert_choices(selector, [("11", "Analista", "Acme"), ("22", "Ingeniera", "Beta")])
    assert selector.value is None
    for item in (first, second):
        assert item.offer.title in printed(output)
        assert item.offer.company in printed(output)
        assert f"Total: {item.score.total}" in printed(output)

    selector.value = "22"
    button.click()

    assert_choices(selector, [("33", "Desarrolladora", "Gamma")])
    assert "Desarrolladora" in printed(output)
    assert "Analista" not in printed(output)
    assert selector.value is None

    selector.value = "33"
    button.click()

    assert_choices(selector, [("33", "Desarrolladora", "Gamma")])
    assert selector.value == "33"
    assert printed(output) == TECHNICAL_ERROR

    button.click()

    assert search.await_args_list == [call(), call(), call(), call()]
    assert selector.options == ()
    assert selector.value is None
    assert "Ninguna oferta" in printed(output)


def test_shortlist_actions_use_selected_offer_and_own_output(monkeypatch):
    search = AsyncMock(
        return_value=DailyShortlist(
            (
                offer("11", "Analista", "Acme", 92),
                offer("22", "Ingeniera", "Beta", 81),
            )
        )
    )
    mark = Mock(
        side_effect=(
            MarkedOffer("22", OfferStatus.REJECTED),
            MarkedOffer("11", OfferStatus.APPLIED, ApplicationStage.APPLIED),
            MarkedOffer("11", OfferStatus.APPLIED, ApplicationStage.APPLIED),
            RuntimeError("FALLO_SINTÉTICO_RECHAZO"),
        )
    )
    prepare = Mock(side_effect=(None, RuntimeError("fallo sintético de preparación")))
    forget = Mock(return_value=ForgottenOffers(4))
    monkeypatch.setattr(composition, "run_daily_shortlist", search)
    monkeypatch.setattr(composition, "mark_offer", lambda: mark)
    monkeypatch.setattr(composition, "prepare_application_brief", lambda: prepare)
    monkeypatch.setattr(composition, "forget_old_offers", lambda: forget)
    (
        search_button,
        search_output,
        selector,
        reject,
        reject_output,
        apply,
        apply_output,
        forget_button,
        forget_output,
    ) = composition.show_daily_shortlist_interface().children
    assert reject.description == "Rechazar"
    search_button.click()
    search_text = printed(search_output)

    selector.value = "22"
    reject.click()

    mark.assert_called_once_with(MarkOffer("22", OfferStatus.REJECTED))
    prepare.assert_not_called()
    rejected = printed(reject_output)
    assert "22" in rejected and "rechazada" in rejected
    assert apply_output.outputs == forget_output.outputs == ()

    selector.value = "11"
    apply.click()

    assert mark.call_args == call(MarkOffer("11", OfferStatus.APPLIED))
    prepare.assert_called_once_with(PrepareApplicationBrief("11"))
    assert "solicitada" in printed(apply_output)
    assert "Hoja lista" in printed(apply_output)
    assert "notebook de preparación" in printed(apply_output)
    assert printed(reject_output) == rejected

    apply.click()

    partial_result = printed(apply_output)
    assert mark.call_args_list == [
        call(MarkOffer("22", OfferStatus.REJECTED)),
        call(MarkOffer("11", OfferStatus.APPLIED)),
        call(MarkOffer("11", OfferStatus.APPLIED)),
    ]
    assert prepare.call_args_list == [call(PrepareApplicationBrief("11"))] * 2
    assert "solicitada" in partial_result
    assert "No se pudo generar la hoja" in partial_result
    assert TECHNICAL_ERROR in partial_result
    assert "fallo sintético" not in partial_result

    forget_button.click()

    forget.assert_called_once_with(ForgetOldOffers())
    assert "4" in printed(forget_output) and "olvidadas" in printed(forget_output)
    assert printed(search_output) == search_text
    assert printed(reject_output) == rejected
    assert printed(apply_output) == partial_result
    assert apply.description == "Marcar como solicitada"
    assert forget_button.description == "Olvidar ofertas antiguas"

    forgotten = printed(forget_output)
    selector.value = "22"
    reject.click()

    assert mark.call_count == 4
    assert mark.call_args == call(MarkOffer("22", OfferStatus.REJECTED))
    assert prepare.call_count == 2
    assert printed(reject_output) == TECHNICAL_ERROR
    assert printed(search_output) == search_text
    assert printed(apply_output) == partial_result
    assert printed(forget_output) == forgotten
    assert not reject.disabled


def test_update_stage_clears_and_does_not_echo_input(monkeypatch, capsys, caplog):
    applied_stage = ApplicationStage.APPLIED
    interview_stage = ApplicationStage.INTERVIEW
    wait = NextStep.WAIT_FOR_RESPONSE
    prepare = NextStep.PREPARE_INTERVIEW
    first = BoardCard(
        "11",
        "Analista",
        "Acme",
        "https://example.test/11",
        applied_stage,
        wait,
        1,
        False,
    )
    second = replace(
        first,
        linkedin_id="22",
        title="Ingeniera",
        company="Beta",
        url="https://example.test/22",
    )
    initial_board = ApplicationBoard(
        (BoardColumn(applied_stage, (first, second)),), (), BoardSummary(2, 0, 0, 0, 0)
    )
    updated_board = ApplicationBoard(
        (
            BoardColumn(applied_stage, (first,)),
            BoardColumn(
                interview_stage,
                (replace(second, stage=interview_stage, next_step=prepare),),
            ),
        ),
        (),
        BoardSummary(2, 0, 1, 0, 0),
    )
    read_board = Mock(return_value=initial_board)
    monkeypatch.setattr(composition, "build_application_board", lambda: read_board)
    widgets = composition.show_applications_interface().children
    board, selector, message, button, output = widgets
    note_lines = ("NOTA_SINTÉTICA_ENTREVISTA", "Segunda línea de prueba")
    synthetic_note = "\n\n".join(note_lines)

    def update_stage(command):
        assert command == UpdateApplicationStage("22", synthetic_note)
        assert message.value == ""
        if update.call_count == 2:
            raise RuntimeError(synthetic_note)
        read_board.return_value = updated_board
        return UpdatedApplication("22", interview_stage, prepare, True)

    update = Mock(side_effect=update_stage)
    monkeypatch.setattr(composition, "update_application_stage", lambda: update)
    assert isinstance(message, Textarea)
    assert message.value == ""
    assert button.description == "Actualizar etapa"
    assert_choices(selector, [("11", "Analista", "Acme"), ("22", "Ingeniera", "Beta")])
    assert read_board.call_args_list == [call(BuildApplicationBoard())]
    assert "entrevistas 0" in board.value

    selector.value = "22"
    message.value = synthetic_note
    button.click()

    update.assert_called_once_with(UpdateApplicationStage("22", synthetic_note))
    assert message.value == ""
    assert selector.value == "22"
    assert "22" in printed(output) and "entrevista" in printed(output).lower()
    assert "preparar la entrevista" in board.value.lower()
    assert "entrevistas 1" in board.value
    assert "Ingeniera" in board.value and "Beta" in board.value
    assert read_board.call_args_list == [call(BuildApplicationBoard())] * 2
    widget_state = repr(Widget.get_manager_state(widgets=widgets))
    assert all(line not in widget_state for line in note_lines)

    message.value = synthetic_note
    button.click()

    assert (
        update.call_args_list
        == [call(UpdateApplicationStage("22", synthetic_note))] * 2
    )
    assert message.value == ""
    assert selector.value == "22"
    assert printed(output) == TECHNICAL_ERROR
    assert "entrevistas 1" in board.value
    widget_state = repr(Widget.get_manager_state(widgets=widgets))
    captured = capsys.readouterr()
    assert all(
        line not in widget_state + caplog.text + captured.out + captured.err
        for line in note_lines
    )

    message.value = "  "
    button.click()

    assert message.value == ""
    assert "vacío" in printed(output)
    assert update.call_count == 2


def test_show_brief_uses_selected_offer(monkeypatch):
    read_choices = Mock(
        return_value=(
            OfferChoice("11", "Analista", "Acme"),
            OfferChoice("22", "Analista", "Acme"),
        )
    )
    prepare = Mock(
        return_value=PreparedBrief(
            "22",
            "Analista",
            "Acme",
            "https://example.test/22",
            ("Alcance del puesto",),
            ("Ejemplo de presentación",),
            ("Pregunta de prueba",),
            ("Revisar el rol",),
            datetime(2026, 12, 9, tzinfo=UTC),
            True,
        )
    )
    monkeypatch.setattr(composition, "list_preparation_offers", lambda: read_choices)
    monkeypatch.setattr(composition, "prepare_application_brief", lambda: prepare)
    selector, button, output, _, cv_output, *_ = (
        composition.show_prepare_application_interface().children
    )

    read_choices.assert_called_once_with(ListPreparationOffers())
    assert_choices(selector, [("11", "Analista", "Acme"), ("22", "Analista", "Acme")])
    assert button.description == "Ver hoja de preparación"
    prepare.assert_not_called()

    selector.value = "22"
    button.click()

    prepare.assert_called_once_with(
        PrepareApplicationBrief("22", include_remembered=True)
    )
    (result,) = output.outputs
    assert cv_output.outputs == ()
    assert result["output_type"] == "display_data"
    html = result["data"]["text/html"]
    assert "<article" in html
    assert "Analista" in html and "Acme" in html
    for point in (
        "Alcance del puesto",
        "Ejemplo de presentación",
        "Pregunta de prueba",
        "Revisar el rol",
    ):
        assert point in html


@pytest.mark.parametrize("cleanup_pending", [False, True])
def test_show_cv_uses_selected_offer_and_its_own_output(
    monkeypatch, tmp_path, cleanup_pending
):
    read_choices = Mock(
        return_value=(
            OfferChoice("11", "Analista", "Acme"),
            OfferChoice("22", "Analista", "Acme"),
        )
    )
    pdf_path = tmp_path / "ejemplo & revisión" / "cv.pdf"
    prepare = Mock(
        return_value=PreparedCv(
            "22",
            "<h1>Candidatura de prueba</h1>",
            pdf_path,
            cleanup_pending=cleanup_pending,
        )
    )
    brief = Mock()
    monkeypatch.setattr(composition, "list_preparation_offers", lambda: read_choices)
    monkeypatch.setattr(composition, "prepare_application_cv", lambda: prepare)
    monkeypatch.setattr(composition, "prepare_application_brief", lambda: brief)
    selector, _, brief_output, button, output, *_ = (
        composition.show_prepare_application_interface().children
    )

    assert button.description == "CV adaptado"
    assert selector.value is None
    prepare.assert_not_called()
    selector.value = "22"
    button.click()

    prepare.assert_called_once_with(PrepareApplicationCv("22"))
    brief.assert_not_called()
    assert brief_output.outputs == ()
    (result,) = output.outputs
    assert result["output_type"] == "display_data"
    html = result["data"]["text/html"]
    assert "<iframe" in html and "sandbox" in html
    assert "&lt;h1&gt;Candidatura de prueba&lt;/h1&gt;" in html
    assert "ejemplo &amp; revisión/cv.pdf" in html
    assert ("cleanup_pending:" in html) == cleanup_pending
    if cleanup_pending:
        assert 'role="status"' in html
        assert "archivos temporales" in html and "para esta oferta" in html
    assert not button.disabled


@pytest.mark.parametrize(
    ("failure", "reason", "message"),
    [
        (CvFileError("not_found"), "not_found", "Falta cv.md"),
        (CvFileError("unreadable"), "unreadable", "leer cv.md"),
        (CvFileError("invalid_format"), "invalid_format", "formato inválido"),
        (CvAdapterError("ollama_unavailable"), "ollama_unavailable", "Ollama"),
        (CvAdapterError("model_not_found"), "model_not_found", "modelo"),
        (CvAdapterError("invalid_response"), "invalid_response", "inválida"),
        (CvPublicationError(), "publication_failed", "HTML y el PDF"),
        (
            CvPublicationError(cleanup_pending=True),
            "publication_failed",
            "HTML y el PDF",
        ),
        (RuntimeError("FALLO_SINTÉTICO_INVISIBLE"), None, TECHNICAL_ERROR),
    ],
)
def test_cv_replaces_preview_with_a_fixed_error(failure, reason, message):
    show_cv = AsyncMock(
        side_effect=[
            composition.ApplicationCvPreview(
                "<h1>Vista anterior</h1>", Path("data/applications/22/cv.pdf")
            ),
            failure,
        ]
    )
    selector, _, brief_output, button, output, *_ = make_prepare_application_interface(
        read_options=AsyncMock(return_value=(("Analista · Acme", "22"),)),
        show_brief=AsyncMock(),
        show_cv=show_cv,
        show_cover_letter=AsyncMock(),
        describe_error=composition.describe_error,
    ).children
    selector.value = "22"
    button.click()
    assert output.outputs[0]["output_type"] == "display_data"

    button.click()

    assert show_cv.await_args_list == [call("22")] * 2
    (result,) = output.outputs
    assert result["output_type"] == "stream"
    error = printed(output)
    if reason is None:
        assert error == message
    else:
        assert error.startswith(f"{reason}:")
        assert message in error
    cleanup_pending = (
        isinstance(failure, CvPublicationError) and failure.cleanup_pending
    )
    assert ("\ncleanup_pending:" in error) == cleanup_pending
    if cleanup_pending:
        assert "archivos temporales" in error and "para esta oferta" in error
    assert "FALLO_SINTÉTICO_INVISIBLE" not in error
    assert brief_output.outputs == ()
    assert not button.disabled


def test_cv_checks_memory_again_when_the_selected_offer_expires(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    offer_choice = OfferChoice("22", "Analista", "Acme")
    memory = Mock()
    read_choices = Mock(return_value=(offer_choice,))
    chat = Mock()
    monkeypatch.setattr(composition, "list_preparation_offers", lambda: read_choices)
    monkeypatch.setattr(composition, "_semantic_memory", lambda: memory)
    monkeypatch.setattr(ollama_cv_adapter, "make_local_ollama_chat", lambda _: chat)
    selector, _, brief_output, button, output, *_ = (
        composition.show_prepare_application_interface().children
    )
    selector.value = "22"
    memory.find_offer.return_value = None

    button.click()

    memory.find_offer.assert_called_once_with("22")
    chat.assert_not_called()
    assert printed(output).startswith("application_cv.linkedin_id.offer_not_in_memory:")
    assert brief_output.outputs == ()
    assert not (tmp_path / "data").exists()


@pytest.fixture
def cover_letter_workspace(tmp_path, monkeypatch):
    example_cv = Path(__file__).resolve().parents[2] / "cv.example.md"
    (tmp_path / "cv.md").write_text(
        example_cv.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (tmp_path / "profile.md").write_text(
        "Trabajé en diseño y código dentro del equipo de producto.", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    second_offer = RememberedOffer(
        "22",
        "Desarrolladora Python",
        "Acme",
        "https://example.test/22",
        "Buscamos a una persona que desarrolle la API de pedidos.",
    )
    first_offer = replace(
        second_offer,
        linkedin_id="11",
        company="Estudio Bruma",
        url="https://example.test/11",
    )
    offers = {"11": first_offer, "22": second_offer}
    memory = Mock()
    memory.list_offers.return_value = tuple(
        OfferChoice(item.linkedin_id, item.title, item.company)
        for item in offers.values()
    )
    memory.find_offer.side_effect = offers.get
    monkeypatch.setattr(composition, "_semantic_memory", lambda: memory)

    draft = {
        "language": "es",
        "greeting": "Hola, equipo de Acme",
        "paragraphs": [
            "Me interesa el puesto de desarrolladora en Acme. Desarrollé la API de pedidos.",
            "Automaticé los informes semanales de incidencias. Migré los informes a PostgreSQL.",
            "Colaboré con diseño en el equipo de producto. Podemos hablar del puesto en una llamada.",
        ],
    }
    chat = Mock(return_value={"message": {"content": json.dumps(draft)}})
    connect = Mock(return_value=chat)
    monkeypatch.setattr(
        ollama_cover_letter_generator, "make_local_ollama_chat", connect
    )
    return memory, connect, chat, draft


def test_cover_letter_button_saves_and_displays_the_selected_offer_draft(
    cover_letter_workspace, tmp_path
):
    memory, connect, chat, draft = cover_letter_workspace
    selector, _, brief_output, _, cv_output, button, output = (
        composition.show_prepare_application_interface().children
    )
    assert button.description == "Carta de presentación"
    labels = {linkedin_id: label for label, linkedin_id in selector.options}
    assert labels.keys() == {"11", "22"}
    assert "Estudio Bruma" in labels["11"]
    assert "Acme" in labels["22"]
    assert all("Desarrolladora Python" in label for label in labels.values())
    assert selector.value is None
    chat.assert_not_called()

    selector.value = "22"
    button.click()

    memory.find_offer.assert_called_once_with("22")
    assert memory.mock_calls == [call.list_offers(), call.find_offer("22")]
    connect.assert_called_once_with("http://127.0.0.1:11434")
    chat.assert_called_once()
    request = chat.call_args.kwargs
    assert request["model"] == "qwen3:4b-instruct"
    assert request["format"]["type"] == "object"
    sources = json.loads(request["messages"][1]["content"])
    assert sources["offer"]["company"] == "Acme"
    assert "API de pedidos" in sources["offer"]["description"]
    assert "diseño y código" in sources["profile"]
    assert "API para consultar pedidos" in sources["cv"]
    assert "alba.robles@example.com" not in sources["cv"]

    path = Path("data/applications/22/cover_letter.md")
    markdown = (tmp_path / path).read_text(encoding="utf-8")
    greeting, *paragraphs, signature = markdown.strip().split("\n\n")
    assert greeting == "Hola, equipo de Acme"
    assert len(paragraphs) == 3
    assert all(paragraph in markdown for paragraph in draft["paragraphs"])
    assert len(markdown.split()) <= 250
    assert signature == "Alba Robles Martín"
    assert not (tmp_path / "data/applications/11").exists()
    assert output.outputs[0]["output_type"] == "stream"
    assert str(path) in printed(output)
    assert markdown in printed(output)
    assert brief_output.outputs == cv_output.outputs == ()
    assert not button.disabled


def test_cover_letter_replacement_confirmation_is_reset_on_selection_change(
    cover_letter_workspace,
):
    _, _, chat, _ = cover_letter_workspace
    files = CoverLetterFiles(root=Path("data/applications"))
    notes = "Cambios en el editor local.\n"
    other_notes = "Borrador de otra oferta.\n"
    path = files.publish_cover_letter("22", notes, replace_existing=False)
    other_path = files.publish_cover_letter("11", other_notes, replace_existing=False)
    interface = composition.show_prepare_application_interface()
    selector, *_, button, output = interface.children
    selector.value = "22"

    button.click()

    assert button.description == "Reemplazar carta"
    assert "reemplazo" in printed(output)
    assert path.read_text(encoding="utf-8") == notes
    chat.assert_not_called()

    selector.value = "11"

    assert button.description == "Carta de presentación"
    assert output.outputs == ()
    button.click()
    assert button.description == "Reemplazar carta"
    assert other_path.read_text(encoding="utf-8") == other_notes
    chat.assert_not_called()

    selector.value = "22"
    button.click()
    assert button.description == "Reemplazar carta"
    assert path.read_text(encoding="utf-8") == notes
    chat.assert_not_called()

    button.click()

    chat.assert_called_once()
    assert button.description == "Carta de presentación"
    markdown = path.read_text(encoding="utf-8")
    assert "Hola, equipo de Acme" in markdown
    assert notes not in markdown
    assert other_path.read_text(encoding="utf-8") == other_notes


def test_cover_letter_offers_confirmation_if_another_process_publishes_first(
    cover_letter_workspace,
):
    _, _, chat, _ = cover_letter_workspace
    files = CoverLetterFiles(root=Path("data/applications"))
    notes = "Borrador publicado durante la generación.\n"

    def publish_during_generation(**_request):
        files.publish_cover_letter("22", notes, replace_existing=False)
        return chat.return_value

    chat.side_effect = publish_during_generation
    interface = composition.show_prepare_application_interface()
    selector, *_, button, output = interface.children
    selector.value = "22"

    button.click()

    path = Path("data/applications/22/cover_letter.md")
    assert path.read_text(encoding="utf-8") == notes
    assert button.description == "Reemplazar carta"
    assert "reemplazo" in printed(output)

    chat.side_effect = None
    button.click()

    assert chat.call_count == 2
    assert "Hola, equipo de Acme" in path.read_text(encoding="utf-8")
    assert str(path) in printed(output)


@pytest.mark.parametrize(
    ("failure", "reason", "message"),
    [
        ("expired_offer", "cover_letter.linkedin_id.offer_not_in_memory", "memoria"),
        ("offline", "ollama_unavailable", "Ollama"),
        ("missing_model", "model_not_found", "modelo"),
        ("invalid_schema", "invalid_response", "inválida"),
        ("invalid_draft", "cover_letter.draft.invalid_cover_letter", "inválida"),
    ],
)
def test_cover_letter_button_shows_fixed_errors_without_saving(
    cover_letter_workspace, failure, reason, message
):
    memory, _, chat, draft = cover_letter_workspace
    private_marker = "TEXTO FICTICIO PRIVADO"
    interface = composition.show_prepare_application_interface()
    selector, *_, button, output = interface.children
    selector.value = "22"
    if failure == "expired_offer":
        memory.find_offer.side_effect = None
        memory.find_offer.return_value = None
    elif failure in {"offline", "missing_model"}:
        error = OSError(private_marker)
        error.status_code = 404 if failure == "missing_model" else 503
        chat.side_effect = error
    elif failure == "invalid_schema":
        chat.return_value = {"message": {"content": private_marker}}
    else:
        draft["greeting"] = private_marker
        chat.return_value = {"message": {"content": json.dumps(draft)}}

    button.click()

    assert printed(output).startswith(f"{reason}:")
    assert message in printed(output)
    assert private_marker not in printed(output)
    assert not Path("data/applications/22/cover_letter.md").exists()
    assert chat.call_count == (0 if failure == "expired_offer" else 1)
    assert button.description == "Carta de presentación"
    assert not button.disabled


def test_failed_confirmed_replacement_preserves_the_edited_letter(
    cover_letter_workspace,
):
    _, _, chat, _ = cover_letter_workspace
    notes = "Cambios en el editor local.\n"
    files = CoverLetterFiles(root=Path("data/applications"))
    path = files.publish_cover_letter("22", notes, replace_existing=False)
    interface = composition.show_prepare_application_interface()
    selector, *_, button, output = interface.children
    selector.value = "22"
    button.click()
    assert button.description == "Reemplazar carta"
    chat.side_effect = OSError("Fallo ficticio de Ollama")

    button.click()

    assert printed(output).startswith("ollama_unavailable:")
    assert path.read_text(encoding="utf-8") == notes
    assert button.description == "Carta de presentación"
    assert not button.disabled


def test_actions_require_a_selection():
    options = (("Analista · Acme", "11"),)
    error = composition.describe_error
    reject, apply, update, show = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
    show_cv = AsyncMock()
    show_letter = AsyncMock()
    _, _, _, reject_button, reject_output, apply_button, apply_output, *_ = (
        make_daily_shortlist_interface(
            search=AsyncMock(),
            reject=reject,
            mark_applied=apply,
            forget=AsyncMock(),
            describe_error=error,
        ).children
    )
    _, _, message, update_button, update_output = make_applications_interface(
        read_board=AsyncMock(
            return_value=(composition.ApplicationBoardHtml("<div></div>"), options)
        ),
        update=update,
        describe_error=error,
    ).children
    _, show_button, show_output, cv_button, cv_output, letter_button, letter_output = (
        make_prepare_application_interface(
            read_options=AsyncMock(return_value=options),
            show_brief=show,
            show_cv=show_cv,
            show_cover_letter=show_letter,
            describe_error=error,
        ).children
    )
    (
        empty_selector,
        empty_button,
        empty_output,
        empty_cv_button,
        empty_cv_output,
        empty_letter_button,
        empty_letter_output,
    ) = make_prepare_application_interface(
        read_options=AsyncMock(return_value=()),
        show_brief=show,
        show_cv=show_cv,
        show_cover_letter=show_letter,
        describe_error=error,
    ).children

    message.value = "BORRADOR_SINTÉTICO"
    for button in (
        reject_button,
        apply_button,
        update_button,
        show_button,
        cv_button,
        letter_button,
        empty_button,
        empty_cv_button,
        empty_letter_button,
    ):
        button.click()

    for action in (reject, apply, update, show, show_cv, show_letter):
        action.assert_not_called()
    assert (
        printed(reject_output)
        == printed(apply_output)
        == printed(show_output)
        == printed(cv_output)
        == printed(letter_output)
        == "Selecciona una oferta."
    )
    assert printed(update_output) == "Selecciona una solicitud."
    assert message.value == ""
    assert empty_selector.options == ()
    assert (
        printed(empty_output)
        == printed(empty_cv_output)
        == printed(empty_letter_output)
        == "No hay ofertas disponibles para preparar."
    )


@pytest.mark.parametrize("fails", [False, True])
def test_long_actions_disable_button_until_finished(fails):
    async def click_while_running():
        started = asyncio.Event()
        release = asyncio.Event()

        async def search_result():
            started.set()
            await release.wait()
            if fails:
                raise RuntimeError("fallo sintético")
            return "Búsqueda terminada", ()

        search = AsyncMock(side_effect=search_result)
        button, output, *_ = make_daily_shortlist_interface(
            search=search,
            reject=AsyncMock(),
            mark_applied=AsyncMock(),
            forget=AsyncMock(),
            describe_error=composition.describe_error,
        ).children

        button.click()
        await asyncio.wait_for(started.wait(), timeout=1)
        assert button.disabled
        button.click()

        release.set()
        await asyncio.sleep(0)

        search.assert_awaited_once_with()
        assert not button.disabled
        assert printed(output) == (TECHNICAL_ERROR if fails else "Búsqueda terminada")

    asyncio.run(click_while_running())
