import stat
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from traceback import format_exception
from unittest.mock import Mock

import pytest

from job_helper.infrastructure.storage import application_cv_files, cover_letter_files
from job_helper.infrastructure.storage.cover_letter_files import (
    CoverLetterFileError,
    CoverLetterFiles,
)
from job_helper.shared.errors import DomainError

PREVIOUS = "Carta anterior con cambios manuales.\n"
UPDATED = "Carta regenerada para la oferta.\n"


def test_publishes_utf8_with_private_permissions(tmp_path):
    root = tmp_path / "data" / "applications"

    path = CoverLetterFiles(root=root).publish_cover_letter(
        "123", "Colaboré con el equipo de diseño.\n", replace_existing=False
    )

    assert path == root / "123" / "cover_letter.md"
    assert path.read_text(encoding="utf-8") == "Colaboré con el equipo de diseño.\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    for directory in (root.parent, root, path.parent):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700


def test_reads_adapted_cv_as_text_omitting_identity_contact_and_active_content(
    tmp_path,
):
    root = tmp_path / "data" / "applications"
    directory = root / "123"
    directory.mkdir(parents=True)
    (directory / "cv.html").write_text(
        """<!doctype html>
        <html lang="es">
        <head><title>Copia de persona ficticia</title></head>
        <body>
          <h1>Persona Ficticia</h1>
          <p class="contact"><span>600 000 000</span><br>contacto@example.test</p>
          <p>Reduje el tiempo de consulta un 15%.</p>
          <div>Catálogo &amp; diseño. <a href="mailto:copia@example.test">Correo ficticio</a></div>
          <p>Enlace: https://portfolio.example/proyecto</p>
          <script>alert("valor privado ficticio")</script>
        </body></html>""",
        encoding="utf-8",
    )

    cv = CoverLetterFiles(root=root).read_published_cv("123")

    assert "Reduje el tiempo de consulta un 15%." in cv
    assert "Catálogo & diseño." in cv
    for text in (
        "Persona Ficticia",
        "600 000 000",
        "example.test",
        "Correo ficticio",
        "portfolio.example",
        "valor privado ficticio",
        "<p>",
    ):
        assert text not in cv


def test_replacing_letter_preserves_both_adapted_cv_files(tmp_path):
    root = tmp_path / "data" / "applications"
    files = CoverLetterFiles(root=root)
    path = files.publish_cover_letter("123", PREVIOUS, replace_existing=False)
    html, pdf = path.with_name("cv.html"), path.with_name("cv.pdf")
    html.write_bytes(b"<h1>CV</h1>\n")
    pdf.write_bytes(b"%PDF-prueba")

    assert files.publish_cover_letter("123", UPDATED, replace_existing=True) == path

    assert html.read_bytes() == b"<h1>CV</h1>\n"
    assert pdf.read_bytes() == b"%PDF-prueba"
    assert path.read_text(encoding="utf-8") == UPDATED


@pytest.mark.parametrize("recovery_failure", ["move_failure", "occupied_destination"])
def test_failed_recovery_prevents_reading_and_replacement_without_losing_edits(
    tmp_path, monkeypatch, recovery_failure
):
    root = tmp_path / "data" / "applications"
    files = CoverLetterFiles(root=root)
    path = files.publish_cover_letter("123", PREVIOUS, replace_existing=False)
    stage_pair = root / ".cv-123" / "pair"
    stage_pair.parent.mkdir(mode=0o700)
    stage_pair.mkdir(mode=0o700)
    staged_letter = path.rename(stage_pair / path.name)
    current_html = path.with_name("cv.html")
    current_html.write_text("<p>CV vigente</p>", encoding="utf-8")
    previous_html = stage_pair / current_html.name
    previous_html.write_text("<p>CV anterior</p>", encoding="utf-8")
    if recovery_failure == "occupied_destination":
        path.write_text("Otra carta conservada.\n", encoding="utf-8")
    else:
        monkeypatch.setattr(
            application_cv_files,
            "_move_cover_letter",
            Mock(side_effect=OSError("Fallo ficticio de recuperación")),
        )

    with pytest.raises(CoverLetterFileError) as presence:
        files.has_cover_letter("123")
    with pytest.raises(CoverLetterFileError) as cv_read:
        files.read_published_cv("123")
    with pytest.raises(CoverLetterFileError) as replacement:
        files.publish_cover_letter("123", UPDATED, replace_existing=True)

    assert presence.value.reason == replacement.value.reason == "publication_failed"
    assert cv_read.value.reason == "adapted_cv_unreadable"
    assert staged_letter.read_text(encoding="utf-8") == PREVIOUS
    assert current_html.read_text(encoding="utf-8") == "<p>CV vigente</p>"
    assert previous_html.read_text(encoding="utf-8") == "<p>CV anterior</p>"
    if recovery_failure == "occupied_destination":
        assert path.read_text(encoding="utf-8") == "Otra carta conservada.\n"
    else:
        assert not path.exists()


def test_failed_replace_preserves_previous_letter_and_cleans_temporary_output(
    tmp_path, monkeypatch
):
    root = tmp_path / "data" / "applications"
    files = CoverLetterFiles(root=root)
    path = files.publish_cover_letter("123", PREVIOUS, replace_existing=False)
    private_marker = "valor privado ficticio"
    replace_file = Mock(side_effect=OSError(private_marker))
    monkeypatch.setattr(cover_letter_files.os, "replace", replace_file)

    with pytest.raises(CoverLetterFileError) as error:
        files.publish_cover_letter("123", UPDATED, replace_existing=True)

    assert error.value.reason == "publication_failed"
    assert private_marker not in "".join(format_exception(error.value))
    assert path.read_text(encoding="utf-8") == PREVIOUS
    assert list(root.iterdir()) == [path.parent]
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize(
    "relative_path",
    [
        "data",
        "data/applications",
        "data/applications/123",
        "data/applications/123/cover_letter.md",
    ],
)
def test_publication_refuses_symbolic_links_and_preserves_their_targets(
    tmp_path, relative_path
):
    root = tmp_path / "data" / "applications"
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel"
    sentinel.write_text(PREVIOUS, encoding="utf-8")
    link = tmp_path / relative_path
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(
        sentinel if link.suffix else outside, target_is_directory=not link.suffix
    )

    with pytest.raises(CoverLetterFileError) as error:
        CoverLetterFiles(root=root).publish_cover_letter(
            "123", UPDATED, replace_existing=True
        )

    assert error.value.reason == "publication_failed"
    assert link.is_symlink()
    assert list(outside.iterdir()) == [sentinel]
    assert sentinel.read_text(encoding="utf-8") == PREVIOUS


def test_publication_refuses_a_directory_at_the_letter_path(tmp_path):
    root = tmp_path / "data" / "applications"
    destination = root / "123" / "cover_letter.md"
    destination.mkdir(parents=True)

    with pytest.raises(CoverLetterFileError) as error:
        CoverLetterFiles(root=root).publish_cover_letter(
            "123", UPDATED, replace_existing=True
        )

    assert error.value.reason == "publication_failed"
    assert destination.is_dir()


def test_cv_reader_refuses_a_symlink_instead_of_falling_back_or_reading_the_target(
    tmp_path,
):
    root = tmp_path / "data" / "applications"
    directory = root / "123"
    directory.mkdir(parents=True)
    outside = tmp_path / "outside.html"
    outside.write_bytes(b"<p>CV ajeno ficticio</p>")
    (directory / "cv.html").symlink_to(outside)

    with pytest.raises(CoverLetterFileError) as error:
        CoverLetterFiles(root=root).read_published_cv("123")

    assert error.value.reason == "adapted_cv_unreadable"


def test_two_simultaneous_first_publications_keep_the_first_letter(tmp_path):
    root = tmp_path / "data" / "applications"
    start = Barrier(2, timeout=5)

    def publish(markdown):
        files = CoverLetterFiles(root=root)
        start.wait()
        try:
            path = files.publish_cover_letter("123", markdown, replace_existing=False)
        except DomainError as error:
            return (None, error.code)
        return (path, markdown)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(publish, (PREVIOUS, UPDATED)))

    failures = [value for path, value in results if path is None]
    [(path, markdown)] = [(path, value) for path, value in results if path is not None]
    assert failures == ["cover_letter.draft.replacement_required"]
    assert path.read_text(encoding="utf-8") == markdown
