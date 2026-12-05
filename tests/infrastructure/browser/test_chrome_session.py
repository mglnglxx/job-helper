import asyncio
import socket
import subprocess
from pathlib import Path

import pytest

from job_helper.infrastructure.browser.chrome_session import (
    LINKEDIN_LOGIN_URL,
    ChromeSession,
    ChromeSessionError,
    find_free_port,
    run_first_login,
)

PORT = 45678
COOKIE_VALUE = "SECRET-COOKIE-VALUE-123"


class FakeProcess:
    def __init__(self, *, exited=False, hang=False):
        self.exited = exited
        self.hang = hang
        self.calls = []

    def poll(self):
        return 0 if self.exited else None

    def wait(self, timeout=None):
        self.calls.append(("wait", timeout))
        if self.hang and timeout is not None and "kill" not in dict(self.calls):
            raise subprocess.TimeoutExpired("chrome", timeout)
        return 0

    def terminate(self):
        self.calls.append(("terminate", None))

    def kill(self):
        self.calls.append(("kill", None))


class FakePage:
    def __init__(self, webdriver=None):
        self.webdriver = webdriver

    async def evaluate(self, expression):
        assert expression == "navigator.webdriver"
        return self.webdriver


class FakeContext:
    def __init__(self, pages, cookies):
        self.pages = pages
        self._cookies = cookies
        self.new_pages = []

    async def cookies(self, url):
        assert url == "https://www.linkedin.com"
        return self._cookies

    async def new_page(self):
        page = FakePage()
        self.new_pages.append(page)
        return page


class FakeBrowser:
    def __init__(self, context, fail_close=None, log=None):
        self.contexts = [context]
        self.fail_close = fail_close
        self.log = log if log is not None else []

    async def close(self):
        self.log.append("browser.close")
        if self.fail_close:
            raise self.fail_close


class FakeChromium:
    def __init__(self, browser=None, failures=0, always_fail=False):
        self.browser = browser
        self.failures = failures
        self.always_fail = always_fail
        self.urls = []

    async def connect_over_cdp(self, url):
        self.urls.append(url)
        if self.always_fail or len(self.urls) <= self.failures:
            raise ConnectionError(f"refused {len(self.urls)}")
        return self.browser


class FakePlaywright:
    def __init__(self, chromium, fail_stop=None, log=None):
        self.chromium = chromium
        self.fail_stop = fail_stop
        self.log = log if log is not None else []
        self.stopped = False

    async def stop(self):
        self.log.append("playwright.stop")
        self.stopped = True
        if self.fail_stop:
            raise self.fail_stop


class FakePlaywrightFactory:
    def __init__(self, playwright):
        self.playwright = playwright

    def __call__(self):
        return self

    async def start(self):
        return self.playwright


class Rig:
    def __init__(
        self,
        tmp_path,
        *,
        cookies=None,
        pages=None,
        webdriver=None,
        failures=0,
        always_fail=False,
        process=None,
        fail_browser_close=None,
        fail_playwright_stop=None,
    ):
        self.chrome = tmp_path / "chrome"
        self.chrome.touch()
        self.profile = tmp_path / ".job-helper" / "chrome-profile"
        self.port_file = tmp_path / "data" / "chrome-port"
        if cookies is None:
            cookies = [{"name": "li_at", "value": COOKIE_VALUE}]
        if pages is None:
            pages = [FakePage(webdriver)]
        self.log = []
        self.context = FakeContext(pages, cookies)
        self.browser = FakeBrowser(self.context, fail_browser_close, self.log)
        self.chromium = FakeChromium(self.browser, failures, always_fail)
        self.playwright = FakePlaywright(self.chromium, fail_playwright_stop, self.log)
        self.process = process or FakeProcess()
        self.spawned = []

    def spawn(self, args):
        self.spawned.append(args)
        return self.process

    def session(self, **kwargs):
        return ChromeSession(
            chrome_path=self.chrome,
            profile_dir=self.profile,
            port_file=self.port_file,
            connect_timeout=kwargs.pop("connect_timeout", 0.3),
            close_timeout=0.01,
            spawn=self.spawn,
            playwright_factory=FakePlaywrightFactory(self.playwright),
            pick_port=lambda: PORT,
            **kwargs,
        )


@pytest.fixture(autouse=True)
def fast_retry(monkeypatch):
    monkeypatch.setattr(
        "job_helper.infrastructure.browser.chrome_session._RETRY_INTERVAL", 0.01
    )


def run(coro):
    return asyncio.run(coro)


def assert_closed(rig):
    assert ("terminate", None) in rig.process.calls
    assert not rig.port_file.exists()


def test_open_launches_chrome_with_dedicated_profile_and_port(tmp_path):
    rig = Rig(tmp_path)

    run(rig.session().open())

    assert len(rig.spawned) == 1
    args = rig.spawned[0]
    assert args[0] == str(rig.chrome)
    assert f"--user-data-dir={rig.profile.resolve()}" in args
    assert f"--remote-debugging-port={PORT}" in args
    assert not any("headless" in a or "enable-automation" in a for a in args)


def test_open_writes_port_file_and_connects_to_loopback(tmp_path):
    rig = Rig(tmp_path)
    session = rig.session()

    run(session.open())

    assert rig.port_file.read_text() == f"{PORT}\n"
    assert rig.chromium.urls == [f"http://127.0.0.1:{PORT}"]
    assert session.port == PORT


def test_open_retries_cdp_until_ready(tmp_path):
    rig = Rig(tmp_path, failures=3)
    session = rig.session()

    run(session.open())

    assert len(rig.chromium.urls) == 4
    assert session.page is rig.context.pages[0]


def test_open_succeeds_with_session_cookie(tmp_path):
    rig = Rig(tmp_path, webdriver=False)

    run(rig.session().open())

    assert rig.process.calls == []
    assert rig.port_file.exists()


def test_missing_session_cookie_raises_not_logged_in_and_closes(tmp_path):
    rig = Rig(tmp_path, cookies=[{"name": "other", "value": "x"}])

    with pytest.raises(ChromeSessionError) as error:
        run(rig.session().open())

    assert error.value.reason == "not_logged_in"
    assert "first_login" in str(error.value)
    assert_closed(rig)


def test_webdriver_true_raises_and_closes(tmp_path):
    rig = Rig(tmp_path, webdriver=True)

    with pytest.raises(ChromeSessionError) as error:
        run(rig.session().open())

    assert error.value.reason == "webdriver_exposed"
    assert_closed(rig)


def test_cdp_timeout_raises_cdp_unavailable_and_closes(tmp_path):
    rig = Rig(tmp_path, always_fail=True)

    with pytest.raises(ChromeSessionError) as error:
        run(rig.session(connect_timeout=0.05).open())

    assert error.value.reason == "cdp_unavailable"
    assert isinstance(error.value.__cause__, ConnectionError)
    assert str(error.value.__cause__) == f"refused {len(rig.chromium.urls)}"
    assert_closed(rig)


def test_chrome_exit_before_connect_raises_chrome_exited(tmp_path):
    rig = Rig(tmp_path, process=FakeProcess(exited=True))

    with pytest.raises(ChromeSessionError) as error:
        run(rig.session(connect_timeout=30).open())

    assert error.value.reason == "chrome_exited"
    assert rig.chromium.urls == []
    assert not rig.port_file.exists()


def test_missing_chrome_raises_chrome_not_found(tmp_path):
    rig = Rig(tmp_path)
    rig.chrome.unlink()

    with pytest.raises(ChromeSessionError) as error:
        run(rig.session().open())
    assert error.value.reason == "chrome_not_found"

    with pytest.raises(ChromeSessionError) as error:
        run_first_login(
            chrome_path=rig.chrome, profile_dir=rig.profile, spawn=rig.spawn
        )
    assert error.value.reason == "chrome_not_found"

    assert rig.spawned == []
    assert not rig.port_file.exists()


def test_context_manager_closes_everything(tmp_path):
    rig = Rig(tmp_path)

    async def scenario():
        async with rig.session() as session:
            assert rig.port_file.exists()
            assert session.page is rig.context.pages[0]

    run(scenario())

    assert "browser.close" in rig.log
    assert rig.playwright.stopped
    assert ("terminate", None) in rig.process.calls
    assert not rig.port_file.exists()


def test_context_manager_closes_on_exception(tmp_path):
    rig = Rig(tmp_path)

    async def scenario():
        async with rig.session():
            raise KeyError("boom")

    with pytest.raises(KeyError):
        run(scenario())

    assert "browser.close" in rig.log
    assert rig.playwright.stopped
    assert ("terminate", None) in rig.process.calls
    assert not rig.port_file.exists()


def test_first_login_launches_visible_chrome_and_waits(tmp_path):
    rig = Rig(tmp_path)

    run_first_login(chrome_path=rig.chrome, profile_dir=rig.profile, spawn=rig.spawn)

    assert len(rig.spawned) == 1
    args = rig.spawned[0]
    assert args[0] == str(rig.chrome)
    assert f"--user-data-dir={rig.profile.resolve()}" in args
    assert LINKEDIN_LOGIN_URL in args
    assert not any("remote-debugging-port" in a or "headless" in a for a in args)
    assert rig.process.calls == [("wait", None)]
    assert rig.chromium.urls == []


def test_find_free_port_returns_bindable_loopback_port():
    port = find_free_port()

    assert isinstance(port, int)
    assert 1024 <= port <= 65535
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", port))


def test_close_is_idempotent(tmp_path):
    rig = Rig(tmp_path)
    session = rig.session()

    run(session.close())
    run(session.open())
    run(session.close())
    run(session.close())

    assert rig.process.calls.count(("terminate", None)) == 1
    assert rig.log.count("browser.close") == 1
    assert rig.log.count("playwright.stop") == 1


def test_close_kills_chrome_after_timeout(tmp_path):
    rig = Rig(tmp_path, process=FakeProcess(hang=True))
    session = rig.session()
    run(session.open())

    run(session.close())

    names = [name for name, _ in rig.process.calls]
    assert names == ["terminate", "wait", "kill", "wait"]
    assert rig.process.calls[1] == ("wait", 0.01)
    assert not rig.port_file.exists()


def test_close_runs_every_step_and_reraises_first_failure(tmp_path):
    first = RuntimeError("browser")
    rig = Rig(
        tmp_path,
        fail_browser_close=first,
        fail_playwright_stop=OSError("stop"),
    )
    session = rig.session()
    run(session.open())

    with pytest.raises(RuntimeError) as error:
        run(session.close())

    assert error.value is first
    assert rig.log == ["browser.close", "playwright.stop"]
    assert ("terminate", None) in rig.process.calls
    assert not rig.port_file.exists()


def test_open_overwrites_stale_port_file(tmp_path):
    rig = Rig(tmp_path)
    rig.port_file.parent.mkdir()
    rig.port_file.write_text("11111\nmore\n")

    run(rig.session().open())

    assert rig.port_file.read_text() == f"{PORT}\n"


def test_open_creates_missing_folders(tmp_path):
    rig = Rig(tmp_path)
    assert not rig.profile.exists()
    assert not rig.port_file.parent.exists()

    run(rig.session().open())

    assert rig.profile.is_dir()
    assert rig.port_file.parent.is_dir()


def test_open_creates_page_when_context_has_none(tmp_path):
    rig = Rig(tmp_path, pages=[])
    session = rig.session()

    run(session.open())

    assert len(rig.context.new_pages) == 1
    assert session.page is rig.context.new_pages[0]


@pytest.mark.parametrize(
    "build",
    [
        lambda tmp: Rig(
            tmp, cookies=[{"name": "li_at", "value": COOKIE_VALUE}], webdriver=True
        ),
        lambda tmp: Rig(tmp, cookies=[{"name": "JSESSIONID", "value": COOKIE_VALUE}]),
        lambda tmp: Rig(tmp, always_fail=True),
        lambda tmp: Rig(tmp, process=FakeProcess(exited=True)),
    ],
)
def test_errors_never_contain_cookie_values(tmp_path, build):
    rig = build(tmp_path)

    with pytest.raises(ChromeSessionError) as error:
        run(rig.session(connect_timeout=0.05).open())

    assert COOKIE_VALUE not in str(error.value)
    assert COOKIE_VALUE not in error.value.message
    assert COOKIE_VALUE not in repr(error.value)


def test_error_message_keeps_paths_as_received(tmp_path):
    rig = Rig(tmp_path)
    rig.chrome = Path("relative/chrome")

    with pytest.raises(ChromeSessionError) as error:
        run(rig.session().open())

    assert "relative/chrome" in str(error.value)


def test_keep_open_stops_playwright_without_closing_chrome(tmp_path):
    rig = Rig(tmp_path)
    session = rig.session()
    run(session.open())

    run(session.keep_open())

    assert rig.log == ["playwright.stop"]
    assert rig.playwright.stopped
    assert rig.process.calls == []
    assert not rig.port_file.exists()
    with pytest.raises(RuntimeError):
        _ = session.port

    run(session.keep_open())
    run(session.close())

    assert rig.log == ["playwright.stop"]
    assert rig.process.calls == []


def test_keep_open_without_session_does_nothing(tmp_path):
    rig = Rig(tmp_path)
    session = rig.session()

    run(session.keep_open())

    assert rig.log == []
    assert rig.process.calls == []
    assert not rig.port_file.exists()


def test_keep_open_reraises_first_failure_after_all_steps(tmp_path):
    failure = OSError("stop")
    rig = Rig(tmp_path, fail_playwright_stop=failure)
    session = rig.session()
    run(session.open())

    with pytest.raises(OSError) as error:
        run(session.keep_open())

    assert error.value is failure
    assert rig.log == ["playwright.stop"]
    assert rig.process.calls == []
    assert not rig.port_file.exists()

    run(session.close())

    assert rig.process.calls == []
