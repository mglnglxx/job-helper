from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call

import pytest

from job_helper.application.ports import BriefRequest, RememberedOffer
from job_helper.application.prepare_application_brief import (
    PrepareApplicationBrief,
    make_prepare_application_brief,
)
from job_helper.domain.application_brief import ApplicationBrief, BriefContent
from job_helper.domain.application_tracking import start_tracking
from job_helper.infrastructure.ai.ollama_brief_generator import BriefGeneratorError
from job_helper.infrastructure.storage.application_brief_store import (
    SqliteApplicationBriefStore,
)
from job_helper.infrastructure.storage.profile_file import ProfileFileError
from job_helper.shared.errors import DomainError

NOW = datetime(2026, 12, 9, 10, tzinfo=UTC)
ID = "123"
COMMAND = PrepareApplicationBrief(ID)
PROFILE = "MARCA-PERFIL-43"
DESCRIPTION = "MARCA-DESCRIPCIÓN-43"
CONTENT = BriefContent(("Puesto",), ("Experiencia",), ("Pregunta",), ("Tarea",))
TRACKED = start_tracking(
    linkedin_id=ID,
    title="Título guardado",
    company="Empresa guardada",
    url="https://example.test/123",
    now=NOW,
)


@pytest.fixture
def ports():
    doubles = Mock()
    doubles.applications.find.return_value = TRACKED
    doubles.briefs.find.return_value = None
    doubles.memory.find_offer.return_value = RememberedOffer(
        ID,
        "Puesto en memoria",
        "Empresa en memoria",
        "https://example.test",
        DESCRIPTION,
    )
    doubles.profile_source.read_profile.return_value = PROFILE
    doubles.generator.generate.return_value = CONTENT
    doubles.clock.return_value = NOW
    return doubles


def use_case(ports, *, briefs=None):
    return make_prepare_application_brief(
        applications=ports.applications,
        briefs=ports.briefs if briefs is None else briefs,
        memory=ports.memory,
        profile_source=ports.profile_source,
        generator=ports.generator,
        clock=ports.clock,
    )


def test_untracked_id_fails_before_memory(ports):
    ports.applications.find.return_value = None

    with pytest.raises(DomainError) as raised:
        use_case(ports)(COMMAND)

    assert raised.value.code == "application.linkedin_id.not_tracked"
    assert ports.mock_calls == [call.applications.find(ID)]


@pytest.mark.parametrize("include_remembered", [False, True])
def test_existing_tracked_brief_is_returned_after_forgetting(ports, include_remembered):
    generated_at = NOW - timedelta(days=1)
    ports.briefs.find.return_value = ApplicationBrief(ID, CONTENT, generated_at)
    ports.memory.find_offer.return_value = None

    prepared = use_case(ports)(
        PrepareApplicationBrief(ID, include_remembered=include_remembered)
    )

    assert prepared.generated is False
    assert prepared.generated_at == generated_at
    assert prepared.title == TRACKED.title
    assert prepared.role == CONTENT.role
    assert ports.mock_calls == [call.applications.find(ID), call.briefs.find(ID)]


@pytest.mark.parametrize(
    ("application", "include_remembered"), [(TRACKED, False), (None, True)]
)
def test_offer_not_in_memory_fails_before_profile_and_model(
    ports, application, include_remembered
):
    ports.applications.find.return_value = application
    ports.memory.find_offer.return_value = None

    with pytest.raises(DomainError) as raised:
        use_case(ports)(
            PrepareApplicationBrief(ID, include_remembered=include_remembered)
        )

    assert raised.value.code == "application_brief.linkedin_id.offer_not_in_memory"
    assert ports.mock_calls == [
        call.applications.find(ID),
        call.briefs.find(ID),
        call.memory.find_offer(ID),
    ]


def test_remembered_offer_prepares_and_reuses_brief_without_tracking(ports, tmp_path):
    ports.applications.find.return_value = None
    remembered = ports.memory.find_offer.return_value
    store = SqliteApplicationBriefStore(tmp_path / "offer-state.sqlite")
    prepare = use_case(ports, briefs=store)
    command = PrepareApplicationBrief(ID, include_remembered=True)

    prepared = prepare(command)
    cached = prepare(command)

    assert prepared.generated is True
    assert cached.generated is False
    assert prepared.generated_at == cached.generated_at == NOW
    assert (prepared.linkedin_id, prepared.title, prepared.company, prepared.url) == (
        remembered.linkedin_id,
        remembered.title,
        remembered.company,
        remembered.url,
    )
    assert cached.role == prepared.role == CONTENT.role
    assert store.find(ID) == ApplicationBrief(ID, CONTENT, NOW)
    assert ports.applications.mock_calls == [call.find(ID), call.find(ID)]
    ports.profile_source.read_profile.assert_called_once_with()
    ports.generator.generate.assert_called_once_with(
        BriefRequest(remembered.title, remembered.company, DESCRIPTION, PROFILE)
    )


@pytest.mark.parametrize("reason", ["not_found", "unreadable"])
def test_profile_error_stops_before_model(ports, tmp_path, reason):
    ports.profile_source.read_profile.side_effect = ProfileFileError(
        tmp_path / "profile.md", reason
    )

    with pytest.raises(ProfileFileError) as raised:
        use_case(ports)(COMMAND)

    assert raised.value.reason == reason
    ports.generator.generate.assert_not_called()
    ports.briefs.save.assert_not_called()


@pytest.mark.parametrize("description", [DESCRIPTION, ""])
def test_request_has_only_offer_and_profile(ports, description):
    ports.memory.find_offer.return_value = RememberedOffer(
        ID,
        "Puesto en memoria",
        "Empresa en memoria",
        "https://example.test",
        description,
    )
    request = BriefRequest(
        "Puesto en memoria", "Empresa en memoria", description, PROFILE
    )

    prepared = use_case(ports)(COMMAND)

    assert ports.mock_calls == [
        call.applications.find(ID),
        call.briefs.find(ID),
        call.memory.find_offer(ID),
        call.profile_source.read_profile(),
        call.generator.generate(request),
        call.clock(),
        call.briefs.save(ApplicationBrief(ID, CONTENT, NOW)),
    ]
    assert prepared.generated is True
    assert prepared.generated_at == NOW
    assert (prepared.linkedin_id, prepared.title, prepared.company, prepared.url) == (
        ID,
        TRACKED.title,
        TRACKED.company,
        TRACKED.url,
    )
    assert (
        prepared.role,
        prepared.pitch,
        prepared.interviews,
        prepared.preparation,
    ) == (
        CONTENT.role,
        CONTENT.pitch,
        CONTENT.interviews,
        CONTENT.preparation,
    )


def test_generator_error_saves_nothing(ports):
    error = BriefGeneratorError("invalid_response")
    ports.generator.generate.side_effect = error

    with pytest.raises(BriefGeneratorError) as raised:
        use_case(ports)(COMMAND)

    assert raised.value is error
    ports.clock.assert_not_called()
    ports.briefs.save.assert_not_called()


def test_profile_is_not_stored_logged_or_in_repr(ports, tmp_path, caplog):
    path = tmp_path / "offer-state.sqlite"
    store = SqliteApplicationBriefStore(path)

    with caplog.at_level("DEBUG"):
        use_case(ports, briefs=store)(COMMAND)

    request = ports.generator.generate.call_args.args[0]
    for private_text in (PROFILE, DESCRIPTION):
        assert private_text not in repr(request)
        assert private_text not in caplog.text
        assert private_text.encode() not in path.read_bytes()
    assert store.find(ID) == ApplicationBrief(ID, CONTENT, NOW)


def test_save_failure_allows_regeneration(ports, tmp_path, monkeypatch):
    store = SqliteApplicationBriefStore(tmp_path / "offer-state.sqlite")
    prepare = use_case(ports, briefs=store)
    with monkeypatch.context() as patch:
        patch.setattr(store, "save", Mock(side_effect=OSError("disk full")))
        with pytest.raises(OSError, match="disk full"):
            prepare(COMMAND)

    assert store.find(ID) is None
    assert prepare(COMMAND).generated is True
    assert ports.generator.generate.call_count == 2
    assert store.find(ID) == ApplicationBrief(ID, CONTENT, NOW)
