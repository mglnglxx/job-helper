import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Locator, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from job_helper.application.ports import (
    OfferDetail,
    OfferNotOpenedError,
    SearchFailedError,
)
from job_helper.domain.emergency_stop import EmergencyDetection
from job_helper.domain.human_typing import BACKSPACE, Keystroke
from job_helper.domain.job_offer import JobOffer
from job_helper.infrastructure.browser.emergency_signals import read_emergency_signal
from job_helper.infrastructure.browser.job_cards import (
    JOB_CARD_KEY_PREFIX,
    JOB_LINK_MARK,
    parse_job_cards,
)
from job_helper.infrastructure.browser.job_detail import (
    DESCRIPTION_BOX_TESTID,
    parse_job_detail,
)

JOBS_URL = "https://www.linkedin.com/jobs/"
RESULTS_PATH_PREFIX = "/jobs/search-results"

# Alias para que composition.py tipe la página sin importar Playwright.
BrowserPage = Page


@dataclass(frozen=True)
class VerifiedLocation:
    geo_id: str
    names: tuple[str, ...]


# Ubicaciones verificadas a mano. Solo validan la opción que LinkedIn sugiere:
# nunca sirven para construir una URL.
VERIFIED_LOCATIONS: Mapping[str, VerifiedLocation] = {
    "Unión Europea": VerifiedLocation("91000000", ("Unión Europea", "European Union")),
    "España": VerifiedLocation("105646813", ("España", "Spain")),
    "Polonia": VerifiedLocation("105072130", ("Polonia", "Poland")),
    "Madrid": VerifiedLocation("100994331", ("Madrid",)),
    "Madrid y alrededores": VerifiedLocation(
        "90009790", ("Madrid y alrededores", "Greater Madrid Metropolitan Area")
    ),
}

SEARCH_BOX = (
    'input[data-testid="typeahead-input"][componentkey="jobSearchBox"], '
    'input[data-testid="typeahead-input"][componentkey="semanticSearchBox"]'
)
LOCATION_TRIGGER = '[role="button"][aria-label^="Ubicación "], [role="button"][aria-label^="Location "]'
LOCATION_BOX = '[componentkey="LocationTypeahead_TextEditor"][role="textbox"]'
LOCATION_LIST = '[componentkey="semanticSearchBoxLocationList"]'
LOCATION_OPTION = f'{LOCATION_LIST} a[data-view-name="job-search-location-tyah-result"]'
ALL_FILTERS_BUTTON = 'button[componentkey="SearchResults_AllFiltersButton"]'
LAST_24_HOURS_RADIO = (
    'aside input[type="radio"][aria-label="Últimas 24 horas"], '
    'aside [role="radio"][aria-label="Últimas 24 horas"], '
    'aside input[type="radio"][aria-label="Past 24 hours"], '
    'aside [role="radio"][aria-label="Past 24 hours"]'
)
SHOW_RESULTS_LINK = re.compile(r"^\s*(Mostrar resultados|Show results)", re.IGNORECASE)
RESULTS_COUNTER = 'div[componentkey="searchResultsHeaderComponent"]'
UPDATING_NOTICE = re.compile(
    r"Actualizando tu búsqueda|Updating your search", re.IGNORECASE
)
JOB_CARD = f'div[componentkey^="{JOB_CARD_KEY_PREFIX}"]'
DESCRIPTION_BOX = f'[data-testid="{DESCRIPTION_BOX_TESTID}"]'

BOX_TIMEOUT_MS = 10_000
RESULTS_TIMEOUT_MS = 15_000
DETAIL_TIMEOUT_MS = 15_000
SCROLL_STEP_PIXELS = 600
STABLE_ATTEMPTS = 30
STABLE_PAUSE_SECONDS = 1.0
CHECKED_ATTEMPTS = 5
LOCATION_CONFIRM_ATTEMPTS = int(RESULTS_TIMEOUT_MS / 1000 / STABLE_PAUSE_SECONDS)
LOCATION_LABEL_PREFIXES = ("Ubicación ", "Location ")

LinkedInSearchReason = Literal[
    "search_box_not_found",
    "results_not_loaded",
    "unknown_location",
    "location_filter_not_found",
    "location_mismatch",
    "date_filter_not_found",
    "offer_card_not_found",
    "offer_not_loaded",
]

_MESSAGES: dict[LinkedInSearchReason, str] = {
    "search_box_not_found": (
        "motivo: search_box_not_found; no aparece la caja de búsqueda"
    ),
    "results_not_loaded": "motivo: results_not_loaded; los resultados no cargan",
    "unknown_location": (
        "motivo: unknown_location; una ubicación no está en el mapa verificado"
    ),
    "location_filter_not_found": (
        "motivo: location_filter_not_found; no aparece el filtro de ubicación"
    ),
    "location_mismatch": (
        "motivo: location_mismatch; ninguna opción sugerida coincide con la ubicación"
    ),
    "date_filter_not_found": (
        "motivo: date_filter_not_found; no aparece el filtro de fecha"
    ),
    "offer_card_not_found": (
        "motivo: offer_card_not_found; no aparece la tarjeta de la oferta"
    ),
    "offer_not_loaded": "motivo: offer_not_loaded; el detalle de la oferta no carga",
}


class LinkedInSearchError(SearchFailedError):
    # El mensaje es fijo por motivo: nunca lleva el texto buscado ni URL.
    def __init__(self, *, reason: LinkedInSearchReason) -> None:
        message = _MESSAGES[reason]
        super().__init__(message)
        self.reason = reason
        self.message = message


class LinkedInOfferNotOpenedError(LinkedInSearchError, OfferNotOpenedError):
    pass


class LinkedInJobSearch:
    def __init__(self, page: Page, *, wait: Callable[[float], None]) -> None:
        self._page = page
        self._wait = wait

    async def open_jobs_page(self) -> None:
        await self._page.goto(JOBS_URL)

    async def read_signal(self) -> EmergencyDetection | None:
        return await read_emergency_signal(self._page)

    def check_locations(self, locations: Sequence[str]) -> None:
        if any(location not in VERIFIED_LOCATIONS for location in locations):
            raise LinkedInSearchError(reason="unknown_location")

    async def type_query(self, plan: Sequence[Keystroke]) -> None:
        box = self._page.locator(SEARCH_BOX).first
        await self._wait_visible(box, "search_box_not_found", BOX_TIMEOUT_MS)
        await box.click()
        await self._type(plan)

    async def submit_search(self) -> None:
        await self._page.keyboard.press("Enter")
        try:
            await self._page.wait_for_url(_is_results_url, timeout=RESULTS_TIMEOUT_MS)
        except PlaywrightTimeoutError as error:
            raise LinkedInSearchError(reason="results_not_loaded") from error
        await self._wait_until_stable()

    async def pick_location(self, location: str, plan: Sequence[Keystroke]) -> None:
        verified = VERIFIED_LOCATIONS.get(location)
        if verified is None:
            raise LinkedInSearchError(reason="unknown_location")
        geo_id = verified.geo_id
        trigger = self._page.locator(LOCATION_TRIGGER).first
        await self._wait_visible(trigger, "location_filter_not_found", BOX_TIMEOUT_MS)
        if await self._applied_location_name(trigger) in verified.names:
            return
        await trigger.click()
        box = self._page.locator(LOCATION_BOX).first
        await self._wait_visible(box, "location_filter_not_found", BOX_TIMEOUT_MS)
        await box.click()
        await self._page.keyboard.press("ControlOrMeta+A")
        await self._page.keyboard.press(BACKSPACE)
        await self._type(plan)
        options = self._page.locator(LOCATION_OPTION)
        await self._wait_visible(options.first, "location_mismatch", BOX_TIMEOUT_MS)
        for index in range(await options.count()):
            option = options.nth(index)
            text = " ".join((await option.inner_text()).split())
            href = await option.get_attribute("href")
            if text in verified.names or _geo_id(href) == geo_id:
                await option.click()
                await self._wait_location_confirmed(trigger, verified)
                await self._wait_until_stable()
                return
        raise LinkedInSearchError(reason="location_mismatch")

    async def _wait_location_confirmed(
        self, trigger: Locator, verified: VerifiedLocation
    ) -> None:
        for attempt in range(LOCATION_CONFIRM_ATTEMPTS):
            if (
                _geo_id(self._page.url) == verified.geo_id
                or await self._applied_location_name(trigger) in verified.names
            ):
                return
            if attempt < LOCATION_CONFIRM_ATTEMPTS - 1:
                self._wait(STABLE_PAUSE_SECONDS)
        raise LinkedInSearchError(reason="location_mismatch")

    async def _applied_location_name(self, trigger: Locator) -> str | None:
        if not await trigger.count():
            return None
        label = await trigger.get_attribute("aria-label")
        for prefix in LOCATION_LABEL_PREFIXES:
            if label and label.startswith(prefix):
                return " ".join(label[len(prefix) :].split())
        return None

    async def filter_last_24_hours(self) -> None:
        all_filters = self._page.locator(ALL_FILTERS_BUTTON).filter(visible=True).first
        await self._wait_visible(all_filters, "date_filter_not_found", BOX_TIMEOUT_MS)
        await all_filters.click()
        radio = self._page.locator(LAST_24_HOURS_RADIO).first
        try:
            await radio.wait_for(state="attached", timeout=BOX_TIMEOUT_MS)
        except PlaywrightTimeoutError as error:
            raise LinkedInSearchError(reason="date_filter_not_found") from error
        target = radio
        if not await radio.is_visible():
            radio_id = await radio.get_attribute("id")
            target = (
                self._page.locator(f'label[for="{radio_id}"]').first
                if radio_id
                else self._page.locator("label").filter(has=radio).first
            )
        await self._wait_visible(target, "date_filter_not_found", BOX_TIMEOUT_MS)
        await target.click()
        await self._wait_checked(radio)
        apply = (
            self._page.locator("aside")
            .get_by_role("link", name=SHOW_RESULTS_LINK)
            .first
        )
        await self._wait_visible(apply, "date_filter_not_found", BOX_TIMEOUT_MS)
        await apply.click()
        await self._wait_until_stable()

    async def _wait_checked(self, radio: Locator) -> None:
        for attempt in range(CHECKED_ATTEMPTS):
            if await radio.is_checked():
                return
            if attempt < CHECKED_ATTEMPTS - 1:
                self._wait(STABLE_PAUSE_SECONDS)
        raise LinkedInSearchError(reason="date_filter_not_found")

    async def pause(self, seconds: float) -> None:
        self._wait(seconds)

    async def scroll_results(self, pauses: Sequence[float]) -> None:
        card = self._page.locator(JOB_CARD).first
        box = await card.bounding_box() if await card.count() else None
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
        key = f"{JOB_CARD_KEY_PREFIX}{linkedin_id}"
        card = self._page.locator(f'div[componentkey="{_css_escape(key)}"]').first
        try:
            await card.wait_for(state="visible", timeout=BOX_TIMEOUT_MS)
            target = card
            if await card.get_attribute("role") != "button":
                target = card.locator('[role="button"]').first
                if not await target.count():
                    raise LinkedInOfferNotOpenedError(reason="offer_card_not_found")
            await target.click(timeout=BOX_TIMEOUT_MS)
        except PlaywrightTimeoutError as error:
            raise LinkedInOfferNotOpenedError(reason="offer_card_not_found") from error
        try:
            # La URL distingue el panel nuevo del de la oferta anterior.
            await self._page.wait_for_url(
                lambda url: _names_offer(url, linkedin_id), timeout=DETAIL_TIMEOUT_MS
            )
            await (
                self._page.locator(DESCRIPTION_BOX)
                .filter(visible=True)
                .first.wait_for(state="visible", timeout=DETAIL_TIMEOUT_MS)
            )
        except PlaywrightTimeoutError as error:
            raise LinkedInOfferNotOpenedError(reason="offer_not_loaded") from error

    async def read_offer_detail(self) -> OfferDetail:
        return parse_job_detail(await self._page.content())

    async def _wait_visible(
        self, locator: Locator, reason: LinkedInSearchReason, timeout_ms: int
    ) -> None:
        try:
            await locator.wait_for(state="visible", timeout=timeout_ms)
        except PlaywrightTimeoutError as error:
            raise LinkedInSearchError(reason=reason) from error

    async def _wait_until_stable(self) -> None:
        previous: str | None = None
        for _ in range(STABLE_ATTEMPTS):
            current = await self._read_counter()
            if current is not None and current == previous:
                return
            previous = current
            self._wait(STABLE_PAUSE_SECONDS)
        raise LinkedInSearchError(reason="results_not_loaded")

    async def _read_counter(self) -> str | None:
        if await self._page.get_by_text(UPDATING_NOTICE).first.is_visible():
            return None
        counter = self._page.locator(RESULTS_COUNTER).first
        if not await counter.count():
            return None
        return (await counter.inner_text()).strip()

    async def _type(self, plan: Sequence[Keystroke]) -> None:
        for keystroke in plan:
            if keystroke.key == BACKSPACE:
                await self._page.keyboard.press(BACKSPACE)
            else:
                await self._page.keyboard.type(keystroke.key)
            self._wait(keystroke.pause)


def _is_results_url(url: str) -> bool:
    return urlsplit(url).path.startswith(RESULTS_PATH_PREFIX)


def _geo_id(href: str | None) -> str | None:
    if not href:
        return None
    ids = parse_qs(urlsplit(href).query).get("geoId", [])
    return ids[0] if ids else None


def _css_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _names_offer(url: str, linkedin_id: str) -> bool:
    parts = urlsplit(url)
    return linkedin_id in parse_qs(parts.query).get("currentJobId", []) or bool(
        re.search(
            rf"{re.escape(JOB_LINK_MARK)}{re.escape(linkedin_id)}(?:/|$)", parts.path
        )
    )
