import asyncio
import contextlib
import socket
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any, Literal, Protocol, Self

from playwright.async_api import Browser, Page, Playwright, async_playwright

ChromeSessionReason = Literal[
    "chrome_not_found",
    "chrome_exited",
    "cdp_unavailable",
    "webdriver_exposed",
    "not_logged_in",
]

LINKEDIN_LOGIN_URL = "https://www.linkedin.com/login"
SESSION_COOKIE = "li_at"
_RETRY_INTERVAL = 0.25
_COMMON_ARGS = ["--no-first-run", "--no-default-browser-check"]


class ChromeSessionError(Exception):
    # El mensaje lleva el motivo y rutas o puerto, nunca cookies ni contenido de páginas.
    def __init__(self, *, reason: ChromeSessionReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class ChromeProcess(Protocol):
    def poll(self) -> int | None: ...

    def wait(self, timeout: float | None = None) -> int: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...


def spawn_chrome(args: list[str]) -> ChromeProcess:
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _require_chrome(chrome_path: Path) -> None:
    if not chrome_path.is_file():
        raise ChromeSessionError(
            reason="chrome_not_found",
            message=f"motivo: chrome_not_found; no hay Chrome en {chrome_path}",
        )


class ChromeSession:
    def __init__(
        self,
        *,
        chrome_path: Path,
        profile_dir: Path,
        port_file: Path,
        connect_timeout: float = 15.0,
        close_timeout: float = 5.0,
        spawn: Callable[[list[str]], ChromeProcess] = spawn_chrome,
        playwright_factory: Callable[[], Any] = async_playwright,
        pick_port: Callable[[], int] = find_free_port,
    ) -> None:
        self._chrome_path = chrome_path
        self._profile_dir = profile_dir
        self._port_file = port_file
        self._connect_timeout = connect_timeout
        self._close_timeout = close_timeout
        self._spawn = spawn
        self._playwright_factory = playwright_factory
        self._pick_port = pick_port
        self._process: ChromeProcess | None = None
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._page: Page | None = None
        self._port: int | None = None

    @property
    def page(self) -> Page:
        if self._page is None:
            raise RuntimeError("La sesión de Chrome no está abierta.")
        return self._page

    @property
    def port(self) -> int:
        if self._port is None:
            raise RuntimeError("La sesión de Chrome no está abierta.")
        return self._port

    async def open(self) -> None:
        _require_chrome(self._chrome_path)
        try:
            await self._open()
        except BaseException:
            # Si el cierre también falla, el error original es el que importa.
            with contextlib.suppress(Exception):
                await self.close()
            raise

    async def _open(self) -> None:
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        self._port_file.parent.mkdir(parents=True, exist_ok=True)
        port = self._pick_port()
        self._port = port
        self._process = self._spawn(
            [
                str(self._chrome_path),
                f"--user-data-dir={self._profile_dir.resolve()}",
                f"--remote-debugging-port={port}",
                *_COMMON_ARGS,
            ]
        )
        self._port_file.write_text(f"{port}\n")
        self._playwright = await self._playwright_factory().start()
        self._browser = await self._connect(self._playwright, self._process, port)
        context = self._browser.contexts[0]
        self._page = context.pages[0] if context.pages else await context.new_page()
        if await self._page.evaluate("navigator.webdriver") is True:
            raise ChromeSessionError(
                reason="webdriver_exposed",
                message="motivo: webdriver_exposed; navigator.webdriver es true",
            )
        cookies = await context.cookies("https://www.linkedin.com")
        if not any(cookie["name"] == SESSION_COOKIE for cookie in cookies):
            raise ChromeSessionError(
                reason="not_logged_in",
                message=(
                    "motivo: not_logged_in; falta la sesión de LinkedIn, "
                    "inicia sesión con first_login"
                ),
            )

    async def _connect(
        self, playwright: Playwright, process: ChromeProcess, port: int
    ) -> Browser:
        deadline = time.monotonic() + self._connect_timeout
        while True:
            if process.poll() is not None:
                raise ChromeSessionError(
                    reason="chrome_exited",
                    message=f"motivo: chrome_exited; Chrome terminó antes de conectar (puerto {port})",
                )
            try:
                return await playwright.chromium.connect_over_cdp(
                    f"http://127.0.0.1:{port}"
                )
            except Exception as error:  # noqa: BLE001 - Playwright no tipa el fallo de conexión
                last_error = error
            if time.monotonic() >= deadline:
                raise ChromeSessionError(
                    reason="cdp_unavailable",
                    message=f"motivo: cdp_unavailable; no responde el puerto {port}",
                ) from last_error
            await asyncio.sleep(_RETRY_INTERVAL)

    async def close(self) -> None:
        browser, playwright, process = self._browser, self._playwright, self._process
        self._browser = self._playwright = self._process = None
        self._page = None
        self._port = None
        first_error: Exception | None = None

        def keep(error: Exception) -> None:
            nonlocal first_error
            if first_error is None:
                first_error = error

        if browser is not None:
            try:
                await browser.close()
            except Exception as error:  # noqa: BLE001 - cada paso del cierre se ejecuta y se relanza el primer fallo
                keep(error)
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception as error:  # noqa: BLE001 - cada paso del cierre se ejecuta y se relanza el primer fallo
                keep(error)
        if process is not None:
            try:
                await asyncio.to_thread(self._stop_process, process)
            except Exception as error:  # noqa: BLE001 - cada paso del cierre se ejecuta y se relanza el primer fallo
                keep(error)
        try:
            self._port_file.unlink(missing_ok=True)
        except Exception as error:  # noqa: BLE001 - igual que los pasos anteriores
            keep(error)
        if first_error is not None:
            raise first_error

    async def keep_open(self) -> None:
        # Suelta Playwright y deja Chrome vivo para que la persona resuelva la verificación.
        playwright = self._playwright
        self._browser = self._playwright = self._process = None
        self._page = None
        self._port = None
        first_error: Exception | None = None
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception as error:  # noqa: BLE001 - se borra el fichero y se relanza el fallo
                first_error = error
        try:
            self._port_file.unlink(missing_ok=True)
        except Exception as error:  # noqa: BLE001 - igual que el paso anterior
            if first_error is None:
                first_error = error
        if first_error is not None:
            raise first_error

    def _stop_process(self, process: ChromeProcess) -> None:
        process.terminate()
        try:
            process.wait(self._close_timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    async def __aenter__(self) -> Self:
        await self.open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()


def run_first_login(
    *,
    chrome_path: Path,
    profile_dir: Path,
    spawn: Callable[[list[str]], ChromeProcess] = spawn_chrome,
) -> None:
    _require_chrome(chrome_path)
    profile_dir.mkdir(parents=True, exist_ok=True)
    process = spawn(
        [
            str(chrome_path),
            f"--user-data-dir={profile_dir.resolve()}",
            *_COMMON_ARGS,
            LINKEDIN_LOGIN_URL,
        ]
    )
    process.wait()
