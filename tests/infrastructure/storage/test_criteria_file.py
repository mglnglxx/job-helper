from pathlib import Path

import pytest
import yaml

from job_helper.domain.criteria import Criteria, TrustSignal
from job_helper.domain.job_offer import Modality, Seniority
from job_helper.infrastructure.storage.criteria_file import (
    CriteriaFileError,
    load_criteria,
)
from job_helper.shared.errors import DomainError, ErrorKind

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "criteria.example.yaml"
MARKER = "MARCA-PRIVADA-7Q"
CHAINED_REASONS = {"not_found", "unreadable", "invalid_yaml"}


def template():
    return yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))


def parent_of(document, field):
    *parents, key = field.split(".")
    for part in parents:
        document = document[part]
    return document, key


def changed(field, value, document=None):
    document = template() if document is None else document
    parent, key = parent_of(document, field)
    parent[key] = value
    return document


def removed(field, document=None):
    document = template() if document is None else document
    parent, key = parent_of(document, field)
    del parent[key]
    return document


def write(tmp_path, content, name="criteria.yaml"):
    path = tmp_path / name
    if isinstance(content, dict):
        content = yaml.safe_dump(content, allow_unicode=True, sort_keys=False)
    path.write_text(content, encoding="utf-8")
    return path


def file_error(path):
    with pytest.raises(CriteriaFileError) as excinfo:
        load_criteria(path)
    return excinfo.value


def assert_file_error(error, path, field, reason):
    assert error.path == Path(path)
    assert error.field == field
    assert error.reason == reason
    message = str(error)
    assert str(path) in message
    assert reason in message
    if field is not None:
        assert field in message
    if reason not in CHAINED_REASONS:
        assert error.__cause__ is None


def assert_modalities(values, expected):
    assert values == expected
    assert all(type(value) is Modality for value in values)


def test_example_template_loads():
    criteria = load_criteria(EXAMPLE)
    assert isinstance(criteria, Criteria)
    assert criteria.daily_limits.max_searches == 3
    assert criteria.accepted_languages == ("Español", "Inglés")
    assert criteria.preferences.desired_seniority is Seniority.MID
    assert_modalities(criteria.searches.modality, (Modality.REMOTE,))
    assert criteria.exclusions.required_languages == ()
    assert criteria.rules.trust_signals == tuple(TrustSignal)
    assert all(type(signal) is TrustSignal for signal in criteria.rules.trust_signals)


def test_default_path_is_working_directory(tmp_path, monkeypatch):
    write(tmp_path, changed("daily_limits.max_searches", 5))
    monkeypatch.chdir(tmp_path)
    assert load_criteria().daily_limits.max_searches == 5


@pytest.mark.parametrize("section", ["searches", "preferences"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("hybrid", (Modality.HYBRID,), id="suelto"),
        pytest.param(
            ["on_site", "remote", "hybrid"],
            (Modality.ON_SITE, Modality.REMOTE, Modality.HYBRID),
            id="lista",
        ),
    ],
)
def test_modality_single_or_list(tmp_path, section, value, expected):
    path = write(tmp_path, changed(f"{section}.modality", value))
    assert_modalities(getattr(load_criteria(path), section).modality, expected)


def test_missing_file_fails(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    error = file_error("ausente.yaml")
    assert_file_error(error, "ausente.yaml", None, "not_found")
    assert not error.path.is_absolute()
    assert str(tmp_path) not in str(error)
    assert isinstance(error.__cause__, FileNotFoundError)


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(
            "searches:\n  titles: [Backend Developer\nrules: 1\n", id="sintaxis"
        ),
        pytest.param("searches: !!python/name:builtins.print\n", id="etiqueta-python"),
    ],
)
def test_invalid_yaml_fails(tmp_path, content):
    path = write(tmp_path, content)
    error = file_error(path)
    assert_file_error(error, path, None, "invalid_yaml")
    assert isinstance(error.__cause__, yaml.YAMLError)


def test_unreadable_path_fails(tmp_path):
    error = file_error(tmp_path)
    assert_file_error(error, tmp_path, None, "unreadable")
    assert isinstance(error.__cause__, OSError)
    assert not isinstance(error.__cause__, FileNotFoundError)


def test_non_utf8_file_fails(tmp_path):
    path = tmp_path / "criteria.yaml"
    path.write_bytes("searches:\n  locations:\n    - España\n".encode("latin-1"))
    error = file_error(path)
    assert_file_error(error, path, None, "invalid_yaml")
    assert isinstance(error.__cause__, UnicodeDecodeError)


@pytest.mark.parametrize(
    "field",
    [
        "accepted_languages",
        "rules",
        "daily_limits.max_searches",
        "searches.modality",
        "scoring.rubric.company_size",
        "preferences.company_trust.accepts_reposts",
        "preferences.desired_seniority",
    ],
)
def test_missing_field_fails(tmp_path, field):
    path = write(tmp_path, removed(field))
    assert_file_error(file_error(path), path, field, "missing")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("daily_limits.max_searches", "tres", id="texto-en-entero"),
        pytest.param("daily_limits.max_offers_opened", True, id="booleano-en-entero"),
        pytest.param("scoring.fit_threshold", 70.5, id="decimal-en-entero"),
        pytest.param(
            "rules.missing_salary_does_not_penalize", 1, id="entero-en-booleano"
        ),
        pytest.param(
            "preferences.company_trust.accepts_reposts", "no", id="texto-en-booleano"
        ),
        pytest.param("exclusions.required_languages", None, id="null-en-lista"),
        pytest.param("searches.locations", "España", id="texto-suelto-en-lista"),
        pytest.param(
            "searches.titles", ["Backend Developer", 3], id="numero-en-lista-de-texto"
        ),
        pytest.param("accepted_languages", ["Español", None], id="null-en-idiomas"),
        pytest.param("searches.modality", 1, id="numero-en-modalidad"),
        pytest.param("preferences.modality", ["remote", 2], id="numero-en-modalidades"),
        pytest.param("rules.trust_signals", "repost", id="texto-suelto-en-senales"),
        pytest.param("preferences.desired_seniority", 3, id="numero-en-seniority"),
        pytest.param("daily_limits", [3, 30, 3], id="seccion-que-no-es-mapeo"),
        pytest.param("scoring.rubric", 100, id="subseccion-que-no-es-mapeo"),
        pytest.param(None, "", id="fichero-vacio"),
        pytest.param(None, "- searches\n- rules\n", id="raiz-lista"),
        pytest.param(None, "criterios\n", id="raiz-texto"),
    ],
)
def test_wrong_type_fails(tmp_path, field, value):
    path = write(tmp_path, value if field is None else changed(field, value))
    assert_file_error(file_error(path), path, field, "wrong_type")


@pytest.mark.parametrize(
    "field",
    [
        "max_offer_age_days",
        "daily_limits.max_applications",
        "preferences.company_trust.requires_remote",
    ],
)
def test_unknown_key_fails(tmp_path, field):
    path = write(tmp_path, changed(field, 1))
    assert_file_error(file_error(path), path, field, "unknown_key")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("searches.modality", "anywhere", id="modalidad-suelta"),
        pytest.param(
            "preferences.modality", ["remote", "anywhere"], id="modalidad-en-lista"
        ),
        pytest.param("searches.modality", "unknown", id="unknown-suelto"),
        pytest.param("preferences.modality", ["unknown"], id="unknown-en-lista"),
        pytest.param("rules.trust_signals", ["verified_page", "glassdoor"], id="senal"),
        pytest.param("preferences.desired_seniority", "principal", id="seniority"),
    ],
)
def test_unknown_value_fails(tmp_path, field, value):
    path = write(tmp_path, changed(field, value))
    assert_file_error(file_error(path), path, field, "unknown_value")


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        pytest.param(
            "scoring.rubric.salary", 20, "scoring.rubric.sum", id="pesos-sin-100"
        ),
        pytest.param(
            "accepted_languages",
            ["Español", "Klingon"],
            "criteria.accepted_languages.unknown",
            id="idioma-desconocido",
        ),
    ],
)
def test_domain_rule_failure_keeps_code(tmp_path, field, value, code):
    path = write(tmp_path, changed(field, value))
    with pytest.raises(DomainError) as excinfo:
        load_criteria(path)
    error = excinfo.value
    assert error.code == code
    assert error.kind is ErrorKind.VALIDATION
    assert any(str(path) in note for note in error.__notes__)


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(
            changed("daily_limits.max_searches", MARKER), id="tipo-incorrecto"
        ),
        pytest.param(changed("searches.titles", [MARKER, 3]), id="lista-de-texto"),
        pytest.param(changed("searches.modality", MARKER), id="modalidad"),
        pytest.param(f"searches: {MARKER}: x\n", id="sintaxis"),
        pytest.param(changed("accepted_languages", [MARKER]), id="regla-del-dominio"),
    ],
)
def test_error_has_no_file_values(tmp_path, content):
    path = write(tmp_path, content)
    with pytest.raises((CriteriaFileError, DomainError)) as excinfo:
        load_criteria(path)
    error = excinfo.value
    assert MARKER not in str(error)
    assert all(MARKER not in note for note in getattr(error, "__notes__", []))


def test_first_failure_is_reported(tmp_path):
    document = changed("searches.modality", "anywhere")
    changed("rules.trust_signals", "repost", document)
    removed("daily_limits.max_searches", document)
    path = write(tmp_path, document)
    assert_file_error(file_error(path), path, "searches.modality", "unknown_value")
