import asyncio

import pytest

from job_helper.domain.emergency_stop import EmergencySignal
from job_helper.infrastructure.browser.emergency_signals import (
    detect_emergency_signal,
    read_emergency_signal,
)

FEED = "https://www.linkedin.com/feed/"


def detect(*, url=FEED, title="Feed | LinkedIn", text="Ofertas", frame_urls=()):
    return detect_emergency_signal(
        url=url, title=title, text=text, frame_urls=list(frame_urls)
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"url": "https://www.linkedin.com/checkpoint/challenge/abc"},
        {"frame_urls": ["https://client-api.arkoselabs.com/fc/gc/"]},
        {"frame_urls": ["https://www.linkedin.com/CAPTCHA/frame"]},
        {"title": "Security Verification | LinkedIn"},
        {"title": "Verificación de seguridad | LinkedIn"},
    ],
)
def test_captcha_page_is_detected(kwargs):
    assert detect(**kwargs) is EmergencySignal.CAPTCHA


@pytest.mark.parametrize(
    "kwargs",
    [
        {"text": "We detected unusual activity on your account"},
        {"text": "Hemos detectado actividad inusual en tu cuenta"},
        {"title": "Your account has been restricted"},
        {"text": "Tu cuenta restringida temporalmente"},
        {"url": "https://www.linkedin.com/checkpoint/other/xyz"},
    ],
)
def test_unusual_activity_page_is_detected(kwargs):
    assert detect(**kwargs) is EmergencySignal.UNUSUAL_ACTIVITY


@pytest.mark.parametrize(
    "path",
    ["/login", "/uas/login", "/authwall", "/checkpoint/lg/login-submit"],
)
def test_logged_out_page_is_detected(path):
    assert (
        detect(url=f"https://www.linkedin.com{path}") is EmergencySignal.SESSION_CLOSED
    )


def test_normal_pages_have_no_signal():
    assert detect() is None
    assert detect(url="https://www.linkedin.com/jobs/view/123/") is None
    assert detect(frame_urls=["https://www.linkedin.com/embed"]) is None


def test_signal_priority():
    login_with_unusual_text = detect(
        url="https://www.linkedin.com/login", text="unusual activity"
    )
    assert login_with_unusual_text is EmergencySignal.SESSION_CLOSED
    captcha_over_login = detect(
        url="https://www.linkedin.com/login",
        frame_urls=["https://x.arkoselabs.com/"],
    )
    assert captcha_over_login is EmergencySignal.CAPTCHA
    captcha_over_unusual = detect(
        title="Security verification", text="unusual activity"
    )
    assert captcha_over_unusual is EmergencySignal.CAPTCHA


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/login",
        "https://example.com/checkpoint/challenge",
        "https://notlinkedin.com/authwall",
        "https://linkedin.com.evil.test/checkpoint/x",
        "not a url",
        "",
    ],
)
def test_route_rules_ignore_non_linkedin_hosts(url):
    assert detect(url=url) is None


@pytest.mark.parametrize(
    "url", ["https://linkedin.com/login", "https://es.linkedin.com/login"]
)
def test_route_rules_accept_linkedin_hosts(url):
    assert detect(url=url) is EmergencySignal.SESSION_CLOSED


def test_text_marks_apply_on_any_host():
    assert (
        detect(url="https://example.com/", text="Unusual Activity")
        is EmergencySignal.UNUSUAL_ACTIVITY
    )


class FakeFrame:
    def __init__(self, url):
        self.url = url


class FakePage:
    def __init__(self, *, url, title, text, frames, fail_on=None):
        self._url = url
        self._title = title
        self._text = text
        self._frames = frames
        self._fail_on = fail_on
        self.calls = []

    @property
    def url(self):
        self.calls.append("url")
        return self._url

    @property
    def frames(self):
        self.calls.append("frames")
        return self._frames

    async def title(self):
        self.calls.append("title")
        if self._fail_on == "title":
            raise RuntimeError("title failed")
        return self._title

    async def inner_text(self, selector):
        self.calls.append(("inner_text", selector))
        if self._fail_on == "inner_text":
            raise RuntimeError("text failed")
        return self._text

    def __getattr__(self, name):
        raise AssertionError(f"unexpected page access: {name}")


def make_page(**overrides):
    values = {
        "url": "https://www.linkedin.com/login",
        "title": "Sign in",
        "text": "Sign in",
        "frames": [FakeFrame("https://www.linkedin.com/login")],
    }
    values.update(overrides)
    return FakePage(**values)


def test_read_emergency_signal_only_reads_the_page():
    page = make_page()

    signal = asyncio.run(read_emergency_signal(page))

    assert signal is EmergencySignal.SESSION_CLOSED
    assert sorted(map(str, page.calls)) == sorted(
        map(str, ["url", "title", ("inner_text", "body"), "frames"])
    )


def test_read_emergency_signal_uses_frame_urls():
    page = make_page(
        url=FEED,
        title="Feed",
        text="Ofertas",
        frames=[FakeFrame("https://x.arkoselabs.com/")],
    )

    assert asyncio.run(read_emergency_signal(page)) is EmergencySignal.CAPTCHA


def test_read_emergency_signal_normal_page_is_none():
    page = make_page(url=FEED, title="Feed", text="Ofertas", frames=[])

    assert asyncio.run(read_emergency_signal(page)) is None


@pytest.mark.parametrize("fail_on", ["title", "inner_text"])
def test_read_failure_propagates(fail_on):
    page = make_page(fail_on=fail_on)

    with pytest.raises(RuntimeError, match="failed"):
        asyncio.run(read_emergency_signal(page))
