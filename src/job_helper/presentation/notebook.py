import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from html import escape
from typing import Any, Protocol

from ipywidgets import HTML, Button, Dropdown, Layout, Output, Textarea, VBox

OfferOptions = tuple[tuple[str, str], ...]
ErrorMessage = Callable[[Exception], str]
NO_PREPARATION_OFFERS = "No hay ofertas disponibles para preparar."
COVER_LETTER_LABEL = "Carta de presentación"


class HtmlResult(Protocol):
    def _repr_html_(self) -> str: ...


class CoverLetterReplacementRequired(Exception):
    pass


ActionResult = str | HtmlResult | None
Action = Callable[[], Awaitable[ActionResult]]


def _schedule(operation: Coroutine[Any, Any, None]) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(operation)
    else:
        loop.create_task(operation)


def _action(
    label: str, capture: Action, describe_error: ErrorMessage
) -> tuple[Button, Output]:
    button = Button(description=label, layout=Layout(width="auto"))
    output = Output()

    async def finish(operation: Awaitable[ActionResult]) -> None:
        try:
            result = await operation
            if isinstance(result, str):
                output.append_stdout(result)
            elif result is not None:
                output.append_display_data(result)
        except Exception as error:  # noqa: BLE001
            output.append_stdout(describe_error(error))
        finally:
            button.disabled = False

    def clicked(_: Button) -> None:
        if button.disabled:
            return
        button.disabled = True
        output.outputs = ()
        try:
            operation = capture()
        except Exception as error:  # noqa: BLE001
            output.append_stdout(describe_error(error))
            button.disabled = False
            return
        _schedule(finish(operation))

    button.on_click(clicked)
    return button, output


def _offer_selector(description: str) -> Dropdown:
    return Dropdown(
        description=description,
        options=(),
        layout=Layout(width="100%"),
    )


def _set_options(
    selector: Dropdown, options: OfferOptions, *, keep_value: bool
) -> None:
    value = selector.value if keep_value else None
    with selector.hold_sync():
        selector.options = options
        selector.value = value if any(key == value for _, key in options) else None


async def _act_on_selected(
    linkedin_id: str | None,
    action: Callable[[str], Awaitable[ActionResult]],
    selection_message: str,
) -> ActionResult:
    if linkedin_id is None:
        return selection_message
    return await action(linkedin_id)


def make_daily_shortlist_interface(
    *,
    search: Callable[[], Awaitable[tuple[str, OfferOptions]]],
    reject: Callable[[str], Awaitable[str]],
    mark_applied: Callable[[str], Awaitable[str]],
    forget: Callable[[], Awaitable[str]],
    describe_error: ErrorMessage,
) -> VBox:
    selector = _offer_selector("Oferta")

    async def search_and_select() -> str:
        text, options = await search()
        _set_options(selector, options, keep_value=False)
        return text

    search_controls = _action("Buscar ofertas", search_and_select, describe_error)
    reject_controls = _action(
        "Rechazar",
        lambda: _act_on_selected(selector.value, reject, "Selecciona una oferta."),
        describe_error,
    )
    applied_controls = _action(
        "Marcar como solicitada",
        lambda: _act_on_selected(
            selector.value, mark_applied, "Selecciona una oferta."
        ),
        describe_error,
    )
    forget_controls = _action("Olvidar ofertas antiguas", forget, describe_error)
    return VBox(
        (
            *search_controls,
            selector,
            *reject_controls,
            *applied_controls,
            *forget_controls,
        )
    )


def make_applications_interface(
    *,
    read_board: Callable[[], Awaitable[tuple[HtmlResult, OfferOptions]]],
    update: Callable[[str, str], Awaitable[str]],
    describe_error: ErrorMessage,
) -> VBox:
    board = HTML()
    selector = _offer_selector("Solicitud")
    message = Textarea(
        description="Correo o nota",
        continuous_update=False,
        layout=Layout(width="100%"),
        style={"description_width": "initial"},
    )

    async def refresh() -> None:
        try:
            result, options = await read_board()
        except Exception as error:  # noqa: BLE001
            board.value = f"<p>{escape(describe_error(error))}</p>"
        else:
            board.value = result._repr_html_()
            _set_options(selector, options, keep_value=True)

    async def submit(linkedin_id: str | None, text: str) -> str:
        if linkedin_id is None:
            return "Selecciona una solicitud."
        if not text.strip():
            return "El mensaje no puede estar vacío."
        result = await update(linkedin_id, text)
        await refresh()
        return result

    def capture() -> Awaitable[str]:
        text = message.value
        message.value = ""
        return submit(selector.value, text)

    update_controls = _action("Actualizar etapa", capture, describe_error)
    _schedule(refresh())
    return VBox((board, selector, message, *update_controls))


def make_prepare_application_interface(
    *,
    read_options: Callable[[], Awaitable[OfferOptions]],
    show_brief: Callable[[str], Awaitable[HtmlResult]],
    show_cv: Callable[[str], Awaitable[HtmlResult]],
    show_cover_letter: Callable[[str, bool], Awaitable[str]],
    describe_error: ErrorMessage,
) -> VBox:
    selector = _offer_selector("Oferta")
    selection_revision = 0
    replacement_pending = False

    def capture(
        action: Callable[[str], Awaitable[ActionResult]],
    ) -> Awaitable[ActionResult]:
        selection_message = (
            "Selecciona una oferta." if selector.options else NO_PREPARATION_OFFERS
        )
        return _act_on_selected(selector.value, action, selection_message)

    brief_button, brief_output = _action(
        "Ver hoja de preparación", lambda: capture(show_brief), describe_error
    )
    cv_controls = _action("CV adaptado", lambda: capture(show_cv), describe_error)

    def reset_replacement() -> None:
        nonlocal replacement_pending
        replacement_pending = False
        letter_button.description = COVER_LETTER_LABEL

    def selection_changed(_: object) -> None:
        nonlocal selection_revision
        selection_revision += 1
        reset_replacement()
        letter_output.outputs = ()

    def capture_cover_letter() -> Awaitable[ActionResult]:
        revision = selection_revision
        replace_existing = replacement_pending
        reset_replacement()
        operation = capture(
            lambda linkedin_id: show_cover_letter(linkedin_id, replace_existing)
        )

        async def show_selected_letter() -> ActionResult:
            nonlocal replacement_pending
            try:
                result = await operation
            except Exception as error:
                if revision != selection_revision:
                    return None
                if not isinstance(error, CoverLetterReplacementRequired):
                    raise
                replacement_pending = True
                letter_button.description = "Reemplazar carta"
                return str(error)
            return result if revision == selection_revision else None

        return show_selected_letter()

    letter_button, letter_output = _action(
        COVER_LETTER_LABEL, capture_cover_letter, describe_error
    )
    selector.observe(selection_changed, names="value")

    async def load_options() -> None:
        try:
            options = await read_options()
            _set_options(selector, options, keep_value=False)
            if not options:
                brief_output.append_stdout(NO_PREPARATION_OFFERS)
        except Exception as error:  # noqa: BLE001
            brief_output.append_stdout(describe_error(error))

    _schedule(load_options())
    return VBox(
        (
            selector,
            brief_button,
            brief_output,
            *cv_controls,
            letter_button,
            letter_output,
        )
    )
