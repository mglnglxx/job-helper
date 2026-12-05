from collections.abc import Sequence
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from job_helper.domain.emergency_stop import (
    EmergencyDetection,
    EmergencySignal,
    SignalOrigin,
)

# Marcas por ajustar cuando llegue la navegación real.
TELEMETRY_HOSTS = ("li.protechts.net", "cs.ns1p.net", "merchantpool1.linkedin.com")
TELEMETRY_GOOGLE_HOST = "www.google.com"
TELEMETRY_GOOGLE_PATH_PREFIX = "/recaptcha/enterprise/anchor"
CAPTCHA_PATH_PREFIXES = ("/checkpoint",)
CAPTCHA_URL_MARKS = ("uc=scraping",)
CAPTCHA_FRAME_MARKS = ("/checkpoint", "captcha", "arkoselabs", "uc=scraping")
CAPTCHA_TITLE_MARKS = (
    "security verification",
    "let's do a quick security check",
    "verificación de seguridad",
    "comprobación de seguridad",
)
SESSION_CLOSED_PATH_PREFIXES = (
    "/login",
    "/uas/login",
    "/authwall",
    "/checkpoint/lg/login",
)
UNUSUAL_ACTIVITY_MARKS = (
    "unusual activity",
    "account has been restricted",
    "account is restricted",
    "temporarily restricted",
    "actividad inusual",
    "cuenta ha sido restringida",
    "cuenta está restringida",
    "cuenta restringida",
)

_LINKEDIN_HOST = "linkedin.com"


def is_telemetry_frame(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in TELEMETRY_HOSTS:
        return True
    return host == TELEMETRY_GOOGLE_HOST and parts.path.lower().startswith(
        TELEMETRY_GOOGLE_PATH_PREFIX
    )


def detect_emergency_signal(
    *, url: str, title: str, visible_frame_urls: Sequence[str]
) -> EmergencyDetection | None:
    lower_url = url.lower()
    path = _linkedin_path(url)
    lower_title = title.lower()
    lower_frames = [
        frame_url.lower()
        for frame_url in visible_frame_urls
        if not is_telemetry_frame(frame_url)
    ]
    session_closed = next(
        (prefix for prefix in SESSION_CLOSED_PATH_PREFIXES if path.startswith(prefix)),
        None,
    )

    if session_closed is None:
        for prefix in CAPTCHA_PATH_PREFIXES:
            if path.startswith(prefix):
                return _captcha(prefix, SignalOrigin.URL)
    for mark in CAPTCHA_URL_MARKS:
        if mark in lower_url:
            return _captcha(mark, SignalOrigin.URL)
    for mark in CAPTCHA_TITLE_MARKS:
        if mark in lower_title:
            return _captcha(mark, SignalOrigin.TITLE)
    for frame in lower_frames:
        for mark in CAPTCHA_FRAME_MARKS:
            if mark in frame:
                return _captcha(mark, SignalOrigin.IFRAME)
    if session_closed is not None:
        return EmergencyDetection(
            EmergencySignal.SESSION_CLOSED, session_closed, SignalOrigin.URL
        )
    for mark in UNUSUAL_ACTIVITY_MARKS:
        if mark in lower_title:
            return EmergencyDetection(
                EmergencySignal.UNUSUAL_ACTIVITY, mark, SignalOrigin.TITLE
            )
    return None


async def read_emergency_signal(page: Page) -> EmergencyDetection | None:
    url = page.url
    title = await page.title()
    main_frame = page.main_frame
    visible_frame_urls = [
        frame.url
        for frame in page.frames
        if frame is not main_frame
        and not is_telemetry_frame(frame.url)
        and await _is_visible(frame)
    ]
    return detect_emergency_signal(
        url=url, title=title, visible_frame_urls=visible_frame_urls
    )


async def _is_visible(frame) -> bool:
    try:
        element = await frame.frame_element()
        return await element.is_visible()
    except PlaywrightError:
        return True


def _captcha(mark: str, origin: SignalOrigin) -> EmergencyDetection:
    return EmergencyDetection(EmergencySignal.CAPTCHA, mark, origin)


def _linkedin_path(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == _LINKEDIN_HOST or host.endswith("." + _LINKEDIN_HOST):
        return parts.path.lower()
    return ""
