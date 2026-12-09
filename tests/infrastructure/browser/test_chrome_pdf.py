import subprocess
from pathlib import Path

import pytest

from job_helper.infrastructure.browser.chrome_pdf import (
    ChromePdfError,
    ChromePdfPrinter,
)


@pytest.mark.parametrize("failure", ["exit", "timeout", "missing", "empty"])
def test_chrome_pdf_failure_hides_process_diagnostics(tmp_path, monkeypatch, failure):
    source = tmp_path / "cv de prueba.html"
    source.write_text("<h1>CV sintético</h1>", encoding="utf-8")
    destination = tmp_path / "cv.pdf"
    marker = "DIAGNOSTICO_FICTICIO_DE_CHROME"
    profile = tmp_path / "perfil de prueba"
    profile.mkdir(mode=0o700)

    def run(command, *, timeout, **_options):
        (actual_profile,) = (
            Path(arg.removeprefix("--user-data-dir="))
            for arg in command
            if arg.startswith("--user-data-dir=")
        )
        assert actual_profile == profile
        (profile / "archivo-temporal").touch()
        if failure == "exit":
            raise subprocess.CalledProcessError(1, command, stderr=marker)
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, timeout, stderr=marker)
        if failure == "empty":
            destination.touch()

    monkeypatch.setattr(subprocess, "run", run)
    printer = ChromePdfPrinter(chrome_path=tmp_path / "Chrome")

    with pytest.raises(ChromePdfError) as error:
        printer.print_pdf(source, destination, profile)

    assert error.value.reason == "chrome_pdf_failed"
    assert marker not in str(error.value)
    assert error.value.__cause__ is None and error.value.__context__ is None
    assert (profile / "archivo-temporal").is_file()
