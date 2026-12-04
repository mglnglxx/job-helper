import asyncio
import re

import pytest
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from job_helper.domain.human_typing import BACKSPACE, Keystroke
from job_helper.domain.job_offer import Modality
from job_helper.infrastructure.browser import linkedin_search
from job_helper.infrastructure.browser.linkedin_search import (
    JOBS_URL,
    LinkedInJobSearch,
    LinkedInSearchError,
)

RESULTS_URL = "https://www.linkedin.com/jobs/search-results/"
SECRET_TEXT = "texto-buscado-secreto"


class FakeBox:
    def __init__(self, page, kind):
        self._page = page
        self._kind = kind

    async def wait_for(self, *, state, timeout):
        self._page.events.append(("wait_for", self._kind, state))
        if self._page.boxes.get(self._kind) is None:
            raise PlaywrightTimeoutError("sin caja")

    async def click(self):
        self._page.events.append(("click", self._kind))


class FakeLocator:
    def __init__(self, page, pattern):
        self._page = page
        self._pattern = pattern

    def or_(self, other):
        return FakeAnyLocator(self._page, [self, other])

    @property
    def first(self):
        return FakeAnyLocator(self._page, [self]).first

    def kind(self):
        for kind, name in self._page.boxes.items():
            if name is not None and self._pattern.search(name):
                return kind
        return None


class FakeAnyLocator:
    def __init__(self, page, locators):
        self._page = page
        self._locators = locators

    @property
    def first(self):
        kinds = {locator.kind() for locator in self._locators} - {None}
        kind = next(iter(kinds), "missing")
        return FakeBox(self._page, kind)


class FakeLink:
    def __init__(self, page, present):
        self._page = page
        self._present = present

    @property
    def first(self):
        return self

    async def count(self):
        return 1 if self._present else 0

    async def bounding_box(self):
        return {"x": 10, "y": 20, "width": 100, "height": 40}


class FakeKeyboard:
    def __init__(self, page):
        self._page = page

    async def press(self, key):
        self._page.events.append(("press", key))

    async def type(self, text):
        self._page.events.append(("type", text))


class FakeMouse:
    def __init__(self, page):
        self._page = page

    async def move(self, x, y):
        self._page.events.append(("move", x, y))

    async def wheel(self, dx, dy):
        self._page.events.append(("wheel", dx, dy))

    async def click(self, x, y):
        self._page.events.append(("mouse_click", x, y))


class FakePage:
    def __init__(self, *, boxes=None, link=True, results_load=True, html=""):
        self.boxes = (
            {
                "title": "Search by title, skill, or company",
                "location": "City, state, or zip code",
            }
            if boxes is None
            else boxes
        )
        self.link = link
        self.results_load = results_load
        self.html = html
        self.events = []
        self.keyboard = FakeKeyboard(self)
        self.mouse = FakeMouse(self)

    async def goto(self, url, **kwargs):
        self.events.append(("goto", url))

    def get_by_role(self, role, *, name):
        self.events.append(("role", role))
        return FakeLocator(self, name)

    def locator(self, selector):
        self.events.append(("locator", selector))
        return FakeLink(self, self.link)

    async def wait_for_url(self, predicate, *, timeout):
        self.events.append(("wait_for_url",))
        if not self.results_load:
            raise PlaywrightTimeoutError("sin resultados")
        assert predicate(RESULTS_URL)
        assert not predicate(JOBS_URL)
        assert not predicate(JOBS_URL.rstrip("/"))

    async def wait_for_load_state(self, state, *, timeout):
        self.events.append(("load_state", state))

    async def content(self):
        return self.html

    def __getattr__(self, name):
        raise AssertionError(f"unexpected page access: {name}")


class OfferLink:
    def __init__(self, page, selector):
        self._page = page
        self.selector = selector

    @property
    def first(self):
        return self

    async def wait_for(self, *, state, timeout):
        self._page.events.append(("link_wait", state))
        if not self._page.link_visible:
            raise PlaywrightTimeoutError("sin enlace")

    async def scroll_into_view_if_needed(self):
        self._page.events.append(("scroll_into_view",))

    async def bounding_box(self):
        return {"x": 10, "y": 20, "width": 100, "height": 40}


class HeadingLocator:
    def __init__(self, page, pattern):
        self._page = page
        self._pattern = pattern

    @property
    def first(self):
        return self

    async def wait_for(self, *, state, timeout):
        self._page.events.append(("heading_wait", state))
        assert self._pattern.search("About the job")
        assert self._pattern.search("Acerca del empleo")
        assert not self._pattern.search("Sobre la empresa About the job")
        if not self._page.heading_visible:
            raise PlaywrightTimeoutError("sin encabezado")


class OfferPage:
    def __init__(self, *, link_visible=True, url_matches=True, heading_visible=True):
        self.link_visible = link_visible
        self.url_matches = url_matches
        self.heading_visible = heading_visible
        self.events = []
        self.selectors = []
        self.mouse = FakeMouse(self)
        self.html = ""

    async def goto(self, url, **kwargs):
        self.events.append(("goto", url))

    def locator(self, selector):
        self.selectors.append(selector)
        return OfferLink(self, selector)

    async def wait_for_url(self, predicate, *, timeout):
        self.events.append(("wait_for_url",))
        if not self.url_matches:
            raise PlaywrightTimeoutError("la URL no cambia")
        self.predicate = predicate

    def get_by_text(self, pattern):
        self.events.append(("by_text",))
        return HeadingLocator(self, pattern)

    async def content(self):
        return self.html

    def __getattr__(self, name):
        raise AssertionError(f"unexpected page access: {name}")


def build(page):
    waits = []

    def wait(seconds):
        page.events.append(("wait", seconds))
        waits.append(seconds)

    return LinkedInJobSearch(page, wait=wait), waits


def run(coro):
    return asyncio.run(coro)


def plan(text, pause=0.1):
    return [Keystroke(char, pause) for char in text]


def test_open_jobs_page_goes_only_to_the_jobs_url():
    page = FakePage()
    search, _ = build(page)

    run(search.open_jobs_page())

    assert page.events == [("goto", JOBS_URL)]
    assert JOBS_URL == "https://www.linkedin.com/jobs/"


def test_title_is_clicked_then_typed_with_waits_between_keys():
    page = FakePage()
    search, waits = build(page)

    run(search.type_title([Keystroke("a", 0.1), Keystroke("b", 0.2)]))

    actions = [e for e in page.events if e[0] in {"click", "type", "press", "wait"}]
    assert actions == [
        ("click", "title"),
        ("type", "a"),
        ("wait", 0.1),
        ("type", "b"),
        ("wait", 0.2),
    ]
    assert waits == [0.1, 0.2]


def test_boxes_are_found_by_role_combobox_or_searchbox():
    page = FakePage()
    search, _ = build(page)

    run(search.type_title(plan("a")))

    roles = [e[1] for e in page.events if e[0] == "role"]
    assert sorted(roles) == ["combobox", "searchbox"]


def test_location_is_cleared_before_typing():
    page = FakePage()
    search, _ = build(page)

    run(search.type_location([Keystroke("m", 0.1)]))

    actions = [e for e in page.events if e[0] in {"click", "type", "press"}]
    assert actions == [
        ("click", "location"),
        ("press", "ControlOrMeta+A"),
        ("press", BACKSPACE),
        ("type", "m"),
    ]


def test_backspace_keystroke_is_pressed_not_typed():
    page = FakePage()
    search, _ = build(page)

    run(search.type_title([Keystroke("x", 0.1), Keystroke(BACKSPACE, 0.1)]))

    actions = [e for e in page.events if e[0] in {"type", "press"}]
    assert actions == [("type", "x"), ("press", BACKSPACE)]


@pytest.mark.parametrize(
    ("title_name", "location_name"),
    [
        ("Search by title, skill, or company", "City, state, or zip code"),
        ("Cargo, aptitud o empresa", "Ciudad, provincia o código postal"),
        ("Buscar empleos", "Ubicación"),
    ],
)
def test_box_names_in_english_and_spanish_are_matched(title_name, location_name):
    page = FakePage(boxes={"title": title_name, "location": location_name})
    search, _ = build(page)

    run(search.type_title(plan("a")))
    run(search.type_location(plan("b")))

    assert ("click", "title") in page.events
    assert ("click", "location") in page.events


def test_missing_title_box_fails_without_typing_or_navigating():
    page = FakePage(boxes={"location": "City"})
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.type_title(plan("a")))

    assert info.value.reason == "title_box_not_found"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert not [e for e in page.events if e[0] in {"goto", "type", "press", "click"}]


def test_missing_location_box_fails_without_typing_or_navigating():
    page = FakePage(boxes={"title": "Search by title"})
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.type_location(plan("a")))

    assert info.value.reason == "location_box_not_found"
    assert not [e for e in page.events if e[0] in {"goto", "type", "press", "click"}]


def test_error_message_is_fixed_per_reason_and_has_no_text_or_url():
    messages = set()
    for reason in (
        "title_box_not_found",
        "location_box_not_found",
        "results_not_loaded",
        "offer_link_not_found",
        "offer_not_loaded",
    ):
        error = LinkedInSearchError(reason=reason)
        assert error.reason == reason
        assert error.message == str(error)
        assert reason in error.message
        assert "http" not in error.message
        messages.add(error.message)
    assert len(messages) == 5


def test_missing_box_error_does_not_carry_typed_text():
    page = FakePage(boxes={})
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.type_title(plan(SECRET_TEXT)))

    assert SECRET_TEXT not in str(info.value)
    assert "linkedin.com" not in str(info.value)


def test_submit_presses_enter_and_waits_for_results():
    page = FakePage()
    search, _ = build(page)

    run(search.submit_search())

    assert page.events[0] == ("press", "Enter")
    assert ("wait_for_url",) in page.events
    assert ("load_state", "domcontentloaded") in page.events


def test_submit_fails_when_results_do_not_load():
    page = FakePage(results_load=False)
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.submit_search())

    assert info.value.reason == "results_not_loaded"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert [e for e in page.events if e[0] == "goto"] == []
    assert page.events.count(("press", "Enter")) == 1


def test_enter_comes_after_the_last_key():
    page = FakePage()
    search, _ = build(page)

    run(search.type_title(plan("ab")))
    run(search.type_location(plan("c")))
    run(search.submit_search())

    keys = [e for e in page.events if e[0] in {"type", "press"}]
    assert keys[-1] == ("press", "Enter")
    assert keys.index(("type", "c")) < keys.index(("press", "Enter"))


def test_pause_goes_through_wait():
    page = FakePage()
    search, waits = build(page)

    run(search.pause(1.5))

    assert waits == [1.5]


def test_scroll_wheel_steps_with_pauses_between():
    page = FakePage()
    search, waits = build(page)

    run(search.scroll_results([0.4, 0.9]))

    actions = [e for e in page.events if e[0] in {"move", "wheel", "wait"}]
    assert actions == [
        ("move", 60.0, 40.0),
        ("wheel", 0, linkedin_search.SCROLL_STEP_PIXELS),
        ("wait", 0.4),
        ("wheel", 0, linkedin_search.SCROLL_STEP_PIXELS),
        ("wait", 0.9),
        ("wheel", 0, linkedin_search.SCROLL_STEP_PIXELS),
    ]
    assert waits == [0.4, 0.9]


def test_scroll_without_cards_skips_mouse_move():
    page = FakePage(link=False)
    search, _ = build(page)

    run(search.scroll_results([0.4]))

    assert [e[0] for e in page.events if e[0] in {"move", "wheel"}] == [
        "wheel",
        "wheel",
    ]


def test_no_url_with_parameters_is_ever_opened():
    page = FakePage()
    search, _ = build(page)

    run(search.open_jobs_page())
    run(search.type_title(plan("a")))
    run(search.type_location(plan("b")))
    run(search.submit_search())
    run(search.scroll_results([0.1]))

    urls = [e[1] for e in page.events if e[0] == "goto"]
    assert urls == [JOBS_URL]
    assert not re.search(r"[?&=]", urls[0])


def test_read_job_cards_parses_the_page_html():
    html = '<ul><li><a href="/jobs/view/55/">Rol</a><p>Firma</p><p>Lugo (Remote)</p></li></ul>'
    page = FakePage(html=html)
    search, _ = build(page)

    (offer,) = run(search.read_job_cards())

    assert offer.linkedin_id == "55"
    assert offer.location == "Lugo"
    assert offer.modality is Modality.REMOTE


def test_read_job_cards_without_results_is_empty():
    page = FakePage(html="<html><body><p>Sin resultados</p></body></html>")
    search, _ = build(page)

    assert run(search.read_job_cards()) == ()


def test_read_signal_delegates_to_emergency_signal_reader(monkeypatch):
    sentinel = object()
    seen = []

    async def fake_read(page):
        seen.append(page)
        return sentinel

    monkeypatch.setattr(linkedin_search, "read_emergency_signal", fake_read)
    page = FakePage()
    search, _ = build(page)

    assert run(search.read_signal()) is sentinel
    assert seen == [page]


def selector_matches(selector, href):
    for part in selector.split(", "):
        match = re.fullmatch(r'a\[href(\*|\$)="(.*)"\]', part)
        assert match
        operator, value = match.groups()
        if (operator == "*" and value in href) or (
            operator == "$" and href.endswith(value)
        ):
            return True
    return False


def test_open_offer_clicks_the_card_link_without_goto():
    page = OfferPage()
    search, _ = build(page)

    run(search.open_offer("1234"))

    names = [e[0] for e in page.events]
    assert "goto" not in names
    assert names == [
        "link_wait",
        "scroll_into_view",
        "mouse_click",
        "wait_for_url",
        "by_text",
        "heading_wait",
    ]
    assert ("mouse_click", 60.0, 40.0) in page.events
    assert ("link_wait", "visible") in page.events
    assert ("heading_wait", "visible") in page.events


def test_open_offer_waits_for_a_url_that_names_the_offer():
    page = OfferPage()
    search, _ = build(page)

    run(search.open_offer("1234"))

    assert page.predicate(
        "https://www.linkedin.com/jobs/search-results/?currentJobId=1234&x=1"
    )
    assert page.predicate("https://www.linkedin.com/jobs/view/1234/")
    assert page.predicate("https://www.linkedin.com/jobs/view/1234")
    assert not page.predicate(
        "https://www.linkedin.com/jobs/search-results/?currentJobId=12345"
    )
    assert not page.predicate("https://www.linkedin.com/jobs/view/12345/")
    assert not page.predicate(
        "https://www.linkedin.com/jobs/search-results/?currentJobId=999"
    )


def test_open_offer_matches_the_exact_id():
    page = OfferPage()
    search, _ = build(page)

    run(search.open_offer("123"))

    (selector,) = page.selectors
    assert selector_matches(selector, "/jobs/view/123/?trackingId=a")
    assert selector_matches(selector, "/jobs/view/123?refId=a")
    assert selector_matches(selector, "/jobs/view/123#top")
    assert selector_matches(selector, "https://www.linkedin.com/jobs/view/123")
    assert not selector_matches(selector, "/jobs/view/1234/")
    assert not selector_matches(selector, "/jobs/view/12/")
    assert not selector_matches(selector, "/jobs/view/4123")


def test_open_offer_errors_carry_reason_and_cause():
    no_link = OfferPage(link_visible=False)
    search, _ = build(no_link)
    with pytest.raises(LinkedInSearchError) as info:
        run(search.open_offer("1234"))
    assert info.value.reason == "offer_link_not_found"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert not [e for e in no_link.events if e[0] in {"mouse_click", "goto"}]

    for page in (OfferPage(url_matches=False), OfferPage(heading_visible=False)):
        search, _ = build(page)
        with pytest.raises(LinkedInSearchError) as info:
            run(search.open_offer("1234"))
        assert info.value.reason == "offer_not_loaded"
        assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
        assert "goto" not in [e[0] for e in page.events]


def test_open_offer_errors_do_not_carry_id_or_url():
    for page in (OfferPage(link_visible=False), OfferPage(url_matches=False)):
        search, _ = build(page)
        with pytest.raises(LinkedInSearchError) as info:
            run(search.open_offer("98765"))
        assert "98765" not in str(info.value)
        assert "linkedin.com" not in str(info.value)


def test_read_offer_detail_parses_page_content():
    page = OfferPage()
    page.html = (
        "<section><h2>About the job</h2><p>Texto de prueba</p></section>"
        "<section><h2>Meet the hiring team</h2><div><span>Eva Inventada</span></div>"
        "</section>"
    )
    search, _ = build(page)

    detail = run(search.read_offer_detail())

    assert detail.description == "Texto de prueba"
    assert detail.hiring_contact == "Eva Inventada"
