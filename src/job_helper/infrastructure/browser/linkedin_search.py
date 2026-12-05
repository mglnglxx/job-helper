import re
from collections.abc import Callable, Sequence
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Locator, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from job_helper.application.ports import OfferDetail
from job_helper.domain.emergency_stop import EmergencyDetection
from job_helper.domain.human_typing import BACKSPACE, Keystroke
from job_helper.domain.job_offer import JobOffer
from job_helper.infrastructure.browser.emergency_signals import read_emergency_signal
from job_helper.infrastructure.browser.job_cards import JOB_LINK_MARK, parse_job_cards
from job_helper.infrastructure.browser.job_detail import (
    DESCRIPTION_HEADINGS,
    parse_job_detail,
)

JOBS_URL = "https://www.linkedin.com/jobs/"

# Nombres accesibles por ajustar cuando llegue la navegación real.
TITLE_BOX_NAMES = re.compile(
    r"title,? skill|job title|search by title|cargo,? aptitud|puesto|buscar empleos",
    re.IGNORECASE,
)
LOCATION_BOX_NAMES = re.compile(
    r"city|location|ciudad|ubicaci[oó]n|localidad", re.IGNORECASE
)
# Alias para que composition.py tipe la página sin importar Playwright.
BrowserPage = Page

BOX_ROLES = ("combobox", "searchbox")

BOX_TIMEOUT_MS = 10_000
RESULTS_TIMEOUT_MS = 15_000
DETAIL_TIMEOUT_MS = 15_000
SCROLL_STEP_PIXELS = 600

LinkedInSearchReason = Literal[
    "title_box_not_found",
    "location_box_not_found",
    "results_not_loaded",
    "offer_link_not_found",
    "offer_not_loaded",
]

_MESSAGES: dict[LinkedInSearchReason, str] = {
    "title_box_not_found": "motivo: title_box_not_found; no aparece la caja del puesto",
    "location_box_not_found": (
        "motivo: location_box_not_found; no aparece la caja de la ubicación"
    ),
    "results_not_loaded": "motivo: results_not_loaded; los resultados no cargan",
    "offer_link_not_found": (
        "motivo: offer_link_not_found; no aparece el enlace de la oferta"
    ),
    "offer_not_loaded": "motivo: offer_not_loaded; el detalle de la oferta no carga",
}


class LinkedInSearchError(Exception):
    # El mensaje es fijo por motivo: nunca lleva el texto buscado ni URL.
    def __init__(self, *, reason: LinkedInSearchReason) -> None:
        message = _MESSAGES[reason]
        super().__init__(message)
        self.reason = reason
        self.message = message


class LinkedInJobSearch:
    def __init__(self, page: Page, *, wait: Callable[[float], None]) -> None:
        self._page = page
        self._wait = wait

    async def open_jobs_page(self) -> None:
        await self._page.goto(JOBS_URL)

    async def read_signal(self) -> EmergencyDetection | None:
        return await read_emergency_signal(self._page)

    async def type_title(self, plan: Sequence[Keystroke]) -> None:
        box = await self._find_box(TITLE_BOX_NAMES, "title_box_not_found")
        await box.click()
        await self._type(plan)

    async def type_location(self, plan: Sequence[Keystroke]) -> None:
        box = await self._find_box(LOCATION_BOX_NAMES, "location_box_not_found")
        await box.click()
        await self._page.keyboard.press("ControlOrMeta+A")
        await self._page.keyboard.press(BACKSPACE)
        await self._type(plan)

    async def submit_search(self) -> None:
        await self._page.keyboard.press("Enter")
        try:
            await self._page.wait_for_url(_is_results_url, timeout=RESULTS_TIMEOUT_MS)
            await self._page.wait_for_load_state(
                "domcontentloaded", timeout=RESULTS_TIMEOUT_MS
            )
        except PlaywrightTimeoutError as error:
            raise LinkedInSearchError(reason="results_not_loaded") from error

    async def pause(self, seconds: float) -> None:
        self._wait(seconds)

    async def scroll_results(self, pauses: Sequence[float]) -> None:
        link = self._page.locator(f'a[href*="{JOB_LINK_MARK}"]').first
        box = await link.bounding_box() if await link.count() else None
        if box is not None:
            await self._page.mouse.move(
                box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            )
        await self._page.mouse.wheel(0, SCROLL_STEP_PIXELS)
        for seconds in pauses:
            self._wait(seconds)
            await self._page.mouse.wheel(0, SCROLL_STEP_PIXELS)

    async def read_job_cards(self) -> tuple[JobOffer, ...]:
        return parse_job_cards(await self._page.content())

    async def open_offer(self, linkedin_id: str) -> None:
        link = self._page.locator(_offer_link_selector(linkedin_id)).first
        try:
            await link.wait_for(state="visible", timeout=BOX_TIMEOUT_MS)
        except PlaywrightTimeoutError as error:
            raise LinkedInSearchError(reason="offer_link_not_found") from error
        await link.scroll_into_view_if_needed()
        box = await link.bounding_box()
        if box is None:
            raise LinkedInSearchError(reason="offer_link_not_found")
        await self._page.mouse.click(
            box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        )
        try:
            # La URL distingue el panel nuevo del de la oferta anterior.
            await self._page.wait_for_url(
                lambda url: _names_offer(url, linkedin_id), timeout=DETAIL_TIMEOUT_MS
            )
            await self._page.get_by_text(_DESCRIPTION_HEADING).first.wait_for(
                state="visible", timeout=DETAIL_TIMEOUT_MS
            )
        except PlaywrightTimeoutError as error:
            raise LinkedInSearchError(reason="offer_not_loaded") from error

    async def read_offer_detail(self) -> OfferDetail:
        return parse_job_detail(await self._page.content())

    async def _find_box(
        self, names: re.Pattern[str], reason: LinkedInSearchReason
    ) -> Locator:
        boxes = self._page.get_by_role(BOX_ROLES[0], name=names).or_(
            self._page.get_by_role(BOX_ROLES[1], name=names)
        )
        box = boxes.first
        try:
            await box.wait_for(state="visible", timeout=BOX_TIMEOUT_MS)
        except PlaywrightTimeoutError as error:
            raise LinkedInSearchError(reason=reason) from error
        return box

    async def _type(self, plan: Sequence[Keystroke]) -> None:
        for keystroke in plan:
            if keystroke.key == BACKSPACE:
                await self._page.keyboard.press(BACKSPACE)
            else:
                await self._page.keyboard.type(keystroke.key)
            self._wait(keystroke.pause)


def _is_results_url(url: str) -> bool:
    return urlsplit(url).path.rstrip("/") != urlsplit(JOBS_URL).path.rstrip("/")


_DESCRIPTION_HEADING = re.compile(
    "^\\s*(" + "|".join(re.escape(name) for name in DESCRIPTION_HEADINGS) + ")\\s*$",
    re.IGNORECASE,
)


def _offer_link_selector(linkedin_id: str) -> str:
    base = f"{JOB_LINK_MARK}{linkedin_id}".replace("\\", "\\\\").replace('"', '\\"')
    return ", ".join(
        [f'a[href*="{base}/"]', f'a[href*="{base}?"]', f'a[href*="{base}#"]']
        + [f'a[href$="{base}"]']
    )


def _names_offer(url: str, linkedin_id: str) -> bool:
    parts = urlsplit(url)
    return linkedin_id in parse_qs(parts.query).get("currentJobId", []) or bool(
        re.search(
            rf"{re.escape(JOB_LINK_MARK)}{re.escape(linkedin_id)}(?:/|$)", parts.path
        )
    )
