import os
import shutil
from unittest.mock import Mock

import pytest

from job_helper.domain.application_cv import AdaptedCv, CvExperience, CvSkill
from job_helper.infrastructure.storage import application_cv_files
from job_helper.infrastructure.storage.application_cv_files import (
    ApplicationCvFiles,
    CvPublicationError,
)
from job_helper.shared.errors import DomainError

CV = AdaptedCv(
    "Alba Ficticia",
    "Analista",
    "alba@example.test",
    ("Analicé los datos de inventario.",),
    (
        CvExperience(
            "Analista",
            "Empresa Ficticia",
            "Valencia",
            "2021–2025",
            "Equipo de inventario.",
            ("Preparé informes.", "Mantuve catálogos."),
        ),
    ),
    (CvSkill("Herramientas", "Python"),),
    ("Grado en Informática",),
)

PREVIOUS_HTML = "<h1>CV anterior</h1>"
PREVIOUS_PDF = b"%PDF-prueba anterior"
NEW_HTML = "<h1>CV nuevo</h1>"
NEW_PDF = b"%PDF-prueba nuevo"


def read_pair(directory):
    if not directory.exists():
        return None
    return (directory / "cv.html").read_bytes(), (directory / "cv.pdf").read_bytes()


@pytest.mark.parametrize("offer_id", ["", "..", "../123", "/123", "123/456", "１２３"])
def test_invalid_offer_id_stops_before_writing(tmp_path, offer_id):
    root = tmp_path / "data" / "applications"
    render, print_pdf = Mock(), Mock()
    files = ApplicationCvFiles(root=root, render_html=render, print_pdf=print_pdf)

    with pytest.raises(DomainError) as error:
        files.publish_cv(offer_id, CV)

    assert error.value.code == "application_cv.linkedin_id.invalid_offer_id"
    assert not root.parent.exists()
    render.assert_not_called()
    print_pdf.assert_not_called()


@pytest.mark.parametrize(
    "relative_link",
    [
        "data",
        "data/applications",
        "data/applications/123",
        "data/applications/123/cv.html",
        "data/applications/123/cv.pdf",
    ],
)
def test_publication_refuses_symlinked_paths(tmp_path, relative_link):
    root = tmp_path / "data" / "applications"
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "sentinel"
    sentinel.write_bytes(b"ficticio")
    link = tmp_path / relative_link
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.suffix:
        link.symlink_to(sentinel)
    else:
        link.symlink_to(outside, target_is_directory=True)
    render, print_pdf = Mock(), Mock()
    files = ApplicationCvFiles(root=root, render_html=render, print_pdf=print_pdf)

    with pytest.raises(CvPublicationError) as error:
        files.publish_cv("123", CV)

    assert error.value.reason == "publication_failed"
    assert link.is_symlink()
    assert list(outside.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"ficticio"
    render.assert_not_called()
    print_pdf.assert_not_called()


@pytest.mark.parametrize("has_previous_pair", [False, True])
@pytest.mark.parametrize("failure", ["print", "directory"])
def test_publish_failure_preserves_previous_pair_and_cleans_stage(
    tmp_path, monkeypatch, has_previous_pair, failure
):
    root = tmp_path / "data" / "applications"
    destination = root / "123"
    stage = root / ".cv-123"
    render = Mock(return_value=PREVIOUS_HTML)
    print_pdf = Mock(side_effect=lambda _, pdf, _profile: pdf.write_bytes(PREVIOUS_PDF))
    files = ApplicationCvFiles(root=root, render_html=render, print_pdf=print_pdf)
    if has_previous_pair:
        files.publish_cv("123", CV)
    previous_pair = read_pair(destination)
    render.return_value = NEW_HTML
    printing = []
    attempted_changes = []

    def print_next(source, pdf, profile):
        printing.append((source.read_bytes(), read_pair(destination)))
        (profile / "archivo-temporal").touch()
        pdf.write_bytes(NEW_PDF)
        if failure == "print":
            raise RuntimeError("DETALLE_FICTICIO_DE_IMPRESION")

    def fail_directory_change(source, target):
        attempted_changes.append((source, target, read_pair(source), read_pair(target)))
        raise OSError("DETALLE_FICTICIO_DE_PUBLICACION")

    print_pdf.side_effect = print_next
    if failure == "directory":
        if has_previous_pair:
            monkeypatch.setattr(
                application_cv_files, "_swap_directories", fail_directory_change
            )
        else:
            monkeypatch.setattr(os, "rename", fail_directory_change)

    with pytest.raises(CvPublicationError) as error:
        files.publish_cv("123", CV)

    assert printing == [(NEW_HTML.encode(), previous_pair)]
    assert attempted_changes == (
        [(stage / "pair", destination, (NEW_HTML.encode(), NEW_PDF), previous_pair)]
        if failure == "directory"
        else []
    )
    assert error.value.reason == "publication_failed"
    assert not error.value.cleanup_pending
    assert "DETALLE_FICTICIO" not in str(error.value)
    assert error.value.__cause__ is None and error.value.__context__ is None
    assert read_pair(destination) == previous_pair
    assert list(root.iterdir()) == ([destination] if has_previous_pair else [])


@pytest.mark.parametrize("has_previous_pair", [False, True])
@pytest.mark.parametrize("printing_fails", [False, True])
def test_cleanup_failure_signals_and_retries_only_the_same_offer(
    tmp_path, monkeypatch, has_previous_pair, printing_fails
):
    root = tmp_path / "data" / "applications"
    destination = root / "123"
    stage = root / ".cv-123"
    render = Mock(return_value=PREVIOUS_HTML)
    print_pdf = Mock(side_effect=lambda _, pdf, _profile: pdf.write_bytes(PREVIOUS_PDF))
    files = ApplicationCvFiles(root=root, render_html=render, print_pdf=print_pdf)
    if has_previous_pair:
        files.publish_cv("123", CV)
    files.publish_cv("1234", CV)
    previous_pair = read_pair(destination)
    other_destination = root / "1234"
    other_pair = read_pair(other_destination)
    other_stage = root / ".cv-1234"
    other_stage.mkdir(mode=0o700)
    profile_marker = stage / "chrome-profile" / "datos-ficticios-del-perfil"
    render.return_value = NEW_HTML
    marker = "DIAGNOSTICO_FICTICIO_DE_LIMPIEZA"
    remove = shutil.rmtree

    def fail_removing_stage(path, *args, **kwargs):
        if path == stage:
            raise PermissionError(marker)
        return remove(path, *args, **kwargs)

    def print_cv(_source, pdf, profile):
        (profile / profile_marker.name).touch()
        pdf.write_bytes(NEW_PDF)
        if printing_fails:
            raise RuntimeError("DIAGNOSTICO_FICTICIO_DE_IMPRESION")

    print_pdf.side_effect = print_cv
    monkeypatch.setattr(shutil, "rmtree", fail_removing_stage)

    if printing_fails:
        with pytest.raises(CvPublicationError) as failure:
            files.publish_cv("123", CV)
        assert failure.value.reason == "publication_failed"
        assert failure.value.cleanup_pending
        assert "DIAGNOSTICO_FICTICIO" not in str(failure.value)
        assert failure.value.__cause__ is None and failure.value.__context__ is None
        assert read_pair(stage / "pair") == (NEW_HTML.encode(), NEW_PDF)
        current_pair = previous_pair
    else:
        published = files.publish_cv("123", CV)
        assert published.cleanup_pending
        assert published.html == NEW_HTML
        assert published.pdf_path == destination / "cv.pdf"
        assert read_pair(stage / "pair") == previous_pair
        current_pair = (NEW_HTML.encode(), NEW_PDF)

    assert read_pair(destination) == current_pair
    assert profile_marker.is_file()
    render.reset_mock()
    print_pdf.reset_mock()

    with pytest.raises(CvPublicationError) as retry_failure:
        files.publish_cv("123", CV)

    assert retry_failure.value.reason == "publication_failed"
    assert retry_failure.value.cleanup_pending
    assert marker not in str(retry_failure.value)
    assert (
        retry_failure.value.__cause__ is None
        and retry_failure.value.__context__ is None
    )
    assert read_pair(destination) == current_pair
    assert profile_marker.is_file()
    render.assert_not_called()
    print_pdf.assert_not_called()

    def print_retry(_source, pdf, _profile):
        assert read_pair(destination) == current_pair
        assert not profile_marker.exists()
        pdf.write_bytes(b"%PDF-prueba recuperado")

    monkeypatch.setattr(shutil, "rmtree", remove)
    render.return_value = "<h1>CV recuperado</h1>"
    print_pdf.side_effect = print_retry
    recovered = files.publish_cv("123", CV)

    assert not recovered.cleanup_pending
    assert recovered.pdf_path == destination / "cv.pdf"
    assert read_pair(destination) == (
        recovered.html.encode(),
        b"%PDF-prueba recuperado",
    )
    assert not stage.exists()
    assert read_pair(other_destination) == other_pair
    assert other_stage.is_dir()


def test_regenerates_an_incomplete_pair_and_removes_legacy_temporary_files(tmp_path):
    root = tmp_path / "data" / "applications"
    destination = root / "123"
    legacy = destination / ".cv-abcd1234"
    legacy.mkdir(mode=0o700, parents=True)
    (legacy / "previous.html").write_text(PREVIOUS_HTML, encoding="utf-8")
    (destination / "cv.html").write_text(PREVIOUS_HTML, encoding="utf-8")
    files = ApplicationCvFiles(
        root=root,
        render_html=Mock(return_value=NEW_HTML),
        print_pdf=Mock(side_effect=lambda _, pdf, _profile: pdf.write_bytes(NEW_PDF)),
    )

    published = files.publish_cv("123", CV)

    assert read_pair(destination) == (NEW_HTML.encode(), NEW_PDF)
    assert not published.cleanup_pending
    assert sorted(path.name for path in destination.iterdir()) == ["cv.html", "cv.pdf"]
    assert set(root.iterdir()) == {destination}


def test_preserves_unrecognized_content_in_a_pending_stage(tmp_path):
    root = tmp_path / "data" / "applications"
    stage = root / ".cv-123"
    stage.mkdir(mode=0o700, parents=True)
    unrelated = stage / "conservar.txt"
    unrelated.write_bytes(b"contenido ficticio ajeno")
    render, print_pdf = Mock(), Mock()
    files = ApplicationCvFiles(root=root, render_html=render, print_pdf=print_pdf)

    with pytest.raises(CvPublicationError) as error:
        files.publish_cv("123", CV)

    assert error.value.reason == "publication_failed"
    assert error.value.cleanup_pending
    assert unrelated.read_bytes() == b"contenido ficticio ajeno"
    assert not (root / "123").exists()
    render.assert_not_called()
    print_pdf.assert_not_called()
