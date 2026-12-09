import asyncio

import pytest
from playwright.async_api import async_playwright

from job_helper.domain.human_typing import Keystroke
from job_helper.infrastructure.browser import linkedin_search
from job_helper.infrastructure.browser.linkedin_search import (
    LinkedInJobSearch,
    LinkedInSearchError,
)

HIDDEN = "width:0;height:0;overflow:hidden;padding:0;border:0"
VISIBLE_BUTTON = (
    '<button componentkey="SearchResults_AllFiltersButton" '
    "onclick=\"document.getElementById('panel').hidden=false;"
    "window.clicked='visible'\">All filters</button>"
)
HIDDEN_BUTTON = (
    f'<button componentkey="SearchResults_AllFiltersButton" style="{HIDDEN}" '
    "onclick=\"window.clicked='hidden'\">All filters</button>"
)
COUNTER = '<div componentkey="searchResultsHeaderComponent">10 results</div>'
TRACK = (
    "<script>window.shown=0;window.clicked=null;"
    "document.addEventListener('click',e=>{"
    "if(e.target.closest('a'))window.shown++;});</script>"
)


def page_html(aside, buttons=VISIBLE_BUTTON, outside=""):
    return (
        f"<body>{COUNTER}{buttons}{outside}"
        f'<aside id="panel" hidden>{aside}'
        '<a href="#" onclick="return false">{SHOW}</a></aside>'
        f"{TRACK}</body>"
    )


def radios(label, checked_on_click=True):
    inner = (
        "onclick=\"this.setAttribute('aria-checked','true')\""
        if checked_on_click
        else ""
    )
    return (
        '<div role="radio" aria-label="Past month" aria-checked="false"></div>'
        '<div role="radio" aria-label="Past week" aria-checked="false"></div>'
        f'<div role="radio" aria-label="{label}" aria-checked="false" '
        f'style="width:100px;height:20px" {inner}>{label}</div>'
        f'<input type="radio" style="{HIDDEN}">'
    )


def run_filter(monkeypatch, html, show="Show results"):
    monkeypatch.setattr(linkedin_search, "BOX_TIMEOUT_MS", 300)
    html = html.replace("{SHOW}", show)

    async def scenario():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(html)
                url = page.url
                search = LinkedInJobSearch(page, wait=lambda seconds: None)
                error = None
                try:
                    await search.filter_last_24_hours()
                except LinkedInSearchError as exc:
                    error = exc
                state = await page.evaluate(
                    """() => ({
                        clicked: window.clicked,
                        shown: window.shown,
                        url: location.href,
                        aria: [...document.querySelectorAll('[role=radio]')].map(
                            e => [e.getAttribute('aria-label'),
                                  e.getAttribute('aria-checked')]),
                        checked: [...document.querySelectorAll('input[type=radio]')]
                            .map(e => e.checked),
                    })"""
                )
                return error, state, url
            finally:
                await browser.close()

    return asyncio.run(scenario())


def aria(state):
    return dict(state["aria"])


def test_visible_all_filters_button_is_clicked_not_the_hidden_one(monkeypatch):
    html = page_html(radios("Past 24 hours"), buttons=HIDDEN_BUTTON + VISIBLE_BUTTON)

    error, state, _ = run_filter(monkeypatch, html)

    assert error is None
    assert state["clicked"] == "visible"


def test_only_hidden_all_filters_button_fails_with_date_filter_not_found(monkeypatch):
    html = page_html(radios("Past 24 hours"), buttons=HIDDEN_BUTTON)

    error, state, _ = run_filter(monkeypatch, html)

    assert error.reason == "date_filter_not_found"
    assert state["clicked"] is None
    assert state["shown"] == 0


def test_role_radio_past_24_hours_is_checked(monkeypatch):
    error, state, _ = run_filter(monkeypatch, page_html(radios("Past 24 hours")))

    assert error is None
    assert aria(state) == {
        "Past month": "false",
        "Past week": "false",
        "Past 24 hours": "true",
    }
    assert state["shown"] == 1


def test_hidden_input_ultimas_24_horas_is_checked_through_its_label(monkeypatch):
    aside = (
        f'<input type="radio" id="r24" aria-label="Últimas 24 horas" style="{HIDDEN}">'
        '<label for="r24" style="display:block;width:100px;height:20px">24 h</label>'
    )

    error, state, _ = run_filter(
        monkeypatch, page_html(aside), show="Mostrar resultados"
    )

    assert error is None
    assert state["checked"] == [True]
    assert state["shown"] == 1


def test_option_that_stays_unchecked_fails_with_date_filter_not_found(monkeypatch):
    html = page_html(radios("Past 24 hours", checked_on_click=False))

    error, state, _ = run_filter(monkeypatch, html)

    assert error.reason == "date_filter_not_found"
    assert state["shown"] == 0


def test_missing_option_fails_with_date_filter_not_found(monkeypatch):
    aside = '<div role="radio" aria-label="Past week" aria-checked="false"></div>'

    error, state, _ = run_filter(monkeypatch, page_html(aside))

    assert error.reason == "date_filter_not_found"
    assert state["shown"] == 0


def test_option_outside_aside_is_ignored(monkeypatch):
    outside = (
        '<div role="radio" aria-label="Past 24 hours" aria-checked="false" '
        'style="width:100px;height:20px" '
        "onclick=\"this.setAttribute('aria-checked','true')\">x</div>"
    )

    error, state, _ = run_filter(monkeypatch, page_html("", outside=outside))

    assert error.reason == "date_filter_not_found"
    assert state["shown"] == 0


def test_page_url_does_not_change_after_the_filter(monkeypatch):
    error, state, url = run_filter(monkeypatch, page_html(radios("Past 24 hours")))

    assert error is None
    assert state["url"] == url
    assert "f_TPR" not in state["url"]


@pytest.mark.parametrize("label", ["Past week", "Past month"])
def test_inexact_labels_are_never_chosen(monkeypatch, label):
    aside = f'<div role="radio" aria-label="{label}" aria-checked="false"></div>'

    error, _, _ = run_filter(monkeypatch, page_html(aside))

    assert error.reason == "date_filter_not_found"


TEST_URL = "https://pruebas.invalid/jobs/"
SPAIN_ID = "105646813"
LOCATION_PAGE = (
    "<body>"
    f"{COUNTER}"
    '<div role="button" aria-label="Location Anywhere" '
    'style="width:100px;height:20px">Location</div>'
    '<div componentkey="LocationTypeahead_TextEditor" role="textbox" '
    'contenteditable="true" style="width:100px;height:20px"></div>'
    "{OUTSIDE}"
    '<div componentkey="semanticSearchBoxLocationList">{OPTIONS}</div>'
    "<script>window.clicks=[];"
    "document.addEventListener('click',e=>{"
    "const a=e.target.closest('a');"
    "if(!a)return;"
    "window.clicks.push(a.textContent.trim());"
    "e.preventDefault();"
    "const id=a.dataset.pushGeo;"
    "if(id)history.pushState({},'','/jobs/search-results/?geoId='+id);"
    "},true);</script></body>"
)


def option(text, href="/jobs/search-results/?origin=X", push=None):
    pushed = f' data-push-geo="{push}"' if push else ""
    return (
        f'<a data-view-name="job-search-location-tyah-result" href="{href}"{pushed} '
        f'style="display:block;width:200px;height:20px">{text}</a>'
    )


def geo_links(geo_id):
    return (
        f'<a href="/jobs/search-results/?geoId={geo_id}" '
        'style="display:block;width:100px;height:20px">Pill</a>'
        f'<a data-view-name="other" href="/jobs/search-results/?geoId={geo_id}" '
        'style="display:block;width:100px;height:20px">Logo</a>'
    )


def run_location(
    monkeypatch,
    location,
    options,
    outside="",
    with_list=True,
    trigger="Location Anywhere",
):
    monkeypatch.setattr(linkedin_search, "BOX_TIMEOUT_MS", 300)
    monkeypatch.setattr(linkedin_search, "RESULTS_TIMEOUT_MS", 300)
    html = (
        LOCATION_PAGE.replace("{OUTSIDE}", outside)
        .replace("{OPTIONS}", options)
        .replace("Location Anywhere", trigger)
    )
    if not with_list:
        html = html.replace("semanticSearchBoxLocationList", "otherList")

    async def scenario():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = await browser.new_page()
                await page.route(
                    "https://pruebas.invalid/**",
                    lambda route: route.fulfill(body=html, content_type="text/html"),
                )
                await page.goto(TEST_URL)
                search = LinkedInJobSearch(page, wait=lambda seconds: None)
                error = None
                try:
                    await search.pick_location(
                        location, [Keystroke("e", 0.0), Keystroke("s", 0.0)]
                    )
                except LinkedInSearchError as exc:
                    error = exc
                clicks = await page.evaluate("window.clicks")
                return error, clicks, page.url
            finally:
                await browser.close()

    return asyncio.run(scenario())


def test_location_picks_spain_from_the_list_not_geo_links_outside(monkeypatch):
    options = (
        option("Spain", push=SPAIN_ID)
        + option("Greater Córdoba, Spain Area")
        + option("Port of Spain, Trinidad and Tobago")
    )

    error, clicks, url = run_location(
        monkeypatch, "España", options, outside=geo_links(SPAIN_ID)
    )

    assert error is None
    assert clicks == ["Spain"]
    assert f"geoId={SPAIN_ID}" in url


def test_location_trigger_with_spain_skips_the_filter(monkeypatch):
    error, clicks, url = run_location(
        monkeypatch,
        "España",
        option("Spain", push=SPAIN_ID),
        trigger="Location Spain",
    )

    assert error is None
    assert clicks == []
    assert "geoId" not in url


def test_location_trigger_with_a_similar_name_still_opens_the_filter(monkeypatch):
    error, clicks, url = run_location(
        monkeypatch,
        "España",
        option("Spain", push=SPAIN_ID),
        trigger="Location Port of Spain, Trinidad and Tobago",
    )

    assert error is None
    assert clicks == ["Spain"]
    assert f"geoId={SPAIN_ID}" in url


def test_location_option_with_the_map_geo_id_in_href_is_clicked(monkeypatch):
    options = option("Otra cosa") + option(
        "Algo raro", href=f"/jobs/search-results/?geoId={SPAIN_ID}", push=SPAIN_ID
    )

    error, clicks, url = run_location(monkeypatch, "España", options)

    assert error is None
    assert clicks == ["Algo raro"]
    assert f"geoId={SPAIN_ID}" in url


def test_location_without_matching_suggestion_fails_without_click(monkeypatch):
    options = option("Greater Córdoba, Spain Area") + option(
        "Port of Spain", href="/jobs/search-results/?geoId=90009790"
    )

    error, clicks, _ = run_location(
        monkeypatch, "España", options, outside=geo_links(SPAIN_ID)
    )

    assert error.reason == "location_mismatch"
    assert clicks == []


def test_location_url_without_geo_id_fails_with_location_mismatch(monkeypatch):
    error, clicks, url = run_location(monkeypatch, "España", option("Spain"))

    assert error.reason == "location_mismatch"
    assert clicks == ["Spain"]
    assert "geoId" not in url


def test_missing_location_list_fails_even_with_geo_links_outside(monkeypatch):
    error, clicks, _ = run_location(
        monkeypatch,
        "España",
        option("Spain", push=SPAIN_ID),
        outside=geo_links(SPAIN_ID),
        with_list=False,
    )

    assert error.reason == "location_mismatch"
    assert clicks == []


OFFER_PAGE = (
    "<!doctype html><html><body>"
    "{CARDS}{HIDDEN}"
    '<div data-testid="{TESTID}" style="width:100px;height:20px">Descripción</div>'
    "<script>window.hits=[];"
    "document.addEventListener('click',e=>{"
    "const b=e.target.closest('[role=button]');"
    "window.hits.push(b?b.dataset.name:'outside');"
    "history.pushState({},'','/jobs/search-results/?currentJobId=4321');"
    "},true);</script></body></html>"
)
CARD_BOX = "position:relative;width:200px;height:100px"
INNER_BUTTON = (
    '<div role="button" data-name="inner" '
    'style="position:absolute;left:0;top:0;width:20px;height:20px">Rol</div>'
)


def run_open_offer(monkeypatch, cards, offer_id="4321", hidden=""):
    monkeypatch.setattr(linkedin_search, "BOX_TIMEOUT_MS", 300)
    html = (
        OFFER_PAGE.replace("{CARDS}", cards)
        .replace("{HIDDEN}", hidden)
        .replace("{TESTID}", linkedin_search.DESCRIPTION_BOX_TESTID)
    )

    async def scenario():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = await browser.new_page()
                await page.route(
                    "https://pruebas.invalid/**",
                    lambda route: route.fulfill(body=html, content_type="text/html"),
                )
                await page.goto(TEST_URL)
                search = LinkedInJobSearch(page, wait=lambda seconds: None)
                error = None
                try:
                    await search.open_offer(offer_id)
                except LinkedInSearchError as exc:
                    error = exc
                return error, await page.evaluate("window.hits"), page.url
            finally:
                await browser.close()

    return asyncio.run(scenario())


def test_open_offer_clicks_the_inner_role_button_of_a_card_without_role(monkeypatch):
    cards = (
        f'<div componentkey="job-card-component-ref-4321" style="{CARD_BOX}">'
        f"{INNER_BUTTON}</div>"
    )

    error, hits, url = run_open_offer(monkeypatch, cards)

    assert error is None
    assert hits == ["inner"]
    assert "currentJobId=4321" in url


def test_open_offer_clicks_a_card_with_role_button(monkeypatch):
    cards = (
        '<div role="button" data-name="card" '
        f'componentkey="job-card-component-ref-4321" style="{CARD_BOX}">'
        f"{INNER_BUTTON.replace('role="button" ', '')}</div>"
    )

    error, hits, url = run_open_offer(monkeypatch, cards)

    assert error is None
    assert hits == ["card"]
    assert "currentJobId=4321" in url


def test_open_offer_ignores_cards_with_a_longer_id(monkeypatch):
    cards = "".join(
        f'<div role="button" data-name="{card_id}" '
        f'componentkey="job-card-component-ref-{card_id}" style="{CARD_BOX}"></div>'
        for card_id in ("43210", "14321")
    )

    error, hits, _ = run_open_offer(monkeypatch, cards)

    assert error.reason == "offer_card_not_found"
    assert hits == []


def test_open_offer_waits_for_the_visible_description_box(monkeypatch):
    cards = (
        '<div role="button" data-name="card" '
        f'componentkey="job-card-component-ref-4321" style="{CARD_BOX}"></div>'
    )
    hidden = (
        f'<div data-testid="{linkedin_search.DESCRIPTION_BOX_TESTID}" '
        'style="display:none">Oculta</div>'
    )

    error, hits, url = run_open_offer(monkeypatch, cards, hidden=hidden)

    assert error is None
    assert hits == ["card"]
    assert "currentJobId=4321" in url
