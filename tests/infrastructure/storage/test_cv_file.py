from pathlib import Path

import pytest

from job_helper.infrastructure.storage.cv_file import CvFile, CvFileError

EXAMPLE = Path(__file__).resolve().parents[3] / "cv.example.md"
CV = """\
# Inés Noval Ficticia

Ingeniera de datos
ines.noval@example.test

## Professional Summary

- Ingeniería de datos con Python

## Professional Experience

### Ingeniera | Laboratorio Ficticio (León) | 2021–2025

Servicios internos para el equipo de operaciones.

- Automaticé la revisión de inventarios.
- Documenté el proceso de despliegue.

## Skills

### Herramientas

- Python

## Education & Languages

- Grado en Informática e inglés B2.
"""


def test_versioned_example_is_a_complete_cv():
    master = CvFile(EXAMPLE).read_cv()

    assert master.name and master.headline and "@example.com" in master.contact
    assert master.summary and master.skills and master.education_and_languages
    assert master.experience
    for role in master.experience:
        assert all((role.title, role.company, role.location, role.years, role.context))
        assert len(set(role.achievements)) >= 2
    for category in master.skills:
        assert category.name and category.points


def test_reads_utf8_and_preserves_position_fields_and_source_points(tmp_path):
    path = tmp_path / "cv.md"
    path.write_text(CV, encoding="utf-8")

    master = CvFile(path).read_cv()

    assert (master.name, master.headline, master.contact) == (
        "Inés Noval Ficticia",
        "Ingeniera de datos",
        "ines.noval@example.test",
    )
    assert master.summary == ("Ingeniería de datos con Python",)
    [role] = master.experience
    assert (role.title, role.company, role.location, role.years) == (
        "Ingeniera",
        "Laboratorio Ficticio",
        "León",
        "2021–2025",
    )
    assert role.context == "Servicios internos para el equipo de operaciones."
    assert role.achievements == (
        "Automaticé la revisión de inventarios.",
        "Documenté el proceso de despliegue.",
    )
    [category] = master.skills
    assert (category.name, category.points) == ("Herramientas", ("Python",))
    assert master.education_and_languages == ("Grado en Informática e inglés B2.",)


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("# Inés Noval Ficticia", "#"),
        ("Ingeniera de datos\n", "\n"),
        ("ines.noval@example.test", ""),
        ("## Professional Summary", "## Profile"),
        ("## Professional Experience", "## Education & Languages"),
        ("- Ingeniería de datos con Python", "-"),
        (" | Laboratorio Ficticio", " - Laboratorio Ficticio"),
        (" (León)", " ()"),
        ("2021–2025", ""),
        ("Servicios internos para el equipo de operaciones.", ""),
        ("- Automaticé la revisión de inventarios.", ""),
        (
            "Documenté el proceso de despliegue.",
            "AUTOMATICÉ la revisión de inventarios",
        ),
        ("### Herramientas", "###"),
        ("- Python", ""),
        ("- Grado en Informática e inglés B2.", ""),
    ],
)
def test_rejects_malformed_or_empty_required_fields(tmp_path, original, replacement):
    path = tmp_path / "cv.md"
    path.write_text(CV.replace(original, replacement, 1), encoding="utf-8")

    with pytest.raises(CvFileError) as raised:
        CvFile(path).read_cv()

    assert raised.value.reason == "invalid_format"


@pytest.mark.parametrize(
    ("entry", "reason"),
    [("absent", "not_found"), ("directory", "unreadable"), ("bytes", "unreadable")],
)
def test_distinguishes_absence_and_unreadable_cv(tmp_path, entry, reason):
    path = tmp_path / "cv.md"
    if entry == "directory":
        path.mkdir()
    elif entry == "bytes":
        path.write_bytes(b"marca-ficticia\xff")

    with pytest.raises(CvFileError) as raised:
        CvFile(path).read_cv()

    assert raised.value.reason == reason
    assert "marca-ficticia" not in str(raised.value)
    assert str(tmp_path) not in str(raised.value)
