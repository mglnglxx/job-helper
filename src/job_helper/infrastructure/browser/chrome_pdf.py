import subprocess
from pathlib import Path


class ChromePdfError(Exception):
    def __init__(self) -> None:
        super().__init__("Chrome no pudo imprimir el CV.")
        self.reason = "chrome_pdf_failed"


class ChromePdfPrinter:
    def __init__(self, *, chrome_path: Path, timeout: float = 30.0) -> None:
        self._chrome_path = chrome_path
        self._timeout = timeout

    def print_pdf(self, html_path: Path, pdf_path: Path, profile_path: Path) -> None:
        try:
            subprocess.run(
                [
                    str(self._chrome_path),
                    "--headless",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-background-networking",
                    "--disable-sync",
                    "--no-pdf-header-footer",
                    f"--user-data-dir={profile_path.absolute()}",
                    f"--print-to-pdf={pdf_path.absolute()}",
                    html_path.absolute().as_uri(),
                ],
                check=True,
                timeout=self._timeout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if pdf_path.is_file(follow_symlinks=False) and pdf_path.stat().st_size:
                return
        except (OSError, subprocess.SubprocessError):
            # La orden de Chrome contiene rutas locales.
            pass
        raise ChromePdfError() from None
