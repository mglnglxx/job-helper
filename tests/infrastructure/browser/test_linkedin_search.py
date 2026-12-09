import asyncio
import re

import pytest
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from job_helper.application.ports import OfferNotOpenedError, SearchFailedError
from job_helper.domain.human_typing import BACKSPACE, Keystroke
from job_helper.domain.job_offer import Modality
from job_helper.infrastructure.browser import linkedin_search
from job_helper.infrastructure.browser.job_cards import JOB_CARD_KEY_PREFIX
from job_helper.infrastructure.browser.linkedin_search import (
    JOBS_URL,
    VERIFIED_LOCATIONS,
    LinkedInJobSearch,
    LinkedInOfferNotOpenedError,
    LinkedInSearchError,
    VerifiedLocation,
)

RESULTS_URL = "https://www.linkedin.com/jobs/search-results/"
SPAIN_GEO_ID = "105646813"
SECRET_TEXT = "texto-buscado-secreto"
NOTICE = "notice"

SEARCH_BOX = "search_box"
LOCATION_TRIGGER = "location_trigger"
LOCATION_BOX = "location_box"
ALL_FILTERS = "all_filters"
RADIO = "radio"
RADIO_LABEL = "radio_label"
SHOW_RESULTS = "show_results"
DESCRIPTION = "description"

ALL_REASONS = (
    "search_box_not_found",
    "results_not_loaded",
    "unknown_location",
    "location_filter_not_found",
    "location_mismatch",
    "date_filter_not_found",
    "offer_card_not_found",
    "offer_not_loaded",
)


class FakeLocator:
    def __init__(self, page, name, index=0):
        self._page = page
        self._name = name
        self._index = index

    @property
    def first(self):
        return self

    def nth(self, index):
        return FakeLocator(self._page, self._name, index)

    def filter(self, *, has=None, visible=None):
        if visible is not None:
            self._page.events.append(("filter_visible", self._name, visible))
            return self
        return FakeLocator(self._page, RADIO_LABEL)

    def get_by_role(self, role, *, name):
        self._page.events.append(("role", self._name, role))
        self._page.show_results_pattern = name
        return FakeLocator(self._page, SHOW_RESULTS)

    def locator(self, selector):
        assert self._name == "card"
        self._page.selectors.append(selector)
        assert selector == '[role="button"]'
        return FakeLocator(self._page, "inner")

    async def wait_for(self, *, state, timeout):
        self._page.events.append(("wait_for", self._name, state))
        if self._name in self._page.absent or self._name == "no_card":
            raise PlaywrightTimeoutError(self._name)

    async def click(self, *, timeout=None):
        if self._name in self._page.click_timeouts:
            raise PlaywrightTimeoutError(self._name)
        self._page.events.append(("click", self._name, self._index))
        self._page.click_timeout_ms[self._name] = timeout
        if self._name == "options" and self._page.confirm_geo_id:
            self._page.url = f"{RESULTS_URL}?geoId={self._page.confirm_geo_id}"

    async def is_visible(self):
        if self._name == RADIO:
            return self._page.radio_visible
        return self._page.read_state() == NOTICE

    async def is_checked(self):
        assert self._name == RADIO
        self._page.checks += 1
        return self._page.checks > self._page.checked_after

    async def count(self):
        if self._name == "options":
            return len(self._page.option_hrefs)
        if self._name == "inner":
            return self._page.inner_buttons
        if self._name == "scroll_cards":
            return 1 if self._page.scroll_cards else 0
        if self._name == "counter":
            return 0 if self._page.state is None else 1
        return 1

    async def get_attribute(self, attribute):
        if self._name == "options":
            return self._page.option_hrefs[self._index]
        if self._name == "card" and attribute == "role":
            return self._page.card_role
        if self._name == RADIO:
            return self._page.radio_id
        if self._name == LOCATION_TRIGGER and attribute == "aria-label":
            return self._page.read_trigger_label()
        raise AssertionError(attribute)

    async def inner_text(self):
        if self._name == "options":
            return self._page.option_texts[self._index]
        return f"  {self._page.state}  "

    async def bounding_box(self):
        return {"x": 10, "y": 100 * self._index, "width": 100, "height": 40}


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
    def __init__(
        self,
        *,
        absent=(),
        option_hrefs=(),
        option_texts=(),
        card_keys=(),
        card_role="button",
        inner_buttons=1,
        states=("10 resultados",),
        results_load=True,
        url_matches=True,
        confirm_geo_id=SPAIN_GEO_ID,
        trigger_labels=(None,),
        radio_visible=True,
        radio_id=None,
        checked_after=0,
        scroll_cards=True,
        click_timeouts=(),
        html="",
    ):
        self.absent = set(absent)
        self.option_hrefs = list(option_hrefs)
        self.option_texts = list(option_texts)
        self.card_keys = list(card_keys)
        self.card_role = card_role
        self.inner_buttons = inner_buttons
        self._states = list(states)
        self.results_load = results_load
        self.radio_visible = radio_visible
        self.radio_id = radio_id
        self.checked_after = checked_after
        self.checks = 0
        self.scroll_cards = scroll_cards
        self.click_timeouts = set(click_timeouts)
        self.click_timeout_ms = {}
        self.html = html
        self.state = None
        self.events = []
        self.selectors = []
        self.show_results_pattern = None
        self.url_matches = url_matches
        self.predicate = None
        self.url = RESULTS_URL
        self.confirm_geo_id = confirm_geo_id
        self._trigger_labels = list(trigger_labels)
        self.keyboard = FakeKeyboard(self)
        self.mouse = FakeMouse(self)

    def read_state(self):
        self.state = self._states.pop(0) if len(self._states) > 1 else self._states[0]
        return self.state

    def read_trigger_label(self):
        labels = self._trigger_labels
        return labels.pop(0) if len(labels) > 1 else labels[0]

    async def goto(self, url, **kwargs):
        self.events.append(("goto", url))

    def locator(self, selector):
        self.selectors.append(selector)
        names = {
            linkedin_search.SEARCH_BOX: SEARCH_BOX,
            linkedin_search.LOCATION_TRIGGER: LOCATION_TRIGGER,
            linkedin_search.LOCATION_BOX: LOCATION_BOX,
            linkedin_search.LOCATION_OPTION: "options",
            linkedin_search.ALL_FILTERS_BUTTON: ALL_FILTERS,
            linkedin_search.LAST_24_HOURS_RADIO: RADIO,
            linkedin_search.RESULTS_COUNTER: "counter",
            linkedin_search.JOB_CARD: "scroll_cards",
            linkedin_search.DESCRIPTION_BOX: DESCRIPTION,
            "aside": "aside",
        }
        if selector in names:
            return FakeLocator(self, names[selector])
        if selector.startswith('label[for="'):
            return FakeLocator(self, RADIO_LABEL)
        if selector == "label":
            return FakeLocator(self, "label")
        if selector.startswith('div[componentkey="'):
            key = selector.removeprefix('div[componentkey="').removesuffix('"]')
            return FakeLocator(self, "card" if key in self.card_keys else "no_card")
        raise AssertionError(f"unexpected selector: {selector}")

    def get_by_text(self, pattern):
        self.events.append(("by_text",))
        self.notice_pattern = pattern
        return FakeLocator(self, "notice")

    async def wait_for_url(self, predicate, *, timeout):
        self.events.append(("wait_for_url",))
        if not self.url_matches:
            raise PlaywrightTimeoutError("la URL no cambia")
        self.predicate = predicate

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


def geo_href(geo_id):
    return f"/jobs/search-results/?geoId={geo_id}&origin=JOB_SEARCH_PAGE_LOCATION_AUTOCOMPLETE"


def clicks(page):
    return [e[1] for e in page.events if e[0] == "click"]


def test_open_jobs_page_goes_only_to_the_jobs_url():
    page = FakePage()
    search, _ = build(page)

    run(search.open_jobs_page())

    assert page.events == [("goto", JOBS_URL)]
    assert JOBS_URL == "https://www.linkedin.com/jobs/"


def test_query_is_clicked_then_typed_and_enter_comes_after_the_last_key():
    page = FakePage()
    search, waits = build(page)

    run(search.type_query([Keystroke("a", 0.1), Keystroke("b", 0.2)]))
    run(search.submit_search())

    actions = [e for e in page.events if e[0] in {"click", "type", "press", "wait"}]
    assert actions[:5] == [
        ("click", SEARCH_BOX, 0),
        ("type", "a"),
        ("wait", 0.1),
        ("type", "b"),
        ("wait", 0.2),
    ]
    keys = [e for e in page.events if e[0] in {"type", "press"}]
    assert keys == [("type", "a"), ("type", "b"), ("press", "Enter")]
    assert waits[:2] == [0.1, 0.2]


def test_search_box_selector_accepts_both_search_pages():
    selector = linkedin_search.SEARCH_BOX

    assert 'componentkey="jobSearchBox"' in selector
    assert 'componentkey="semanticSearchBox"' in selector
    assert selector.count('data-testid="typeahead-input"') == 2


def test_backspace_keystroke_is_pressed_not_typed():
    page = FakePage()
    search, _ = build(page)

    run(search.type_query([Keystroke("x", 0.1), Keystroke(BACKSPACE, 0.1)]))

    actions = [e for e in page.events if e[0] in {"type", "press"}]
    assert actions == [("type", "x"), ("press", BACKSPACE)]


def test_missing_search_box_fails_with_search_box_not_found():
    page = FakePage(absent={SEARCH_BOX})
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.type_query(plan(SECRET_TEXT)))

    assert info.value.reason == "search_box_not_found"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert SECRET_TEXT not in str(info.value)
    assert not [e for e in page.events if e[0] in {"goto", "type", "press", "click"}]


def test_submit_presses_enter_and_waits_for_results_url_and_stable_counter():
    page = FakePage()
    search, _ = build(page)

    run(search.submit_search())

    assert page.events[0] == ("press", "Enter")
    assert ("wait_for_url",) in page.events
    assert page.predicate(RESULTS_URL)
    assert page.predicate(RESULTS_URL + "?keywords=x")
    assert not page.predicate(JOBS_URL)
    assert not page.predicate(JOBS_URL.rstrip("/"))


def test_submit_fails_when_results_do_not_load():
    page = FakePage(url_matches=False)
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.submit_search())

    assert info.value.reason == "results_not_loaded"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert [e for e in page.events if e[0] == "goto"] == []
    assert page.events.count(("press", "Enter")) == 1


def test_check_locations_accepts_the_five_mapped_locations():
    search, _ = build(FakePage())

    search.check_locations(
        ["Unión Europea", "España", "Polonia", "Madrid", "Madrid y alrededores"]
    )

    assert VERIFIED_LOCATIONS == {
        "Unión Europea": VerifiedLocation(
            "91000000", ("Unión Europea", "European Union")
        ),
        "España": VerifiedLocation("105646813", ("España", "Spain")),
        "Polonia": VerifiedLocation("105072130", ("Polonia", "Poland")),
        "Madrid": VerifiedLocation("100994331", ("Madrid",)),
        "Madrid y alrededores": VerifiedLocation(
            "90009790", ("Madrid y alrededores", "Greater Madrid Metropolitan Area")
        ),
    }


def test_location_options_are_only_the_suggestions_inside_the_list():
    assert linkedin_search.LOCATION_LIST == (
        '[componentkey="semanticSearchBoxLocationList"]'
    )
    assert linkedin_search.LOCATION_OPTION.startswith(linkedin_search.LOCATION_LIST)
    assert (
        'a[data-view-name="job-search-location-tyah-result"]'
        in linkedin_search.LOCATION_OPTION
    )


def test_check_locations_rejects_a_location_outside_the_map():
    page = FakePage()
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        search.check_locations(["España", SECRET_TEXT])

    assert info.value.reason == "unknown_location"
    assert SECRET_TEXT not in str(info.value)
    assert page.events == []


def test_pick_location_with_unknown_location_fails_without_touching_the_page():
    page = FakePage()
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.pick_location("Atlantis", plan("a")))

    assert info.value.reason == "unknown_location"
    assert page.events == []


def test_location_is_typed_and_the_option_with_the_map_geo_id_is_clicked():
    page = FakePage(
        option_hrefs=[
            geo_href("999"),
            geo_href(VERIFIED_LOCATIONS["España"].geo_id),
            geo_href("1"),
        ],
        option_texts=["Otra", "Texto distinto", "Otra más"],
    )
    search, _ = build(page)

    run(search.pick_location("España", [Keystroke("e", 0.1), Keystroke("s", 0.2)]))

    actions = [e for e in page.events if e[0] in {"click", "type", "press"}]
    assert actions == [
        ("click", LOCATION_TRIGGER, 0),
        ("click", LOCATION_BOX, 0),
        ("press", "ControlOrMeta+A"),
        ("press", BACKSPACE),
        ("type", "e"),
        ("type", "s"),
        ("click", "options", 1),
    ]
    assert ("goto", JOBS_URL) not in page.events


def test_location_option_is_the_first_with_an_exact_map_name():
    page = FakePage(
        option_hrefs=["/a", "/b", "/c"],
        option_texts=[
            "Spain",
            "Greater Córdoba, Spain Area",
            "Port of Spain, Trinidad and Tobago",
        ],
    )
    search, _ = build(page)

    run(search.pick_location("España", plan("e")))

    assert clicks(page) == [LOCATION_TRIGGER, LOCATION_BOX, "options"]
    assert ("click", "options", 0) in page.events


def test_location_option_names_ignore_extra_whitespace_and_never_match_partially():
    page = FakePage(
        option_hrefs=["/a", "/b", "/c"],
        option_texts=[
            "Port of Spain, Trinidad and Tobago",
            "Greater Córdoba, Spain Area",
            "  Spain \n ",
        ],
    )
    search, _ = build(page)

    run(search.pick_location("España", plan("e")))

    assert [e for e in page.events if e[0] == "click" and e[1] == "options"] == [
        ("click", "options", 2)
    ]


def test_location_option_is_the_first_whose_name_or_geo_id_matches():
    page = FakePage(
        option_hrefs=[geo_href("1"), geo_href("90009790"), geo_href("90009790")],
        option_texts=["x", "y", "Greater Madrid Metropolitan Area"],
        confirm_geo_id="90009790",
    )
    search, _ = build(page)

    run(search.pick_location("Madrid y alrededores", plan("m")))

    assert ("click", "options", 1) in page.events
    assert ("click", "options", 2) not in page.events


def test_location_already_applied_is_not_picked_again():
    page = FakePage(trigger_labels=["Location Spain"])
    search, waits = build(page)

    run(search.pick_location("España", plan("e")))

    assert clicks(page) == []
    assert not [e for e in page.events if e[0] in {"type", "press", "goto"}]
    assert waits == []


def test_location_already_applied_in_spanish_with_extra_whitespace():
    page = FakePage(trigger_labels=["Ubicación   Madrid  y alrededores "])
    search, _ = build(page)

    run(search.pick_location("Madrid y alrededores", plan("m")))

    assert clicks(page) == []


def test_location_with_a_similar_name_is_picked():
    page = FakePage(
        option_hrefs=["/a", "/b"],
        option_texts=["Port of Spain, Trinidad and Tobago", "Spain"],
        trigger_labels=["Location Port of Spain, Trinidad and Tobago"],
    )
    search, _ = build(page)

    run(search.pick_location("España", plan("e")))

    assert clicks(page) == [LOCATION_TRIGGER, LOCATION_BOX, "options"]
    assert ("click", "options", 1) in page.events


@pytest.mark.parametrize(
    "label",
    [
        None,
        "",
        "Spain",
        "Location ",
        "Location Spain, Europe",
        "Location Port of Spain",
        "Spain Location",
    ],
)
def test_trigger_label_without_exact_name_is_not_applied(label):
    page = FakePage(option_hrefs=["/a"], option_texts=["Spain"], trigger_labels=[label])
    search, _ = build(page)

    run(search.pick_location("España", plan("e")))

    assert clicks(page) == [LOCATION_TRIGGER, LOCATION_BOX, "options"]


def test_location_is_confirmed_by_the_url_geo_id():
    page = FakePage(
        option_hrefs=["/a"],
        option_texts=["Spain"],
        trigger_labels=["Location Anywhere"],
    )
    search, _ = build(page)

    run(search.pick_location("España", plan("e")))

    assert page.url == f"{RESULTS_URL}?geoId={SPAIN_GEO_ID}"
    assert [e for e in page.events if e[0] == "goto"] == []


def test_location_is_confirmed_by_the_trigger_label():
    page = FakePage(
        option_hrefs=["/a"],
        option_texts=["Spain"],
        confirm_geo_id=None,
        trigger_labels=["Location Anywhere", "Location Anywhere", "Location Spain"],
    )
    search, waits = build(page)

    run(search.pick_location("España", plan("e")))

    assert page.url == RESULTS_URL
    assert waits.count(linkedin_search.STABLE_PAUSE_SECONDS) >= 1
    assert [e for e in page.events if e[0] == "goto"] == []


def test_location_without_confirmation_fails_with_location_mismatch():
    page = FakePage(
        option_hrefs=["/a"],
        option_texts=["Spain"],
        confirm_geo_id=None,
        trigger_labels=["Location Anywhere"],
    )
    search, waits = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.pick_location("España", plan("e")))

    assert info.value.reason == "location_mismatch"
    assert "Spain" not in str(info.value)
    assert waits.count(linkedin_search.STABLE_PAUSE_SECONDS) == (
        linkedin_search.LOCATION_CONFIRM_ATTEMPTS - 1
    )
    assert [e for e in page.events if e[0] == "goto"] == []


def test_location_url_with_another_geo_id_is_not_a_confirmation():
    page = FakePage(
        option_hrefs=["/a"],
        option_texts=["Spain"],
        confirm_geo_id="90009790",
    )
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.pick_location("España", plan("e")))

    assert info.value.reason == "location_mismatch"


def test_location_without_matching_geo_id_fails_without_clicking():
    page = FakePage(
        option_hrefs=[geo_href("1"), geo_href("2"), "/jobs/search-results/?x=1"],
        option_texts=["Spain, Area", "Port of Spain", "Madrid"],
    )
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.pick_location("España", plan("e")))

    assert info.value.reason == "location_mismatch"
    assert ("click", "options", 0) not in page.events
    assert clicks(page) == [LOCATION_TRIGGER, LOCATION_BOX]


def test_location_option_with_another_geo_id_is_not_chosen():
    page = FakePage(
        option_hrefs=[geo_href("90009790"), geo_href("91000000")],
        option_texts=["Algo", "Otra cosa"],
    )
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.pick_location("España", plan("e")))

    assert info.value.reason == "location_mismatch"
    assert clicks(page) == [LOCATION_TRIGGER, LOCATION_BOX]


def test_missing_location_options_fail_with_location_mismatch():
    page = FakePage(absent={"options"})
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.pick_location("España", plan("e")))

    assert info.value.reason == "location_mismatch"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert clicks(page) == [LOCATION_TRIGGER, LOCATION_BOX]


@pytest.mark.parametrize("missing", [LOCATION_TRIGGER, LOCATION_BOX])
def test_missing_location_filter_fails_with_location_filter_not_found(missing):
    page = FakePage(absent={missing}, option_hrefs=[geo_href("105646813")])
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.pick_location("España", plan("e")))

    assert info.value.reason == "location_filter_not_found"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert not [e for e in page.events if e[0] in {"type", "goto"}]


def test_last_24_hours_filter_clicks_all_filters_radio_and_show_results():
    page = FakePage()
    search, _ = build(page)

    run(search.filter_last_24_hours())

    assert clicks(page) == [ALL_FILTERS, RADIO, SHOW_RESULTS]
    assert ("role", "aside", "link") in page.events
    assert "aside" in page.selectors
    assert not [e for e in page.events if e[0] == "goto"]


def test_hidden_radio_is_clicked_through_its_label_by_id():
    page = FakePage(radio_visible=False, radio_id="r24")
    search, _ = build(page)

    run(search.filter_last_24_hours())

    assert clicks(page) == [ALL_FILTERS, RADIO_LABEL, SHOW_RESULTS]
    assert 'label[for="r24"]' in page.selectors


def test_hidden_radio_without_id_is_clicked_through_the_label_that_contains_it():
    page = FakePage(radio_visible=False)
    search, _ = build(page)

    run(search.filter_last_24_hours())

    assert clicks(page) == [ALL_FILTERS, RADIO_LABEL, SHOW_RESULTS]
    assert "label" in page.selectors


@pytest.mark.parametrize("missing", [ALL_FILTERS, RADIO, SHOW_RESULTS])
def test_missing_date_filter_fails_with_date_filter_not_found(missing):
    page = FakePage(absent={missing})
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.filter_last_24_hours())

    assert info.value.reason == "date_filter_not_found"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert SHOW_RESULTS not in clicks(page)


def test_missing_hidden_radio_label_fails_with_date_filter_not_found():
    page = FakePage(radio_visible=False, radio_id="r24", absent={RADIO_LABEL})
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.filter_last_24_hours())

    assert info.value.reason == "date_filter_not_found"


def test_all_filters_button_is_taken_among_the_visible_ones():
    page = FakePage()
    search, _ = build(page)

    run(search.filter_last_24_hours())

    assert ("filter_visible", ALL_FILTERS, True) in page.events


def test_option_checked_late_is_waited_for_with_pauses():
    page = FakePage(checked_after=2)
    search, waits = build(page)

    run(search.filter_last_24_hours())

    assert waits[:2] == [linkedin_search.STABLE_PAUSE_SECONDS] * 2
    assert page.checks == 3
    assert clicks(page) == [ALL_FILTERS, RADIO, SHOW_RESULTS]


def test_unchecked_option_fails_after_bounded_waits():
    page = FakePage(checked_after=10**6)
    search, waits = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.filter_last_24_hours())

    assert info.value.reason == "date_filter_not_found"
    assert page.checks == linkedin_search.CHECKED_ATTEMPTS
    assert waits == [linkedin_search.STABLE_PAUSE_SECONDS] * (
        linkedin_search.CHECKED_ATTEMPTS - 1
    )
    assert SHOW_RESULTS not in clicks(page)


def test_filter_texts_in_spanish_and_english_are_matched():
    assert "Ubicación " in linkedin_search.LOCATION_TRIGGER
    assert "Location " in linkedin_search.LOCATION_TRIGGER
    assert "Últimas 24 horas" in linkedin_search.LAST_24_HOURS_RADIO
    assert "Past 24 hours" in linkedin_search.LAST_24_HOURS_RADIO
    show = linkedin_search.SHOW_RESULTS_LINK
    assert show.search("Mostrar resultados (123)")
    assert show.search("Show results (123)")
    assert show.search("show results")
    assert not show.search("Ver todos los resultados")
    notice = linkedin_search.UPDATING_NOTICE
    assert notice.search("Actualizando tu búsqueda…")
    assert notice.search("Updating your search...")


def test_waits_for_updating_notice_and_stable_counter():
    page = FakePage(states=[NOTICE, "10 resultados", "12 resultados", "12 resultados"])
    search, waits = build(page)

    run(search.filter_last_24_hours())

    assert waits == [1.0, 1.0, 1.0]
    assert page.notice_pattern is linkedin_search.UPDATING_NOTICE


def test_stable_counter_is_read_twice_before_continuing():
    page = FakePage(states=["10 resultados"])
    search, waits = build(page)

    run(search.submit_search())

    assert waits == [1.0]


def test_unstable_results_fail_with_results_not_loaded():
    states = [f"{n} resultados" for n in range(100)]
    page = FakePage(states=states)
    search, waits = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.submit_search())

    assert info.value.reason == "results_not_loaded"
    assert len(waits) == linkedin_search.STABLE_ATTEMPTS


def test_permanent_updating_notice_fails_with_results_not_loaded():
    page = FakePage(states=[NOTICE])
    search, waits = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.filter_last_24_hours())

    assert info.value.reason == "results_not_loaded"
    assert len(waits) == linkedin_search.STABLE_ATTEMPTS


def test_pause_goes_through_wait():
    page = FakePage()
    search, waits = build(page)

    run(search.pause(1.5))

    assert waits == [1.5]


def test_scroll_wheel_steps_with_pauses_between_over_the_first_card():
    page = FakePage()
    search, waits = build(page)

    run(search.scroll_results([0.4, 0.9]))

    actions = [e for e in page.events if e[0] in {"move", "wheel", "wait"}]
    assert actions == [
        ("move", 60.0, 20.0),
        ("wheel", 0, linkedin_search.SCROLL_STEP_PIXELS),
        ("wait", 0.4),
        ("wheel", 0, linkedin_search.SCROLL_STEP_PIXELS),
        ("wait", 0.9),
        ("wheel", 0, linkedin_search.SCROLL_STEP_PIXELS),
    ]
    assert waits == [0.4, 0.9]
    assert page.selectors == [linkedin_search.JOB_CARD]


def test_scroll_card_selector_matches_the_card_key_without_looking_at_role():
    assert linkedin_search.JOB_CARD == f'div[componentkey^="{JOB_CARD_KEY_PREFIX}"]'
    assert "role" not in linkedin_search.JOB_CARD


def test_scroll_without_cards_skips_mouse_move():
    page = FakePage(scroll_cards=False)
    search, _ = build(page)

    run(search.scroll_results([0.4]))

    assert [e[0] for e in page.events if e[0] in {"move", "wheel"}] == [
        "wheel",
        "wheel",
    ]


def test_no_url_with_parameters_is_ever_opened():
    page = FakePage(
        option_hrefs=[geo_href(VERIFIED_LOCATIONS["España"].geo_id)],
        option_texts=["Spain"],
        card_keys=[f"{JOB_CARD_KEY_PREFIX}1"],
    )
    search, _ = build(page)

    run(search.open_jobs_page())
    run(search.type_query(plan("a")))
    run(search.submit_search())
    run(search.pick_location("España", plan("b")))
    run(search.filter_last_24_hours())
    run(search.scroll_results([0.1]))
    run(search.open_offer("1"))

    urls = [e[1] for e in page.events if e[0] == "goto"]
    assert urls == [JOBS_URL]
    assert not re.search(r"keywords|geoId|f_TPR|[?&=]", urls[0])


def test_read_job_cards_parses_the_page_html():
    html = (
        '<div role="button" componentkey="job-card-component-ref-55">'
        '<a href="/jobs/view/55/">Rol</a><p>Firma</p><p>Lugo (Remote)</p></div>'
    )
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


def cards(*ids):
    return [f"{JOB_CARD_KEY_PREFIX}{card_id}" for card_id in ids]


def test_open_offer_clicks_the_exact_card_with_its_locator():
    page = FakePage(card_keys=cards("1234"))
    search, _ = build(page)

    run(search.open_offer("1234"))

    names = [e[0] for e in page.events]
    assert "goto" not in names
    assert names == [
        "wait_for",
        "click",
        "wait_for_url",
        "filter_visible",
        "wait_for",
    ]
    assert not {"mouse_click", "scroll_into_view"} & set(names)
    assert page.selectors[0] == f'div[componentkey="{JOB_CARD_KEY_PREFIX}1234"]'
    assert '[role="button"]' not in page.selectors
    assert ("click", "card", 0) in page.events
    assert page.click_timeout_ms["card"] == linkedin_search.BOX_TIMEOUT_MS
    assert ("wait_for", DESCRIPTION, "visible") in page.events


def test_open_offer_clicks_the_inner_role_button():
    page = FakePage(card_keys=cards("1234"), card_role=None)
    search, _ = build(page)

    run(search.open_offer("1234"))

    names = [e[0] for e in page.events]
    assert page.selectors[1] == '[role="button"]'
    assert ("click", "inner", 0) in page.events
    assert page.click_timeout_ms["inner"] == linkedin_search.BOX_TIMEOUT_MS
    assert ("click", "card", 0) not in page.events
    assert not {"mouse_click", "scroll_into_view", "goto"} & set(names)


def test_open_offer_waits_for_a_visible_description():
    page = FakePage(card_keys=cards("1234"))
    search, _ = build(page)

    run(search.open_offer("1234"))

    assert ("filter_visible", DESCRIPTION, True) in page.events
    events = page.events
    assert events.index(("filter_visible", DESCRIPTION, True)) < events.index(
        ("wait_for", DESCRIPTION, "visible")
    )


def test_open_offer_waits_for_a_url_that_names_the_offer():
    page = FakePage(card_keys=cards("1234"))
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
    page = FakePage(
        card_keys=[
            f"{JOB_CARD_KEY_PREFIX}12345",
            f"{JOB_CARD_KEY_PREFIX}1234",
            f"{JOB_CARD_KEY_PREFIX}123-extra",
            f"{JOB_CARD_KEY_PREFIX}123",
        ]
    )
    search, _ = build(page)

    run(search.open_offer("123"))

    assert page.selectors[0] == f'div[componentkey="{JOB_CARD_KEY_PREFIX}123"]'
    assert ("click", "card", 0) in page.events
    assert page.click_timeout_ms["card"] == linkedin_search.BOX_TIMEOUT_MS

    page = FakePage(card_keys=cards("12345", "1234", "4123"))
    search, _ = build(page)
    with pytest.raises(LinkedInSearchError) as info:
        run(search.open_offer("123"))
    assert info.value.reason == "offer_card_not_found"
    assert not [e for e in page.events if e[0] == "mouse_click"]


def test_missing_card_fails_with_offer_card_not_found():
    page = FakePage(card_keys=cards("1234"), absent={"card"})
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.open_offer("1234"))

    assert info.value.reason == "offer_card_not_found"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert not [e for e in page.events if e[0] in {"mouse_click", "goto"}]


def test_card_without_role_button_fails_with_offer_card_not_found():
    page = FakePage(card_keys=cards("1234"), card_role=None, inner_buttons=0)
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.open_offer("1234"))

    assert info.value.reason == "offer_card_not_found"
    assert not [e for e in page.events if e[0] in {"mouse_click", "goto"}]


@pytest.mark.parametrize(
    ("kwargs", "name"),
    [({"click_timeouts": {"card"}}, "card"), ({"click_timeouts": {"inner"}}, "inner")],
)
def test_click_timeout_fails_with_offer_card_not_found(kwargs, name):
    page = FakePage(
        card_keys=cards("1234"),
        card_role=None if name == "inner" else "button",
        **kwargs,
    )
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.open_offer("1234"))

    assert info.value.reason == "offer_card_not_found"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert "wait_for_url" not in [e[0] for e in page.events]


@pytest.mark.parametrize("failure", [{"url_matches": False}, {"absent": {DESCRIPTION}}])
def test_detail_not_visible_fails_with_offer_not_loaded(failure):
    page = FakePage(card_keys=cards("1234"), **failure)
    search, _ = build(page)

    with pytest.raises(LinkedInSearchError) as info:
        run(search.open_offer("1234"))

    assert info.value.reason == "offer_not_loaded"
    assert isinstance(info.value.__cause__, PlaywrightTimeoutError)
    assert "goto" not in [e[0] for e in page.events]


def test_linkedin_search_error_is_a_search_failed_error():
    error = LinkedInSearchError(reason="location_mismatch")

    assert isinstance(error, SearchFailedError)
    assert not isinstance(error, OfferNotOpenedError)
    assert error.reason == "location_mismatch"


@pytest.mark.parametrize("reason", ["offer_card_not_found", "offer_not_loaded"])
def test_open_offer_errors_are_port_errors(reason):
    error = LinkedInOfferNotOpenedError(reason=reason)

    assert isinstance(error, OfferNotOpenedError)
    assert isinstance(error, LinkedInSearchError)
    assert error.reason == reason
    assert error.message == LinkedInSearchError(reason=reason).message


@pytest.mark.parametrize(
    "failure",
    [
        {"absent": {"card"}},
        {"card_role": None, "inner_buttons": 0},
        {"click_timeouts": {"card"}},
        {"url_matches": False},
        {"absent": {DESCRIPTION}},
    ],
)
def test_open_offer_raises_the_port_error_in_every_failure(failure):
    page = FakePage(card_keys=cards("1234"), **failure)
    search, _ = build(page)

    with pytest.raises(OfferNotOpenedError) as info:
        run(search.open_offer("1234"))

    assert isinstance(info.value, LinkedInOfferNotOpenedError)


def test_error_message_is_fixed_per_reason_and_has_no_text_or_url():
    messages = set()
    for reason in ALL_REASONS:
        error = LinkedInSearchError(reason=reason)
        assert error.reason == reason
        assert error.message == str(error)
        assert reason in error.message
        assert "http" not in error.message
        messages.add(error.message)
    assert len(messages) == len(ALL_REASONS) == 8


def test_removed_reasons_are_not_defined():
    for reason in (
        "title_box_not_found",
        "location_box_not_found",
        "offer_link_not_found",
    ):
        with pytest.raises(KeyError):
            LinkedInSearchError(reason=reason)


def test_errors_do_not_carry_id_or_url():
    page = FakePage(card_keys=cards("98765"), absent={"card"})
    search, _ = build(page)
    with pytest.raises(LinkedInSearchError) as info:
        run(search.open_offer("98765"))
    assert "98765" not in str(info.value)
    assert "linkedin.com" not in str(info.value)
