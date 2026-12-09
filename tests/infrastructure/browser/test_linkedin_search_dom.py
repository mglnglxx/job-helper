import asyncio

import pytest
from playwright.async_api import async_playwright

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
