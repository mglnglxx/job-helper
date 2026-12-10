from dataclasses import replace
from traceback import format_exception
from unittest.mock import Mock

import pytest

from job_helper.application.ports import RememberedOffer
from job_helper.application.prepare_cover_letter import (
    CoverLetterProfileError,
    PrepareCoverLetter,
    make_prepare_cover_letter,
)
from job_helper.domain.application_cv import MasterCv
from job_helper.domain.cover_letter import CoverLetterDraft
from job_helper.infrastructure.storage.cover_letter_files import (
    CoverLetterFileError,
    CoverLetterFiles,
)
from job_helper.infrastructure.storage.cv_file import CvFileError
from job_helper.shared.errors import DomainError

OFFER = RememberedOffer(
    "123",
    "Analista de datos",
    "Estudio Bruma",
    "https://linkedin.example/jobs/123",
    "Buscamos a alguien para el equipo de datos del producto.",
)
ENGLISH_OFFER = replace(
    OFFER,
    title="Editorial Designer",
    description="Our team is hiring for the editorial design role.",
)
UNDETERMINED_OFFER = replace(OFFER, title="UI UX", description="Figma API SDK")
MASTER = MasterCv(
    "Inés Prueba",
    "Analista",
    "ines@example.test",
    ("Mantuve 8 catálogos con el equipo de datos.",),
    (),
    (),
    (),
)
PROFILE = "Preparé 7 informes con diseño e ingeniería."
ADAPTED = "Reduje la latencia un 15% con el equipo de datos."
VALID_DRAFT = CoverLetterDraft(
    "es",
    "Hola, equipo de Estudio Bruma",
    (
        "Trabajé para el equipo de datos del producto.",
        "Preparé 7 informes con el equipo de diseño e ingeniería.",
        "Puedo contarles el proyecto en una llamada.",
    ),
)
ENGLISH_DRAFT = CoverLetterDraft(
    "en",
    "Dear Estudio Bruma team",
    (
        "I tested The Last of Us with Estudio Bruma.",
        "I used Figma.",
        "I built a menu for Into the Breach.",
    ),
)
PROSE_WITH_UNDETERMINED_LANGUAGE = ("Figma", "Hice QA.", "Google Cloud Run")
PREVIOUS = "Carta anterior con cambios manuales.\n"
REPLACEMENT_REQUIRED = "cover_letter.draft.replacement_required"


@pytest.fixture
def ports(tmp_path):
    root = tmp_path / "data" / "applications"
    letters = CoverLetterFiles(root=root)
    (root / OFFER.linkedin_id).mkdir(parents=True)
    (root / OFFER.linkedin_id / "cv.html").write_text(
        f'<h1>Firma de la copia</h1><p>{ADAPTED}</p><p class="contact">copia@example.test</p>',
        encoding="utf-8",
    )
    return {
        "memory": Mock(find_offer=Mock(return_value=OFFER)),
        "cv_source": Mock(read_cv=Mock(return_value=MASTER)),
        "profile_source": Mock(
            read_profile=Mock(
                return_value=f"{PROFILE}\nperfil@example.test\nhttps://perfil.example/",
            ),
        ),
        "published_cv": letters,
        "generator": Mock(generate_cover_letter=Mock(return_value=VALID_DRAFT)),
        "letters": letters,
    }


def test_saves_letter_in_offer_directory_with_the_master_signature(ports, tmp_path):
    draft = replace(
        VALID_DRAFT,
        paragraphs=(ADAPTED, *VALID_DRAFT.paragraphs[1:]),
    )
    ports["generator"].generate_cover_letter.return_value = draft

    result = make_prepare_cover_letter(**ports)(PrepareCoverLetter(OFFER.linkedin_id))

    assert result.path == tmp_path / "data/applications/123/cover_letter.md"
    assert result.linkedin_id == OFFER.linkedin_id
    assert result.path.read_text(encoding="utf-8") == result.markdown
    assert result.markdown.strip().split("\n\n") == [
        draft.greeting,
        *draft.paragraphs,
        MASTER.name,
    ]
    ports["memory"].find_offer.assert_called_once_with(OFFER.linkedin_id)
    generator = ports["generator"].generate_cover_letter
    generator.assert_called_once()
    request = generator.call_args.args[0]
    assert (request.title, request.company, request.description) == (
        OFFER.title,
        OFFER.company,
        OFFER.description,
    )
    assert request.profile.strip() == PROFILE
    assert request.cv == ADAPTED
    assert request.corrections == ()


@pytest.mark.parametrize(
    "offer,draft",
    [
        (
            OFFER,
            replace(
                VALID_DRAFT,
                paragraphs=(
                    "Simplifiqué flujos de «I have no mouth, and I must scream».",
                    "Probé prototipos en Figma.",
                    "Les mostraré mis pruebas en Playwright.",
                ),
            ),
        ),
        (
            ENGLISH_OFFER,
            replace(
                ENGLISH_DRAFT,
                paragraphs=(
                    "I tested “Me interesa el futuro del equipo” with Estudio Bruma.",
                    *ENGLISH_DRAFT.paragraphs[1:],
                ),
            ),
        ),
        (UNDETERMINED_OFFER, ENGLISH_DRAFT),
        (
            UNDETERMINED_OFFER,
            replace(VALID_DRAFT, paragraphs=PROSE_WITH_UNDETERMINED_LANGUAGE),
        ),
    ],
    ids=[
        "spanish",
        "english",
        "undetermined-offer-and-english-prose",
        "undetermined-offer-and-prose-language",
    ],
)
def test_saves_a_letter_when_body_language_passes_validation(ports, offer, draft):
    ports["memory"].find_offer.return_value = offer
    ports["generator"].generate_cover_letter.return_value = draft

    result = make_prepare_cover_letter(**ports)(PrepareCoverLetter(offer.linkedin_id))

    assert result.path.read_text(encoding="utf-8").strip().split("\n\n") == [
        draft.greeting,
        *draft.paragraphs,
        MASTER.name,
    ]


@pytest.mark.parametrize(
    "offer,draft",
    [
        (
            OFFER,
            replace(
                VALID_DRAFT,
                paragraphs=(
                    "I shipped tools",
                    "I reduced friction",
                    "I coordinated releases",
                ),
            ),
        ),
        (
            ENGLISH_OFFER,
            replace(
                ENGLISH_DRAFT,
                paragraphs=(
                    "Me interesa liderar diseño editorial en Estudio Bruma. Mejoré procesos internos.",
                    "Automaticé informes diarios. Simplifiqué procesos repetitivos.",
                    "Unifiqué diseño e ingeniería. Puedo explicar cómo colaboramos.",
                ),
            ),
        ),
        (OFFER, replace(VALID_DRAFT, paragraphs=PROSE_WITH_UNDETERMINED_LANGUAGE)),
        (UNDETERMINED_OFFER, replace(VALID_DRAFT, paragraphs=ENGLISH_DRAFT.paragraphs)),
        (UNDETERMINED_OFFER, replace(ENGLISH_DRAFT, paragraphs=VALID_DRAFT.paragraphs)),
    ],
    ids=[
        "english-body",
        "spanish-body",
        "undetermined-prose",
        "undetermined-offer-with-english-body",
        "undetermined-offer-with-spanish-body",
    ],
)
def test_rejects_body_language_mismatch_before_publication(ports, offer, draft):
    ports["memory"].find_offer.return_value = offer
    ports["generator"].generate_cover_letter.return_value = draft

    with pytest.raises(DomainError) as error:
        make_prepare_cover_letter(**ports)(PrepareCoverLetter(offer.linkedin_id))

    assert error.value.code == "cover_letter.draft.invalid_cover_letter"
    assert not ports["letters"].has_cover_letter(offer.linkedin_id)


@pytest.mark.parametrize(
    "offer",
    [ENGLISH_OFFER, UNDETERMINED_OFFER],
    ids=["english-offer", "undetermined-offer"],
)
@pytest.mark.parametrize(
    "paragraphs",
    [
        ("The Last of Us", "Journey to the Savage Planet", "Into the Breach"),
        ("*The last of us*", "«JOURNEY TO THE SAVAGE PLANET»", "**into the breach**"),
        ("«I have no mouth, and I must scream»", "Figma", "Google Cloud Run"),
        ("I, Robot", "SAML SSO", "REST API SDK"),
    ],
    ids=[
        "titles",
        "formatted-titles",
        "quoted-first-person-title",
        "names-and-acronyms",
    ],
)
def test_does_not_publish_a_body_without_first_person_prose(ports, offer, paragraphs):
    ports["memory"].find_offer.return_value = offer
    generator = ports["generator"].generate_cover_letter
    generator.return_value = replace(ENGLISH_DRAFT, paragraphs=paragraphs)

    with pytest.raises(DomainError) as error:
        make_prepare_cover_letter(**ports)(PrepareCoverLetter(offer.linkedin_id))

    assert error.value.code == "cover_letter.draft.invalid_cover_letter"
    generator.assert_called_once()
    assert not ports["letters"].has_cover_letter(offer.linkedin_id)


def test_uses_master_cv_and_its_figures_when_adapted_cv_is_absent(ports, tmp_path):
    (tmp_path / "data/applications/123/cv.html").unlink()
    draft = replace(
        VALID_DRAFT,
        paragraphs=(MASTER.summary[0], *VALID_DRAFT.paragraphs[1:]),
    )
    ports["generator"].generate_cover_letter.return_value = draft

    result = make_prepare_cover_letter(**ports)(PrepareCoverLetter(OFFER.linkedin_id))

    request = ports["generator"].generate_cover_letter.call_args.args[0]
    assert MASTER.summary[0] in request.cv
    assert MASTER.contact not in request.cv
    assert request.profile.strip() == PROFILE
    assert result.path.is_file()
    assert MASTER.name in result.markdown


def test_rejects_a_figure_from_master_cv_when_the_adapted_cv_is_used(ports):
    ports["generator"].generate_cover_letter.return_value = replace(
        VALID_DRAFT,
        paragraphs=(MASTER.summary[0], *VALID_DRAFT.paragraphs[1:]),
    )

    with pytest.raises(DomainError) as error:
        make_prepare_cover_letter(**ports)(PrepareCoverLetter(OFFER.linkedin_id))

    assert error.value.code == "cover_letter.draft.invalid_cover_letter"
    assert not ports["letters"].has_cover_letter(OFFER.linkedin_id)


def test_rejects_bad_offer_id_before_lookup_or_generation(ports):
    with pytest.raises(DomainError) as error:
        make_prepare_cover_letter(**ports)(PrepareCoverLetter("../123"))

    assert error.value.code == "cover_letter.linkedin_id.invalid_offer_id"
    ports["memory"].find_offer.assert_not_called()
    ports["cv_source"].read_cv.assert_not_called()
    ports["generator"].generate_cover_letter.assert_not_called()


def test_checks_that_offer_is_still_in_memory_before_generation(ports):
    ports["memory"].find_offer.return_value = None

    with pytest.raises(DomainError) as error:
        make_prepare_cover_letter(**ports)(PrepareCoverLetter(OFFER.linkedin_id))

    assert error.value.code == "cover_letter.linkedin_id.offer_not_in_memory"
    ports["memory"].find_offer.assert_called_once_with(OFFER.linkedin_id)
    ports["cv_source"].read_cv.assert_not_called()
    ports["generator"].generate_cover_letter.assert_not_called()
    assert not ports["letters"].has_cover_letter(OFFER.linkedin_id)


@pytest.mark.parametrize(
    "source,error_type,reason",
    [
        ("master", CvFileError, "unreadable"),
        ("adapted", CoverLetterFileError, "adapted_cv_unreadable"),
        ("profile", CoverLetterProfileError, "profile_unreadable"),
    ],
)
def test_stops_before_generation_when_a_source_is_unreadable(
    ports, tmp_path, source, error_type, reason
):
    private_marker = "valor privado ficticio"
    if source == "master":
        ports["cv_source"].read_cv.side_effect = CvFileError(reason)
    elif source == "adapted":
        (tmp_path / "data/applications/123/cv.html").write_bytes(b"\xff")
    else:
        ports["profile_source"].read_profile.side_effect = OSError(private_marker)

    with pytest.raises(error_type) as error:
        make_prepare_cover_letter(**ports)(PrepareCoverLetter(OFFER.linkedin_id))

    assert error.value.reason == reason
    assert private_marker not in "".join(format_exception(error.value))
    ports["generator"].generate_cover_letter.assert_not_called()
    assert not ports["letters"].has_cover_letter(OFFER.linkedin_id)


@pytest.mark.parametrize("confirm", [False, True])
def test_replaces_existing_letter_only_with_confirmation(ports, confirm):
    path = ports["letters"].publish_cover_letter(
        OFFER.linkedin_id, PREVIOUS, replace_existing=False
    )
    prepare = make_prepare_cover_letter(**ports)
    command = PrepareCoverLetter(OFFER.linkedin_id, replace_existing=confirm)

    if confirm:
        result = prepare(command)

        assert path.read_text(encoding="utf-8") == result.markdown
        assert VALID_DRAFT.paragraphs[0] in result.markdown
        ports["generator"].generate_cover_letter.assert_called_once()
    else:
        with pytest.raises(DomainError) as error:
            prepare(command)

        assert error.value.code == REPLACEMENT_REQUIRED
        assert path.read_text(encoding="utf-8") == PREVIOUS
        ports["generator"].generate_cover_letter.assert_not_called()


@pytest.mark.parametrize("persists", [False, True])
def test_retries_once_with_identified_vetoes_and_preserves_previous_letter_if_invalid(
    ports, persists
):
    path = ports["letters"].publish_cover_letter(
        OFFER.linkedin_id, PREVIOUS, replace_existing=False
    )
    draft_with_vetoes = replace(
        VALID_DRAFT,
        paragraphs=(
            "Les escribo para hablar del catálogo — trabajé con ustedes.",
            *VALID_DRAFT.paragraphs[1:],
        ),
    )
    generator = ports["generator"].generate_cover_letter
    generator.side_effect = [
        draft_with_vetoes,
        draft_with_vetoes if persists else VALID_DRAFT,
    ]
    prepare = make_prepare_cover_letter(**ports)
    command = PrepareCoverLetter(OFFER.linkedin_id, replace_existing=True)

    if persists:
        with pytest.raises(DomainError) as error:
            prepare(command)

        assert error.value.code == "cover_letter.draft.invalid_cover_letter"
        assert path.read_text(encoding="utf-8") == PREVIOUS
    else:
        result = prepare(command)

        assert path.read_text(encoding="utf-8") == result.markdown
        assert VALID_DRAFT.paragraphs[0] in result.markdown

    first, second = [call.args[0] for call in generator.call_args_list]
    assert first.corrections == ()
    assert replace(second, corrections=()) == first
    assert any("les escribo para" in item.casefold() for item in second.corrections)
    assert any("—" in item for item in second.corrections)


@pytest.mark.parametrize(
    "company,greeting,signature",
    [
        ("Estudio — Bruma", "Hola, equipo de Estudio — Bruma", MASTER.name),
        ("Estudio — Bruma", "Hola, equipo de la empresa", MASTER.name),
        (OFFER.company, VALID_DRAFT.greeting, "Inés — Prueba"),
    ],
    ids=["required-greeting", "generic-greeting", "required-signature"],
)
def test_rejects_unrepairable_dash_or_generic_greeting_before_publication(
    ports, tmp_path, company, greeting, signature
):
    ports["memory"].find_offer.return_value = replace(OFFER, company=company)
    ports["cv_source"].read_cv.return_value = replace(MASTER, name=signature)
    generator = ports["generator"].generate_cover_letter
    generator.return_value = replace(VALID_DRAFT, greeting=greeting)

    with pytest.raises(DomainError) as error:
        make_prepare_cover_letter(**ports)(PrepareCoverLetter(OFFER.linkedin_id))

    assert error.value.code == "cover_letter.draft.invalid_cover_letter"
    generator.assert_called_once()
    assert not list((tmp_path / "data" / "applications").rglob("cover_letter.md"))


def test_requests_confirmation_if_first_letter_arrives_during_generation(
    ports, tmp_path
):
    other_writer = CoverLetterFiles(root=tmp_path / "data" / "applications")

    def generate_while_other_request_publishes(_request):
        other_writer.publish_cover_letter(
            OFFER.linkedin_id, PREVIOUS, replace_existing=False
        )
        return VALID_DRAFT

    ports[
        "generator"
    ].generate_cover_letter.side_effect = generate_while_other_request_publishes

    with pytest.raises(DomainError) as error:
        make_prepare_cover_letter(**ports)(PrepareCoverLetter(OFFER.linkedin_id))

    assert error.value.code == REPLACEMENT_REQUIRED
    path = tmp_path / "data/applications/123/cover_letter.md"
    assert path.read_text(encoding="utf-8") == PREVIOUS
    ports["generator"].generate_cover_letter.assert_called_once()


@pytest.mark.parametrize(
    "offer,draft,language",
    [
        (OFFER, VALID_DRAFT, "es"),
        (ENGLISH_OFFER, ENGLISH_DRAFT, "en"),
        (UNDETERMINED_OFFER, ENGLISH_DRAFT, "en"),
    ],
    ids=["spanish-offer", "english-offer-with-spanish-profile", "undetermined-offer"],
)
def test_asks_for_the_letter_in_the_offer_language(ports, offer, draft, language):
    ports["memory"].find_offer.return_value = offer
    ports["generator"].generate_cover_letter.return_value = draft

    make_prepare_cover_letter(**ports)(PrepareCoverLetter(offer.linkedin_id))

    request = ports["generator"].generate_cover_letter.call_args.args[0]
    assert request.language == language
