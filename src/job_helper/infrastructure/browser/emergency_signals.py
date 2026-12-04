from collections.abc import Sequence
from urllib.parse import urlsplit

from playwright.async_api import Page

from job_helper.domain.emergency_stop import EmergencySignal

# Marcas por ajustar cuando llegue la navegación real.
CAPTCHA_PATH_PREFIXES = ("/checkpoint/challenge",)
CAPTCHA_FRAME_MARKS = ("captcha", "arkoselabs")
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
UNUSUAL_ACTIVITY_PATH_PREFIXES = ("/checkpoint/",)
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


def detect_emergency_signal(
    *, url: str, title: str, text: str, frame_urls: Sequence[str]
) -> EmergencySignal | None:
    path = _linkedin_path(url)
    lower_title = title.lower()
    lower_text = text.lower()
    lower_frames = [frame_url.lower() for frame_url in frame_urls]

    if (
        path.startswith(CAPTCHA_PATH_PREFIXES)
        or any(mark in frame for frame in lower_frames for mark in CAPTCHA_FRAME_MARKS)
        or any(mark in lower_title for mark in CAPTCHA_TITLE_MARKS)
    ):
        return EmergencySignal.CAPTCHA
    if path.startswith(SESSION_CLOSED_PATH_PREFIXES):
        return EmergencySignal.SESSION_CLOSED
    if (
        path.startswith(UNUSUAL_ACTIVITY_PATH_PREFIXES)
        or any(mark in lower_title for mark in UNUSUAL_ACTIVITY_MARKS)
        or any(mark in lower_text for mark in UNUSUAL_ACTIVITY_MARKS)
    ):
        return EmergencySignal.UNUSUAL_ACTIVITY
    return None


async def read_emergency_signal(page: Page) -> EmergencySignal | None:
    url = page.url
    title = await page.title()
    text = await page.inner_text("body")
    frame_urls = [frame.url for frame in page.frames]
    return detect_emergency_signal(
        url=url, title=title, text=text, frame_urls=frame_urls
    )


def _linkedin_path(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == _LINKEDIN_HOST or host.endswith("." + _LINKEDIN_HOST):
        return parts.path.lower()
    return ""
