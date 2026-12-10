from dataclasses import replace

import pytest

from job_helper.domain.cover_letter import CoverLetterDraft, validate_cover_letter
from job_helper.shared.errors import DomainError

COMPANY = "Estudio Bruma"
GREETING = "Hola, equipo de Estudio Bruma"
OFFER = "Buscamos a alguien con experiencia para el equipo de datos del producto."
ENGLISH_OFFER = "Our team is hiring for the product role."
UNDETERMINED_OFFER = "Figma API SDK"
CV = "Reduje el tiempo de consulta un 15 %."
PROFILE = "Desarrollé 7 informes con el equipo de operaciones."
SIGNATURE = "Inés Prueba"
PARAGRAPHS = (
    "Preparé las consultas del catálogo para el equipo de datos.",
    "Reduje el tiempo de consulta un 15% y preparé 7 informes para operaciones.",
    "Trabajé con el equipo de diseño. Puedo contarles el proyecto en una llamada.",
)
DRAFT = CoverLetterDraft("es", GREETING, PARAGRAPHS)
SPANISH_BODY = (
    "Me interesa liderar diseño editorial en Estudio Bruma. Mejoré procesos internos.",
    "Automaticé informes diarios. Simplifiqué procesos repetitivos.",
    "Unifiqué diseño e ingeniería. Puedo explicar cómo colaboramos.",
)
ENGLISH_BODY = ("I shipped tools", "I reduced friction", "I coordinated releases")
SHORT_SPANISH_BODY = (
    "Probé The Last of Us en Figma.",
    "Puse orden en GitHub.",
    "Diseñé flujos para Into the Breach.",
)
PROSE_WITH_UNDETERMINED_LANGUAGE = ("Figma", "Hice QA.", "Google Cloud Run")
INVALID = "cover_letter.draft.invalid_cover_letter"


def validate(draft, **overrides):
    inputs = {
        "company": COMPANY,
        "offer": OFFER,
        "cv": CV,
        "profile": PROFILE,
        "signature": SIGNATURE,
    }
    return validate_cover_letter(draft, **(inputs | overrides))


def test_accepts_counts_from_either_source_and_normalizes_quantity_spacing():
    assert validate(DRAFT) == ()


def test_accepts_four_paragraphs_in_english_with_the_exact_company_greeting():
    draft = CoverLetterDraft(
        "en",
        "Dear Estudio Bruma team",
        (
            "I worked on the catalog for our design team with Figma and Storybook.",
            "I built 7 reports and shared them with the account team.",
            "I worked with the product designers and wrote the tests in TypeScript.",
            "I can talk about this work with your team.",
        ),
    )

    assert validate(draft, offer=ENGLISH_OFFER) == ()


@pytest.mark.parametrize("total_words", [250, 251])
def test_word_limit_includes_greeting_and_signature(total_words):
    remaining = total_words - len(f"{GREETING} {SIGNATURE}".split()) - 2
    draft = replace(DRAFT, paragraphs=("Trabajé " * remaining, "Creé.", "Llamaré."))

    if total_words == 250:
        assert validate(draft) == ()
    else:
        with pytest.raises(DomainError) as error:
            validate(draft)
        assert error.value.code == INVALID


@pytest.mark.parametrize(
    "paragraphs",
    [
        PARAGRAPHS[:2],
        (*PARAGRAPHS, "Llamaré.", "Gracias."),
        (*PARAGRAPHS[:2], "  "),
        (*PARAGRAPHS[:2], "Trabajé con ellos.\n\nPuedo contarles el proyecto."),
    ],
)
def test_requires_three_or_four_nonempty_body_paragraphs(paragraphs):
    with pytest.raises(DomainError) as error:
        validate(replace(DRAFT, paragraphs=paragraphs))

    assert error.value.code == INVALID


@pytest.mark.parametrize(
    "language,greeting",
    [
        ("es", "Hola, equipo de Ana Ficticia"),
        ("es", "Hola, Ana Ficticia"),
        ("es", "Hola equipo de Estudio Bruma"),
        ("es", "Hola, equipo de Estudio Bruma:"),
        ("en", "Dear Sam Example"),
        ("fr", GREETING),
    ],
)
def test_requires_the_exact_company_greeting_in_a_supported_language(
    language, greeting
):
    with pytest.raises(DomainError) as error:
        validate(replace(DRAFT, language=language, greeting=greeting))

    assert error.value.code == INVALID


def test_rejects_correctly_declared_draft_when_the_offer_uses_the_other_language():
    with pytest.raises(DomainError) as error:
        validate(DRAFT, offer="Our team is hiring for the role with our product team.")

    assert error.value.code == INVALID


@pytest.mark.parametrize(
    "offer,draft",
    [
        (
            OFFER,
            replace(
                DRAFT,
                paragraphs=(
                    "I documented the product for the account team.",
                    "I built reports and shared them with our engineers.",
                    "I can talk about this work with your team.",
                ),
            ),
        ),
        (OFFER, replace(DRAFT, paragraphs=ENGLISH_BODY)),
        (
            ENGLISH_OFFER,
            CoverLetterDraft("en", "Dear Estudio Bruma team", SPANISH_BODY),
        ),
        (
            ENGLISH_OFFER,
            CoverLetterDraft(
                "en",
                "Dear Estudio Bruma team",
                SHORT_SPANISH_BODY,
            ),
        ),
    ],
    ids=[
        "full-english-body",
        "short-english-body",
        "full-spanish-body",
        "short-spanish-body",
    ],
)
def test_rejects_body_in_a_different_language_from_its_declaration_and_offer(
    offer, draft
):
    with pytest.raises(DomainError) as error:
        validate(draft, offer=offer)

    assert error.value.code == INVALID


@pytest.mark.parametrize(
    "offer",
    [ENGLISH_OFFER, UNDETERMINED_OFFER],
    ids=["english-offer", "undetermined-offer"],
)
@pytest.mark.parametrize(
    "paragraphs",
    [
        ("The Last of Us", "Journey to the Savage Planet", "Into the Breach"),
        (
            "*the last of us*",
            "«JOURNEY TO THE SAVAGE PLANET»",
            "**Into The Breach**",
        ),
        ("«I have no mouth, and I must scream»", "Figma", "Google Cloud Run"),
        ("I, Robot", "SAP", "Google Cloud Run"),
        ("CI/CD", "SAML SSO", "REST API SDK"),
    ],
    ids=[
        "titles",
        "formatted-titles",
        "quoted-first-person-title",
        "names-and-acronyms",
        "acronyms",
    ],
)
def test_rejects_body_without_first_person_prose(offer, paragraphs):
    draft = CoverLetterDraft("en", "Dear Estudio Bruma team", paragraphs)

    with pytest.raises(DomainError) as error:
        validate(draft, offer=offer)

    assert error.value.code == INVALID


def test_rejects_prose_of_undetermined_language_when_the_offer_language_is_known():
    draft = replace(DRAFT, paragraphs=PROSE_WITH_UNDETERMINED_LANGUAGE)

    with pytest.raises(DomainError) as error:
        validate(draft)

    assert error.value.code == INVALID


@pytest.mark.parametrize(
    "draft",
    [
        replace(DRAFT, paragraphs=SPANISH_BODY),
        CoverLetterDraft("en", "Dear Estudio Bruma team", ENGLISH_BODY),
        replace(DRAFT, paragraphs=PROSE_WITH_UNDETERMINED_LANGUAGE),
    ],
    ids=["spanish-prose", "english-prose", "undetermined-prose"],
)
def test_accepts_matching_or_undetermined_prose_when_the_offer_is_undetermined(draft):
    assert validate(draft, offer=UNDETERMINED_OFFER) == ()


@pytest.mark.parametrize(
    "draft",
    [
        replace(DRAFT, paragraphs=ENGLISH_BODY),
        CoverLetterDraft("en", "Dear Estudio Bruma team", SPANISH_BODY),
    ],
    ids=["english-body", "spanish-body"],
)
def test_rejects_body_that_disagrees_with_declaration_when_the_offer_is_undetermined(
    draft,
):
    with pytest.raises(DomainError) as error:
        validate(draft, offer=UNDETERMINED_OFFER)

    assert error.value.code == INVALID


@pytest.mark.parametrize(
    "offer,company,draft",
    [
        (
            OFFER,
            "North Design Studio",
            CoverLetterDraft(
                "es",
                "Hola, equipo de North Design Studio",
                SHORT_SPANISH_BODY,
            ),
        ),
        (
            ENGLISH_OFFER,
            "Casa del Río",
            CoverLetterDraft(
                "en",
                "Dear Casa del Río team",
                (
                    "I mapped flows for Casa del Río.",
                    "I prototyped menus for Journey to the Savage Planet in Figma.",
                    "I ran tests with Playwright.",
                ),
            ),
        ),
        (
            OFFER,
            COMPANY,
            replace(
                DRAFT,
                paragraphs=(
                    "Definí el flujo en Figma.",
                    "Elegí iconos de Into the Breach.",
                    "Subí el prototipo a GitHub.",
                ),
            ),
        ),
    ],
    ids=["spanish", "english", "spanish-past-tense"],
)
def test_accepts_brief_prose_with_company_product_and_technology_names(
    offer, company, draft
):
    assert validate(draft, offer=offer, company=company) == ()


def test_accepts_implicit_first_person_of_regular_ar_verb_in_past_tense():
    draft = replace(
        DRAFT,
        paragraphs=("Ensayé el flujo con el equipo de diseño.", "Figma", "GitHub"),
    )

    assert validate(draft) == ()


def test_accepts_implicit_first_person_of_regular_er_verb_in_past_tense():
    draft = replace(
        DRAFT,
        paragraphs=("Cosí los prototipos con el equipo de diseño.", "Figma", "GitHub"),
    )

    assert validate(draft) == ()


def test_accepts_implicit_first_person_of_regular_ir_verb_in_past_tense():
    draft = replace(
        DRAFT,
        paragraphs=("Pulí el prototipo con el equipo de diseño.", "Figma", "GitHub"),
    )

    assert validate(draft) == ()


def test_accepts_spanish_prose_with_english_product_and_technology_names():
    draft = replace(
        DRAFT,
        paragraphs=(
            "Preparé un catálogo para el equipo de diseño con Figma y Storybook.",
            "Reduje la latencia del panel con TypeScript y Google Cloud Run.",
            "Coordiné el lanzamiento con ingeniería. Puedo contarles el proceso.",
        ),
    )

    assert validate(draft) == ()


@pytest.mark.parametrize(
    "text",
    [
        "Reduje el tiempo de consulta un 16%.  Creé informes para operaciones.",
        "Reduje el tiempo de consulta un 15 minutos. Creé informes para operaciones.",
        "Trabajé con consultora@example.test para revisar el catálogo.",
        "Revisé el catálogo en https://portfolio.example/proyecto.",
        "Revisé el catálogo en portfolio.example.",
        "Revisé el catálogo en portfolio.fr/proyecto.",
    ],
)
def test_rejects_unfounded_quantities_and_contact_links(text):
    with pytest.raises(DomainError) as error:
        validate(replace(DRAFT, paragraphs=(text, *PARAGRAPHS[1:])))

    assert error.value.code == INVALID


def test_checks_numbers_in_the_greeting_against_the_cv_and_profile():
    draft = replace(DRAFT, greeting="Hola, equipo de Estudio 48")

    with pytest.raises(DomainError) as error:
        validate(draft, company="Estudio 48", offer=f"Estudio 48. {OFFER}")

    assert error.value.code == INVALID


@pytest.mark.parametrize(
    "expression",
    [
        "apasionado",
        "apasionadas",
        "entusiasmado",
        "entusiasmada",
        "motivado",
        "motivados",
        "dinámico",
        "dinámicas",
        "único",
        "únicas",
        "passionate",
        "excited",
        "thrilled",
        "dynamic",
        "unique",
        "perfect fit",
        "Les escribo para",
        "quedo a su disposición",
        "I am writing to",
        "I’m writing to",
        "thank you for your consideration",
    ],
)
def test_identifies_each_forbidden_expression(expression):
    draft = replace(DRAFT, paragraphs=(*PARAGRAPHS[:2], f"{expression}."))

    assert [correction.casefold() for correction in validate(draft)] == [
        expression.casefold()
    ]


@pytest.mark.parametrize(
    "text,form",
    [
        ("Preparé el catálogo — colaboré con el equipo.", "dash"),
        ("No preparé los informes, sino el catálogo.", "contrast"),
        ("Los informes no. El catálogo sí.", "contrast"),
        ("- Preparé el catálogo.", "list"),
        ("1. Preparé el catálogo.", "list"),
    ],
)
def test_names_the_forbidden_form(text, form):
    draft = replace(DRAFT, paragraphs=(text, *PARAGRAPHS[1:]))

    [correction] = validate(draft)

    assert form in correction.casefold()


def test_identifies_an_english_mirrored_contrast_with_a_contraction():
    draft = CoverLetterDraft(
        "en",
        "Dear Estudio Bruma team",
        (
            "I didn’t plan the rollout, but I wrote the tests for the platform.",
            "I prepared the catalog and shared it with our design team.",
            "I can talk about this work with your team.",
        ),
    )

    corrections = validate(draft, offer=ENGLISH_OFFER)

    assert any("contrast" in correction.casefold() for correction in corrections)


@pytest.mark.parametrize("informal", ["tu equipo", "Tus productos", "contigo", "tú"])
def test_names_informal_address_in_a_spanish_letter(informal):
    draft = replace(
        DRAFT,
        paragraphs=(*PARAGRAPHS[:2], f"Puedo contarles el proyecto a {informal}."),
    )

    assert [correction.casefold() for correction in validate(draft)] == [
        informal.split()[0].casefold()
    ]


def test_keeps_the_english_word_tu_out_of_informal_address_checks():
    draft = CoverLetterDraft(
        "en",
        "Dear Estudio Bruma team",
        (
            "I prepared the catalog for the TU Delft research team.",
            "I prepared the catalog and shared it with our design team.",
            "I can talk about this work with your team.",
        ),
    )

    assert validate(draft, offer=ENGLISH_OFFER) == ()
