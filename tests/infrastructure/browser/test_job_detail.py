from pathlib import Path

import pytest

from job_helper.application.ports import OfferDetail
from job_helper.infrastructure.browser.job_detail import parse_job_detail

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED_DESCRIPTION = "Construimos servicios internos de prueba.\nPython\nSQL"


def read(name: str) -> OfferDetail:
    return parse_job_detail((FIXTURES / name).read_text(encoding="utf-8"))


def test_detail_reads_description_and_first_hiring_contact():
    detail = read("job_detail_with_team.html")

    assert detail.description == EXPECTED_DESCRIPTION
    assert detail.hiring_contact == "Ana Inventada"


def test_detail_without_hiring_team_has_no_contact():
    html = (
        "<main><section><h2>About the job</h2><p>Texto de prueba</p></section></main>"
    )

    detail = parse_job_detail(html)

    assert detail == OfferDetail(description="Texto de prueba", hiring_contact=None)


def test_detail_without_css_classes_reads_the_same():
    assert read("job_detail_plain.html") == read("job_detail_with_team.html")


def test_hidden_text_is_not_read():
    detail = read("job_detail_with_team.html")

    assert "oculto" not in detail.description
    assert "Duplicado" not in detail.description
    assert "track" not in detail.description
    assert "Tarjeta lateral" not in detail.description
    assert "Segunda Ficticia" not in detail.description


def test_hiring_contact_ignores_attributes():
    detail = read("job_detail_with_team.html")

    assert detail.hiring_contact == "Ana Inventada"
    assert "persona-ficticia" not in repr(detail)
    assert "foto.png" not in (detail.hiring_contact or "")
    assert "Foto Ficticia" not in (detail.hiring_contact or "")


def test_spanish_headings_are_read():
    html = (
        "<main><section><h2>Acerca del empleo</h2><p>Descripción de prueba</p>"
        "</section><section><h2>Conoce al equipo de contratación</h2>"
        "<div><span>Luis Inventado</span></div></section></main>"
    )

    detail = parse_job_detail(html)

    assert detail.description == "Descripción de prueba"
    assert detail.hiring_contact == "Luis Inventado"


def test_headings_ignore_case_and_spacing():
    html = "<section><h2>  ABOUT   the JOB </h2><p>Texto</p></section>"

    assert parse_job_detail(html).description == "Texto"


def test_page_without_headings_is_empty():
    detail = parse_job_detail("<main><p>Nada que leer</p></main>")

    assert detail == OfferDetail(description="", hiring_contact=None)


def test_name_and_role_in_the_same_block_keep_only_the_name():
    detail = read("job_detail_name_and_role_together.html")

    assert detail.description == "Construimos servicios internos de prueba."
    assert detail.hiring_contact == "Ana Inventada"


def test_name_and_role_split_by_line_break_keep_only_the_name():
    html = (
        "<main><section><h2>Meet the hiring team</h2>"
        "<div>Luis Inventado<br>Technical Recruiter</div></section></main>"
    )

    assert parse_job_detail(html).hiring_contact == "Luis Inventado"


@pytest.mark.parametrize(
    "name", ["job_detail_company_en.html", "job_detail_company_es.html"]
)
def test_company_data_in_english_and_spanish(name):
    detail = read(name)

    assert detail.employee_range == (51, 200)
    assert detail.founded_year == 2015
    assert detail.verified_page is True
    assert detail.staffing_agency_or_consultancy is True
    assert detail.repost is True
    assert detail.description == "Construimos servicios internos de prueba."
    assert detail.hiring_contact == "Ana Inventada"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10,001+ employees", (10001, 10001)),
        ("120 empleados", (120, 120)),
        ("1.001-5.000 empleados", (1001, 5000)),
    ],
)
def test_company_data_employee_range_forms(text, expected):
    detail = parse_job_detail(f"<main><p>{text}</p></main>")

    assert detail.employee_range == expected


def test_company_data_absent_gives_none_and_false():
    detail = read("job_detail_with_team.html")

    assert detail.employee_range is None
    assert detail.founded_year is None
    assert detail.verified_page is False
    assert detail.staffing_agency_or_consultancy is False
    assert detail.repost is False


def test_company_data_absent_when_only_in_description_or_hiring_section():
    html = (
        "<main><section><h2>About the job</h2>"
        "<p>51-200 employees. Founded 2015. Verified. Reposted. Consultora</p>"
        "</section><section><h2>Meet the hiring team</h2>"
        "<div><p>Ana Inventada</p><p>Staffing and Recruiting 120 employees</p></div>"
        "</section></main>"
    )

    detail = parse_job_detail(html)

    assert detail.employee_range is None
    assert detail.founded_year is None
    assert detail.verified_page is False
    assert detail.staffing_agency_or_consultancy is False
    assert detail.repost is False
