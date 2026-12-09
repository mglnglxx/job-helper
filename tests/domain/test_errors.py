import pytest

from job_helper.domain.errors import domain_error, fail
from job_helper.shared.errors import DomainError, ErrorKind

CATALOG = [
    ("scoring.rubric", "sum", "scoring", "rubric"),
    ("criteria.accepted_languages", "unknown", "criteria", "accepted_languages"),
]


@pytest.mark.parametrize(("label", "reason", "entity", "field"), CATALOG)
def test_factory_builds_catalog_error(label, reason, entity, field):
    cause = KeyError("origen")

    error = domain_error(label, reason, cause)

    assert isinstance(error, DomainError)
    assert error.kind is ErrorKind.VALIDATION
    assert error.code == f"{label}.{reason}"
    assert error.entity == entity
    assert error.field == field
    assert error.__cause__ is cause
    assert error.message
    assert label in error.message
    assert str(error) == error.message
    assert domain_error(label, reason).message == error.message
    assert domain_error(label, reason).__cause__ is None

    with pytest.raises(DomainError) as raised:
        fail(label, reason, cause)
    assert raised.value.code == error.code
    assert raised.value.message == error.message
    assert raised.value.__cause__ is cause


@pytest.mark.parametrize(
    ("label", "reason"),
    [
        ("scoring.weights", "sum"),
        ("scoring.rubric", "missing"),
        ("offer.title", "unknown"),
        ("criteria.accepted_languages", "sum.extra"),
    ],
)
def test_factory_rejects_unknown_label_or_reason(label, reason):
    with pytest.raises(ValueError) as raised:
        domain_error(label, reason)
    assert not isinstance(raised.value, DomainError)

    with pytest.raises(ValueError) as raised:
        fail(label, reason)
    assert not isinstance(raised.value, DomainError)


@pytest.mark.parametrize(
    "reason", ["locked", "captcha", "unusual_activity", "session_closed"]
)
def test_factory_builds_conflict_errors(reason):
    error = domain_error("run.emergency_stop", reason)

    assert error.kind is ErrorKind.CONFLICT
    assert error.code == f"run.emergency_stop.{reason}"
    assert error.entity == "run"
    assert error.field == "emergency_stop"
    assert "run.emergency_stop" in error.message


@pytest.mark.parametrize(
    ("label", "reason", "kind", "entity", "field"),
    [
        (
            "application.linkedin_id",
            "not_tracked",
            ErrorKind.NOT_FOUND,
            "application",
            "linkedin_id",
        ),
        (
            "application.stage",
            "backwards",
            ErrorKind.CONFLICT,
            "application",
            "stage",
        ),
    ],
)
def test_factory_builds_tracking_errors(label, reason, kind, entity, field):
    error = domain_error(label, reason)

    assert error.kind is kind
    assert error.code == f"{label}.{reason}"
    assert error.entity == entity
    assert error.field == field
    assert label in error.message


def test_factory_builds_offer_not_in_memory_error():
    error = domain_error("application_brief.linkedin_id", "offer_not_in_memory")

    assert error.kind is ErrorKind.NOT_FOUND
    assert error.code == "application_brief.linkedin_id.offer_not_in_memory"
    assert error.entity == "application_brief"
    assert error.field == "linkedin_id"
    assert "application_brief.linkedin_id" in error.message
