import asyncio

import pytest
from playwright.async_api import Error as PlaywrightError

from job_helper.domain.emergency_stop import (
    EmergencyDetection,
    EmergencySignal,
    SignalOrigin,
)
from job_helper.infrastructure.browser import emergency_signals
from job_helper.infrastructure.browser.emergency_signals import (
    CAPTCHA_FRAME_MARKS,
    CAPTCHA_PATH_PREFIXES,
    CAPTCHA_TITLE_MARKS,
    CAPTCHA_URL_MARKS,
    SESSION_CLOSED_PATH_PREFIXES,
    UNUSUAL_ACTIVITY_MARKS,
    detect_emergency_signal,
    is_telemetry_frame,
    read_emergency_signal,
)

FEED = "https://www.linkedin.com/feed/"

TELEMETRY_URLS = [
    "https://li.protechts.net/index.html?uc=scraping",
    "https://cs.ns1p.net/pub/frame.html",
    "https://merchantpool1.linkedin.com/frame?captcha=1",
    "https://www.google.com/recaptcha/enterprise/anchor?size=invisible",
    "https://LI.Protechts.NET/x?size=invisible",
]


def detect(*, url=FEED, title="Feed | LinkedIn", frames=()):
    return detect_emergency_signal(
        url=url, title=title, visible_frame_urls=list(frames)
    )


def found(signal, mark, origin):
    return EmergencyDetection(signal, mark, origin)


@pytest.mark.parametrize("frame", TELEMETRY_URLS)
def test_telemetry_frames_never_signal(frame):
    assert detect(frames=[frame]) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://li.protechts.net/x",
        "https://cs.ns1p.net/x",
        "https://merchantpool1.linkedin.com/x",
        "https://www.google.com/recaptcha/enterprise/anchor?k=1",
    ],
)
def test_is_telemetry_frame_true(url):
    assert is_telemetry_frame(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.test/li.protechts.net/x",
        "https://evil.test/?u=https://cs.ns1p.net/",
        "https://li.protechts.net.evil.test/x",
        "https://www.google.com/recaptcha/api2/anchor?captcha=1",
        "https://www.linkedin.com/checkpoint/challenge",
        "",
        "about:blank",
    ],
)
def test_telemetry_matches_host_not_text(url):
    assert not is_telemetry_frame(url)


def test_telemetry_lookalike_frame_with_captcha_still_signals():
    frame = "https://www.google.com/recaptcha/api2/anchor?captcha=1"

    assert detect(frames=[frame]) == found(
        EmergencySignal.CAPTCHA, "captcha", SignalOrigin.IFRAME
    )
    assert detect(frames=["https://evil.test/cs.ns1p.net/captcha"]) == found(
        EmergencySignal.CAPTCHA, "captcha", SignalOrigin.IFRAME
    )


def test_checkpoint_path_is_captcha_from_url():
    result = detect(url="https://www.linkedin.com/checkpoint/challenge/abc")

    assert result == found(EmergencySignal.CAPTCHA, "/checkpoint", SignalOrigin.URL)


def test_checkpoint_login_is_session_closed_and_other_checkpoints_are_captcha():
    login = detect(url="https://www.linkedin.com/checkpoint/lg/login")
    assert login == found(
        EmergencySignal.SESSION_CLOSED, "/checkpoint/lg/login", SignalOrigin.URL
    )
    for path in ("/checkpoint/other/xyz", "/checkpoint/", "/checkpoint"):
        result = detect(url=f"https://www.linkedin.com{path}")
        assert result == found(EmergencySignal.CAPTCHA, "/checkpoint", SignalOrigin.URL)


def test_uc_scraping_in_page_url_is_captcha():
    result = detect(url="https://www.linkedin.com/jobs/search/?UC=Scraping&a=1")

    assert result == found(EmergencySignal.CAPTCHA, "uc=scraping", SignalOrigin.URL)


def test_uc_scraping_in_page_url_applies_on_any_host():
    result = detect(url="https://example.com/?uc=scraping")

    assert result == found(EmergencySignal.CAPTCHA, "uc=scraping", SignalOrigin.URL)


@pytest.mark.parametrize(
    "title",
    [
        "Security Verification | LinkedIn",
        "Verificación de seguridad | LinkedIn",
    ],
)
def test_captcha_title_mark_is_captcha_from_title(title):
    result = detect(title=title)

    assert result.signal is EmergencySignal.CAPTCHA
    assert result.origin is SignalOrigin.TITLE
    assert result.mark in CAPTCHA_TITLE_MARKS


@pytest.mark.parametrize(
    ("frame", "mark"),
    [
        ("https://client-api.arkoselabs.com/fc/gc/", "arkoselabs"),
        ("https://www.linkedin.com/CAPTCHA/frame", "captcha"),
        ("https://www.linkedin.com/checkpoint/frame", "/checkpoint"),
        ("https://www.linkedin.com/frame?uc=scraping", "uc=scraping"),
    ],
)
def test_visible_challenge_frame_is_captcha_from_iframe(frame, mark):
    assert detect(frames=[frame]) == found(
        EmergencySignal.CAPTCHA, mark, SignalOrigin.IFRAME
    )


@pytest.mark.parametrize(
    "title",
    [
        "Your account has been restricted",
        "We detected unusual activity",
        "Actividad inusual | LinkedIn",
    ],
)
def test_unusual_activity_from_title(title):
    result = detect(title=title)

    assert result.signal is EmergencySignal.UNUSUAL_ACTIVITY
    assert result.origin is SignalOrigin.TITLE
    assert result.mark in UNUSUAL_ACTIVITY_MARKS


@pytest.mark.parametrize(
    "path", ["/login", "/uas/login", "/authwall", "/checkpoint/lg/login-submit"]
)
def test_unusual_activity_from_title_and_session_closed_from_url(path):
    result = detect(url=f"https://www.linkedin.com{path}")

    assert result.signal is EmergencySignal.SESSION_CLOSED
    assert result.origin is SignalOrigin.URL
    assert result.mark in SESSION_CLOSED_PATH_PREFIXES
    assert path.startswith(result.mark)


def test_normal_pages_have_no_signal():
    assert detect() is None
    assert detect(url="https://www.linkedin.com/jobs/view/123/") is None
    assert detect(frames=["https://www.linkedin.com/embed"]) is None


@pytest.mark.parametrize("frame", ["", "about:blank"])
def test_frames_without_url_have_no_signal(frame):
    assert detect(frames=[frame]) is None


def test_signal_priority():
    login_with_title_mark = detect(
        url="https://www.linkedin.com/login", title="Unusual activity"
    )
    assert login_with_title_mark.signal is EmergencySignal.SESSION_CLOSED
    assert login_with_title_mark.mark == "/login"

    captcha_over_login = detect(
        url="https://www.linkedin.com/login",
        frames=["https://x.arkoselabs.com/"],
    )
    assert captcha_over_login == found(
        EmergencySignal.CAPTCHA, "arkoselabs", SignalOrigin.IFRAME
    )

    captcha_title_over_unusual = detect(title="Security verification unusual activity")
    assert captcha_title_over_unusual.signal is EmergencySignal.CAPTCHA
    assert captcha_title_over_unusual.origin is SignalOrigin.TITLE

    path_over_uc = detect(url="https://www.linkedin.com/checkpoint/x?uc=scraping")
    assert path_over_uc.mark == "/checkpoint"

    uc_over_title = detect(
        url="https://www.linkedin.com/feed/?uc=scraping",
        title="Security verification",
    )
    assert uc_over_title.origin is SignalOrigin.URL
    assert uc_over_title.mark == "uc=scraping"

    title_over_frame = detect(
        title="Security verification", frames=["https://x.arkoselabs.com/"]
    )
    assert title_over_frame.origin is SignalOrigin.TITLE

    first_frame = detect(frames=["https://a.test/arkoselabs", "https://b.test/captcha"])
    assert first_frame.mark == "arkoselabs"

    frame_marks_in_order = detect(
        frames=["https://a.test/captcha/arkoselabs/checkpoint"]
    )
    assert frame_marks_in_order.mark == "/checkpoint"

    frame_over_session_closed = detect(
        url="https://www.linkedin.com/authwall", frames=["https://a.test/captcha"]
    )
    assert frame_over_session_closed.signal is EmergencySignal.CAPTCHA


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
    assert detect(url=url).signal is EmergencySignal.SESSION_CLOSED


def test_title_marks_apply_on_any_host():
    result = detect(url="https://example.com/", title="Unusual Activity")

    assert result.signal is EmergencySignal.UNUSUAL_ACTIVITY


class FakeElement:
    def __init__(self, visible=True, fail=False, log=None, name=""):
        self._visible = visible
        self._fail = fail
        self._log = log
        self._name = name

    async def is_visible(self):
        if self._log is not None:
            self._log.append(("is_visible", self._name))
        if self._fail:
            raise PlaywrightError("detached")
        return self._visible


class FakeFrame:
    def __init__(self, url, *, visible=True, fail=False, log=None):
        self.url = url
        self._element = FakeElement(visible, fail, log, url)
        self._log = log

    async def frame_element(self):
        if self._log is not None:
            self._log.append(("frame_element", self.url))
        return self._element


class FakePage:
    def __init__(self, *, url, title, frames, main_frame=None, fail_on=None):
        self._url = url
        self._title = title
        self._frames = frames
        self.main_frame = main_frame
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

    def __getattr__(self, name):
        raise AssertionError(f"unexpected page access: {name}")


def make_page(**overrides):
    main = FakeFrame("https://www.linkedin.com/login")
    values = {
        "url": FEED,
        "title": "Feed",
        "frames": [main],
        "main_frame": main,
    }
    values.update(overrides)
    return FakePage(**values)


def read(page):
    return asyncio.run(read_emergency_signal(page))


def test_read_emergency_signal_only_reads_the_page():
    main = FakeFrame("https://www.linkedin.com/login")
    page = make_page(
        url="https://www.linkedin.com/login",
        title="Sign in",
        frames=[main],
        main_frame=main,
    )

    result = read(page)

    assert result == found(EmergencySignal.SESSION_CLOSED, "/login", SignalOrigin.URL)
    assert sorted(page.calls) == ["frames", "title", "url"]


def test_page_text_is_not_read_nor_signals():
    page = make_page(title="Oferta | LinkedIn")
    page.inner_text = None  # un acceso a inner_text lanzaria TypeError

    assert read(page) is None
    assert "inner_text" not in page.calls


def test_main_frame_does_not_count_as_a_frame():
    main = FakeFrame("https://www.linkedin.com/captcha/main")
    page = make_page(frames=[main], main_frame=main)

    assert read(page) is None


def test_visible_challenge_frame_is_read():
    main = FakeFrame(FEED)
    challenge = FakeFrame("https://x.arkoselabs.com/")
    page = make_page(frames=[main, challenge], main_frame=main)

    assert read(page) == found(
        EmergencySignal.CAPTCHA, "arkoselabs", SignalOrigin.IFRAME
    )


def test_hidden_challenge_frame_has_no_signal():
    main = FakeFrame(FEED)
    hidden = FakeFrame("https://x.arkoselabs.com/captcha", visible=False)
    page = make_page(frames=[main, hidden], main_frame=main)

    assert read(page) is None


def test_read_emergency_signal_skips_telemetry_before_visibility():
    log = []
    main = FakeFrame(FEED)
    frames = [main] + [FakeFrame(url, log=log) for url in TELEMETRY_URLS]
    page = make_page(frames=frames, main_frame=main)

    assert read(page) is None
    assert log == []


def test_unreadable_visibility_counts_as_visible():
    main = FakeFrame(FEED)
    broken = FakeFrame("https://x.test/captcha", fail=True)
    page = make_page(frames=[main, broken], main_frame=main)

    assert read(page) == found(EmergencySignal.CAPTCHA, "captcha", SignalOrigin.IFRAME)


def test_read_emergency_signal_normal_page_is_none():
    main = FakeFrame(FEED)
    page = make_page(
        frames=[main, FakeFrame("https://www.linkedin.com/embed")], main_frame=main
    )

    assert read(page) is None


def test_read_failure_propagates():
    page = make_page(fail_on="title")

    with pytest.raises(RuntimeError, match="failed"):
        read(page)


def test_reported_mark_is_a_declared_constant():
    declared = {
        *CAPTCHA_PATH_PREFIXES,
        *CAPTCHA_URL_MARKS,
        *CAPTCHA_TITLE_MARKS,
        *CAPTCHA_FRAME_MARKS,
        *SESSION_CLOSED_PATH_PREFIXES,
        *UNUSUAL_ACTIVITY_MARKS,
    }
    urls = [
        "https://www.linkedin.com/checkpoint/challenge/abc?token=SECRETO",
        "https://www.linkedin.com/login?session=SECRETO",
        "https://www.linkedin.com/feed/?uc=scraping&session=SECRETO",
        FEED,
    ]
    frames = [
        [],
        ["https://x.arkoselabs.com/fc?session=SECRETO"],
        ["https://www.linkedin.com/frame?uc=scraping&s=SECRETO"],
    ]
    titles = ["Feed", "Security Verification", "Unusual activity"]
    for url in urls:
        for title in titles:
            for visible in frames:
                result = detect(url=url, title=title, frames=visible)
                if result is not None:
                    assert result.mark in declared
                    assert "SECRETO" not in result.mark
                    assert "://" not in result.mark


def test_module_has_no_unusual_activity_path_prefixes():
    assert not hasattr(emergency_signals, "UNUSUAL_ACTIVITY_PATH_PREFIXES")
