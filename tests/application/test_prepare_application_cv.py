import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from job_helper.application.ports import PublishedCv, RememberedOffer
from job_helper.application.prepare_application_cv import (
    PrepareApplicationCv,
    make_prepare_application_cv,
)
from job_helper.domain.application_cv import (
    CvExperience,
    CvSkill,
    CvSkillCategory,
    MasterCv,
)
from job_helper.infrastructure.ai.ollama_cv_adapter import (
    CvAdapterError,
    CvAdapterSettings,
    OllamaCvAdapter,
)
from job_helper.infrastructure.storage.cv_file import CvFileError
from job_helper.shared.errors import DomainError

ID = "123"
COMMAND = PrepareApplicationCv(ID)
MODEL = "qwen3:4b-instruct"
LOCAL_URL = "http://127.0.0.1:11434"
OFFER = RememberedOffer(
    ID,
    "Desarrolladora backend",
    "Organización de prueba",
    "https://example.test/offer/123",
    "Buscamos a alguien con experiencia para el equipo y 15 años en backend.",
)
MASTER = MasterCv(
    name="Inés Noval Ficticia",
    headline="Backend developer with Python",
    contact="ines.noval@example.test",
    summary=("API development with Python", "Continuous integration"),
    experience=(
        CvExperience(
            "Programadora",
            "Laboratorio Ficticio",
            "León",
            "2021–2025",
            "Equipo de operaciones con 12 personas",
            (
                "Reduced build time by 20%",
                "Developed an API to look up orders",
                "Migrated reports to PostgreSQL",
                "Documented the deployment process",
                "Automated weekly incident reports",
            ),
        ),
        CvExperience(
            "Técnica de datos",
            "Cooperativa Ficticia",
            "Cádiz",
            "2018–2021",
            "Equipo de inventarios",
            ("Reduced build time by 35%", "Documented the deployment process"),
        ),
    ),
    skills=(
        CvSkillCategory("Herramientas", ("Python", "PostgreSQL")),
        CvSkillCategory("Prácticas", ("Automated testing", "Continuous integration")),
    ),
    education_and_languages=("Grado en Informática", "Español e inglés B2"),
)


def point(index, text=None):
    return {"index": index, "text": text}


def role(index, *achievements):
    return {"index": index, "achievements": list(achievements)}


def skill(category_index, index, text=None):
    return {"category_index": category_index, **point(index, text)}


def headline(text, section="headline", group_index=None, index=0):
    return {
        "text": text,
        "sources": [{"section": section, "group_index": group_index, "index": index}],
    }


def selection(*, first_achievement="Cut build time by 20%", **overrides):
    return {
        "language": "en",
        "headline": headline("Python backend developer"),
        "summary": [
            point(1, "Continuous integration (CI)"),
            point(0, "Python API development"),
        ],
        "skills": [
            skill(1, 1, "Continuous integration (CI)"),
            skill(0, 1),
            skill(1, 0, "Automated tests"),
        ],
        "experience": [
            role(
                1,
                point(1, "Documented the deploy process"),
                point(0, "Cut build time by 35%"),
            ),
            role(
                0,
                point(3, "Documented the deploy process"),
                point(1, "Built an API to look up orders"),
                point(0, first_achievement),
                point(2, "Moved reports to PostgreSQL"),
            ),
        ],
        **overrides,
    }


def message(content):
    return {"message": {"content": content}}


def check(fragment_id, **verdict):
    return {"id": fragment_id, "language_ok": True, "claims_supported": True, **verdict}


def approve(payload):
    return {"checks": [check(fragment["id"]) for fragment in payload["fragments"]]}


def respond(ports, data, verify=approve):
    def chat(*, messages, **_kwargs):
        payload = json.loads(messages[1]["content"])
        if "offer" in payload:
            return message(json.dumps(data))
        ports.publisher.publish_cv.assert_not_called()
        return message(json.dumps(verify(payload)))

    ports.chat.side_effect = chat


def verify_pair(language, source, proposed, **verdict):
    def verify(payload):
        [selected] = [
            fragment
            for fragment in payload["fragments"]
            if (payload["language"], fragment["source"], fragment["proposed"])
            == (language, source, proposed)
        ]
        result = approve(payload)
        for item in result["checks"]:
            if item["id"] == selected["id"]:
                item.update(verdict)
        return result

    return verify


@pytest.fixture
def ports(tmp_path):
    doubles = Mock()
    doubles.memory.find_offer.return_value = OFFER
    doubles.cv_source.read_cv.return_value = MASTER
    doubles.publisher.publish_cv.return_value = PublishedCv(
        "<html>CV ficticio</html>", tmp_path / "cv.pdf"
    )
    respond(doubles, selection())
    return doubles


def prepare(ports, command=COMMAND):
    use_case = make_prepare_application_cv(
        memory=ports.memory,
        cv_source=ports.cv_source,
        adapter=OllamaCvAdapter(CvAdapterSettings(LOCAL_URL, MODEL), chat=ports.chat),
        publisher=ports.publisher,
    )
    return use_case(command)


def test_publishes_master_identity_and_valid_selection_in_order(ports):
    result = prepare(ports)

    [invocation] = ports.publisher.publish_cv.call_args_list
    linkedin_id, adapted = invocation.args
    assert linkedin_id == result.linkedin_id == ID
    assert result.html == ports.publisher.publish_cv.return_value.html
    assert result.pdf_path == ports.publisher.publish_cv.return_value.pdf_path
    assert not result.cleanup_pending
    assert (adapted.name, adapted.contact, adapted.education_and_languages) == (
        MASTER.name,
        MASTER.contact,
        MASTER.education_and_languages,
    )
    assert adapted.headline == "Python backend developer"
    assert adapted.summary == ("Continuous integration (CI)", "Python API development")
    assert adapted.skills == (
        CvSkill("Prácticas", "Continuous integration (CI)"),
        CvSkill("Herramientas", "PostgreSQL"),
        CvSkill("Prácticas", "Automated tests"),
        CvSkill("Herramientas", "Python"),
    )
    assert adapted.experience == (
        replace(
            MASTER.experience[0],
            achievements=(
                "Documented the deploy process",
                "Built an API to look up orders",
                "Cut build time by 20%",
                "Moved reports to PostgreSQL",
            ),
        ),
        replace(
            MASTER.experience[1],
            achievements=(
                "Documented the deploy process",
                "Cut build time by 35%",
            ),
        ),
    )


def test_keeps_published_pair_when_cleanup_is_pending(ports):
    published = replace(ports.publisher.publish_cv.return_value, cleanup_pending=True)
    ports.publisher.publish_cv.return_value = published

    result = prepare(ports)

    assert result.cleanup_pending
    assert (result.html, result.pdf_path) == (published.html, published.pdf_path)


def test_sends_only_offer_and_indexed_source_points_with_closed_schema(ports):
    prepare(ports)

    invocation, _ = ports.chat.call_args_list
    request = invocation.kwargs
    assert request["model"] == MODEL
    schema = request["format"]
    assert schema["type"] == "object" and not schema["additionalProperties"]
    assert set(schema["required"]) == {
        "language",
        "headline",
        "summary",
        "skills",
        "experience",
    }
    language = schema["properties"]["language"]
    assert any(
        set(option.get("enum", [])) == {"en"}
        for option in language.get("anyOf", [language])
    )
    roles = schema["properties"]["experience"]["items"]
    assert not roles["additionalProperties"]
    achievements = roles["properties"]["achievements"]
    assert (achievements["minItems"], achievements["maxItems"]) == (2, 4)
    system, user = request["messages"]
    assert (system["role"], user["role"]) == ("system", "user")
    payload = json.loads(user["content"])
    assert set(payload) == {"language", "offer", "cv"}
    assert payload["language"] == "en"
    assert payload["offer"] == {
        "title": OFFER.title,
        "company": OFFER.company,
        "description": OFFER.description,
    }
    assert payload["cv"] == {
        "headline": point(0, MASTER.headline),
        "summary": [point(index, text) for index, text in enumerate(MASTER.summary)],
        "experience": [
            role(
                index, *(point(i, text) for i, text in enumerate(position.achievements))
            )
            for index, position in enumerate(MASTER.experience)
        ],
        "skills": [
            {
                "index": index,
                "name": category.name,
                "points": [point(i, text) for i, text in enumerate(category.points)],
            }
            for index, category in enumerate(MASTER.skills)
        ],
    }


def test_sends_only_resolved_fragment_pairs_for_verification(ports):
    selected_headline = headline("Python backend developer | PostgreSQL")
    selected_headline["sources"] += headline("PostgreSQL", "skills", 0, 1)["sources"]
    respond(ports, selection(headline=selected_headline))

    prepare(ports)

    _, verification = ports.chat.call_args_list
    request = verification.kwargs
    assert request["model"] == MODEL
    schema = request["format"]
    assert not schema["additionalProperties"]
    assert schema["required"] == ["checks"]
    items = schema["properties"]["checks"]["items"]
    assert not items["additionalProperties"]
    assert set(items["required"]) == {"id", "language_ok", "claims_supported"}
    assert {key: value["type"] for key, value in items["properties"].items()} == {
        "id": "integer",
        "language_ok": "boolean",
        "claims_supported": "boolean",
    }
    system, user = request["messages"]
    assert (system["role"], user["role"]) == ("system", "user")
    payload = json.loads(user["content"])
    assert set(payload) == {"language", "fragments"}
    assert payload["language"] == "en"
    fragments = payload["fragments"]
    assert all(set(fragment) == {"id", "proposed", "source"} for fragment in fragments)
    assert sorted(fragment["id"] for fragment in fragments) == list(
        range(len(fragments))
    )
    assert [(item["proposed"], item["source"]) for item in fragments] == [
        ("Python backend developer", MASTER.headline),
        ("Continuous integration (CI)", "Continuous integration"),
        ("Python API development", "API development with Python"),
        ("Documented the deploy process", "Documented the deployment process"),
        (
            "Built an API to look up orders",
            "Developed an API to look up orders",
        ),
        ("Cut build time by 20%", "Reduced build time by 20%"),
        ("Moved reports to PostgreSQL", "Migrated reports to PostgreSQL"),
        ("Documented the deploy process", "Documented the deployment process"),
        ("Cut build time by 35%", "Reduced build time by 35%"),
        ("Continuous integration (CI)", "Continuous integration"),
        ("Automated tests", "Automated testing"),
    ]
    position = MASTER.experience[0]
    for data in (
        MASTER.name,
        MASTER.contact,
        *MASTER.education_and_languages,
        position.company,
        position.context,
        position.achievements[-1],
        OFFER.title,
        OFFER.company,
        OFFER.description,
        OFFER.url,
    ):
        assert data not in system["content"]
    ports.publisher.publish_cv.assert_called_once()


@pytest.mark.parametrize("linkedin_id", ["../123", "", "１２３", "123/456"])
def test_rejects_bad_offer_id_before_lookup_and_publication(ports, linkedin_id):
    with pytest.raises(DomainError) as raised:
        prepare(ports, PrepareApplicationCv(linkedin_id))

    assert raised.value.code == "application_cv.linkedin_id.invalid_offer_id"
    ports.memory.find_offer.assert_not_called()
    ports.chat.assert_not_called()
    ports.publisher.publish_cv.assert_not_called()


def test_forgotten_offer_is_checked_at_request_time(ports):
    ports.memory.find_offer.return_value = None

    with pytest.raises(DomainError) as raised:
        prepare(ports)

    assert raised.value.code == "application_cv.linkedin_id.offer_not_in_memory"
    ports.memory.find_offer.assert_called_once_with(ID)
    ports.cv_source.read_cv.assert_not_called()
    ports.chat.assert_not_called()
    ports.publisher.publish_cv.assert_not_called()


@pytest.mark.parametrize("reason", ["not_found", "unreadable", "invalid_format"])
def test_stops_before_model_and_publication_when_cv_cannot_be_read(ports, reason):
    ports.cv_source.read_cv.side_effect = CvFileError(reason)

    with pytest.raises(CvFileError) as raised:
        prepare(ports)

    assert raised.value.reason == reason
    ports.chat.assert_not_called()
    ports.publisher.publish_cv.assert_not_called()


class ModelNotFound(Exception):
    status_code = 404


@pytest.mark.parametrize(
    ("failure", "reason"),
    [(ConnectionError, "ollama_unavailable"), (ModelNotFound, "model_not_found")],
)
@pytest.mark.parametrize("stage", ["adaptation", "verification"])
def test_ollama_errors_have_fixed_reasons_and_stop_publication(
    ports, failure, reason, stage
):
    error = failure("marca-ficticia-de-respuesta")
    if stage == "adaptation":
        ports.chat.side_effect = error
    else:
        ports.chat.side_effect = [message(json.dumps(selection())), error]

    with pytest.raises(CvAdapterError) as raised:
        prepare(ports)

    assert raised.value.reason == reason
    assert "marca-ficticia-de-respuesta" not in str(raised.value)
    assert raised.value.__context__ is None
    assert ports.chat.call_count == (1 if stage == "adaptation" else 2)
    ports.publisher.publish_cv.assert_not_called()


@pytest.mark.parametrize(
    "content",
    ["{marca-ficticia", "[]", '{"summary": [], "summary": []}', None],
)
@pytest.mark.parametrize("stage", ["adaptation", "verification"])
def test_malformed_model_response_is_invalid_and_never_published(ports, content, stage):
    responses = [message(content)]
    if stage == "verification":
        responses.insert(0, message(json.dumps(selection())))
    ports.chat.side_effect = responses

    with pytest.raises(CvAdapterError) as raised:
        prepare(ports)

    assert raised.value.reason == "invalid_response"
    assert "marca-ficticia" not in str(raised.value)
    assert raised.value.__context__ is None
    assert ports.chat.call_count == len(responses)
    ports.publisher.publish_cv.assert_not_called()


@pytest.mark.parametrize("language", [None, "fr", "ES", True])
def test_rejects_indeterminate_or_unsupported_language_before_verification(
    ports, language
):
    respond(ports, selection(language=language))

    with pytest.raises(CvAdapterError) as raised:
        prepare(ports)

    assert raised.value.reason == "invalid_response"
    ports.chat.assert_called_once()
    ports.publisher.publish_cv.assert_not_called()


def test_rejects_missing_language_before_verification(ports):
    selected = selection()
    del selected["language"]
    respond(ports, selected)

    with pytest.raises(CvAdapterError) as raised:
        prepare(ports)

    assert raised.value.reason == "invalid_response"
    ports.chat.assert_called_once()
    ports.publisher.publish_cv.assert_not_called()


def test_publishes_an_omitted_position_with_its_first_master_achievements(ports):
    respond(ports, selection(experience=[role(1, point(1), point(0))]))

    prepare(ports)

    [publication] = ports.publisher.publish_cv.call_args_list
    first, second = publication.args[1].experience
    assert first == replace(
        MASTER.experience[0], achievements=MASTER.experience[0].achievements[:2]
    )
    assert second.achievements == tuple(reversed(MASTER.experience[1].achievements))


@pytest.mark.parametrize(
    "selected_headline",
    [
        pytest.param(headline("Python", "skills", 0, 2), id="indice-inexistente"),
        pytest.param(headline("Python", "skills", None, 0), id="sin-categoria"),
        pytest.param(headline("Python", "summary", 0, 0), id="grupo-en-resumen"),
        pytest.param(
            headline("Python backend developer | PostgreSQL"), id="menos-fuentes"
        ),
    ],
)
def test_publishes_original_headline_when_its_sources_do_not_match(
    ports, selected_headline
):
    respond(ports, selection(headline=selected_headline))

    prepare(ports)

    _, verification = ports.chat.call_args_list
    payload = json.loads(verification.kwargs["messages"][1]["content"])
    assert MASTER.headline not in [item["source"] for item in payload["fragments"]]
    assert ports.publisher.publish_cv.call_args.args[1].headline == MASTER.headline


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"name": "Identidad inventada"}, id="campo-ajeno"),
        pytest.param({"summary": []}, id="resumen-vacio"),
        pytest.param({"experience": []}, id="experiencia-vacia"),
        pytest.param({"summary": [point(True)]}, id="indice-booleano"),
        pytest.param({"summary": [point(-1)]}, id="indice-negativo"),
        pytest.param({"summary": [point(0, " ")]}, id="texto-vacio"),
        pytest.param({"summary": [point(99)]}, id="indice-fuera-de-rango"),
        pytest.param({"summary": [point(0), point(0)]}, id="punto-repetido"),
        pytest.param({"skills": [skill(0, 1), skill(0, 1)]}, id="habilidad-repetida"),
        pytest.param({"skills": [skill(2, 0)]}, id="categoria-inexistente"),
        pytest.param({"skills": [skill(1, 2)]}, id="habilidad-fuera-de-categoria"),
        pytest.param(
            {"experience": [role(0, point(0), point(1)), role(0, point(2), point(3))]},
            id="puesto-repetido",
        ),
        pytest.param(
            {"experience": [role(0, point(0), point(1)), role(2, point(0), point(1))]},
            id="puesto-desconocido",
        ),
        pytest.param(
            {"experience": [role(0, point(0)), role(1, point(0), point(1))]},
            id="un-logro",
        ),
        pytest.param(
            {
                "experience": [
                    role(0, *map(point, range(5))),
                    role(1, point(0), point(1)),
                ]
            },
            id="cinco-logros",
        ),
        pytest.param(
            {"experience": [role(0, point(0), point(0)), role(1, point(0), point(1))]},
            id="logro-repetido",
        ),
        pytest.param(
            {"experience": [role(0, point(0), point(1)), role(1, point(0), point(2))]},
            id="logro-de-otro-puesto",
        ),
        pytest.param(
            {"headline": headline("Lideré 15 personas")}, id="cifra-de-la-oferta"
        ),
        pytest.param(
            {"summary": [point(0, "Desarrollo de API con Python durante 4 años")]},
            id="cifra-de-anos-ajena-al-resumen",
        ),
        pytest.param(
            {"skills": [skill(1, 0, "Pruebas automatizadas al 99%")]},
            id="cifra-en-habilidad",
        ),
    ],
)
def test_invalid_selection_never_reaches_publisher(ports, overrides):
    respond(ports, selection(**overrides))

    with pytest.raises((CvAdapterError, DomainError)) as raised:
        prepare(ports)

    error = raised.value
    if isinstance(error, CvAdapterError):
        assert error.reason == "invalid_response"
    else:
        assert error.code == "application_cv.selection.invalid_response"
    ports.chat.assert_called_once()
    ports.publisher.publish_cv.assert_not_called()


@pytest.mark.parametrize(
    "rewrite",
    [
        "Cut build time by 35%",
        "Reduje el tiempo de compilación en 12%",
        "Reduje el tiempo de compilación en 20 minutos",
        "Reduje el tiempo de compilación en +20%",
        "Reduje el coste de compilación en 20€",
    ],
    ids=["otro-puesto", "contexto", "unidad", "signo", "moneda"],
)
def test_rejects_changes_to_numbers_before_verification(ports, rewrite):
    respond(ports, selection(first_achievement=rewrite))

    with pytest.raises(DomainError) as raised:
        prepare(ports)

    assert raised.value.code == "application_cv.selection.invalid_response"
    ports.chat.assert_called_once()
    ports.publisher.publish_cv.assert_not_called()


@pytest.mark.parametrize(
    ("rewrite", "source", "overrides"),
    [
        pytest.param(
            "Reduje el tiempo de compilación hasta el 20%",
            MASTER.experience[0].achievements[0],
            {},
            id="relacion",
        ),
        pytest.param(
            "Aumenté el tiempo de compilación en 20%",
            MASTER.experience[0].achievements[0],
            {},
            id="hecho",
        ),
        pytest.param(
            "Reduje el tiempo de compilación en 20% en Kubernetes",
            MASTER.experience[0].achievements[0],
            {},
            id="afirmacion-ajena",
        ),
        pytest.param(
            "Python",
            "PostgreSQL",
            {"headline": headline("Python", "skills", 0, 1)},
            id="titular-sin-base",
        ),
    ],
)
def test_rejects_unsupported_claims_reported_by_verifier(
    ports, rewrite, source, overrides
):
    selected = (
        selection(**overrides) if overrides else selection(first_achievement=rewrite)
    )
    respond(ports, selected, verify_pair("en", source, rewrite, claims_supported=False))

    with pytest.raises(CvAdapterError) as raised:
        prepare(ports)

    assert raised.value.reason == "invalid_response"
    assert ports.chat.call_count == 2
    ports.publisher.publish_cv.assert_not_called()


def test_publishes_original_skills_when_rewrites_repeat_their_categories(ports):
    ports.cv_source.read_cv.return_value = replace(
        MASTER,
        skills=(
            CvSkillCategory("Diseño", ("Figma",)),
            CvSkillCategory("Front-end", ("TypeScript",)),
            CvSkillCategory("IA", ("MCP",)),
        ),
    )
    summary = "Python API development"
    respond(
        ports,
        selection(
            headline=None,
            summary=[point(0, summary)],
            skills=[
                skill(
                    2,
                    0,
                    "IA | LLMs | API de Claude | MCP | Aprendizaje de Python, LangGraph, RAG y agentes",
                ),
                skill(
                    0,
                    0,
                    "Diseño | Figma | UX y UI | Sistemas de diseño | Prototipado | Investigación de usuarios | Pruebas de usabilidad",
                ),
                skill(1, 0, "Front-end | React | TypeScript | Tailwind"),
            ],
            experience=[role(0, point(0), point(1)), role(1, point(0), point(1))],
        ),
    )

    prepare(ports)

    _, verification = ports.chat.call_args_list
    payload = json.loads(verification.kwargs["messages"][1]["content"])
    assert [(item["source"], item["proposed"]) for item in payload["fragments"]] == [
        (MASTER.summary[0], summary)
    ]
    [publication] = ports.publisher.publish_cv.call_args_list
    assert publication.args[1].skills == (
        CvSkill("IA", "MCP"),
        CvSkill("Diseño", "Figma"),
        CvSkill("Front-end", "TypeScript"),
    )


@pytest.mark.parametrize(
    ("source", "proposed", "published"),
    [
        pytest.param(
            "Diseño y prototipado",
            "Diseño | prototipado",
            "Diseño y prototipado",
            id="barra-separadora-con-igual-numero-de-elementos",
        ),
        pytest.param("Figma", "Figma, prototipado", "Figma", id="lista-con-coma"),
        pytest.param("Figma", "Figma y prototipado", "Figma", id="lista-con-y"),
        pytest.param("Figma", "Figma and prototyping", "Figma", id="lista-con-and"),
        pytest.param(
            "Design and prototyping",
            "Diseño, prototipado",
            "Diseño, prototipado",
            id="lista-traducida-del-mismo-tamano",
        ),
        pytest.param(
            "Revisé 50.752 archivos",
            "Procesé 50,752 archivos",
            "Procesé 50,752 archivos",
            id="coma-entre-digitos",
        ),
        pytest.param(
            "Integraciones",
            "Integración Claude|MCP",
            "Integración Claude|MCP",
            id="barra-sin-espacios",
        ),
    ],
)
def test_validates_skill_rewrite_delimiters_and_cardinality(
    ports, source, proposed, published
):
    category = "Herramientas"
    ports.cv_source.read_cv.return_value = replace(
        MASTER, skills=(CvSkillCategory(category, (source,)),)
    )
    respond(ports, selection(skills=[skill(0, 0, proposed)]))

    prepare(ports)

    _, verification = ports.chat.call_args_list
    payload = json.loads(verification.kwargs["messages"][1]["content"])
    rewrites = [(item["source"], item["proposed"]) for item in payload["fragments"]]
    assert ((source, proposed) in rewrites) == (published == proposed)
    [publication] = ports.publisher.publish_cv.call_args_list
    assert publication.args[1].skills == (CvSkill(category, published),)


@pytest.mark.parametrize("rejection", ["claims_supported", "language_ok"])
def test_restores_only_the_skill_rejected_by_verifier(ports, rejection):
    def verify(payload):
        return {
            "checks": [
                check(
                    fragment["id"],
                    **{rejection: fragment["source"] != "Automated testing"},
                )
                for fragment in reversed(payload["fragments"])
            ]
        }

    respond(ports, selection(), verify)

    prepare(ports)

    assert ports.chat.call_count == 2
    [publication] = ports.publisher.publish_cv.call_args_list
    assert publication.args[1].skills == (
        CvSkill("Prácticas", "Continuous integration (CI)"),
        CvSkill("Herramientas", "PostgreSQL"),
        CvSkill("Prácticas", "Automated testing"),
        CvSkill("Herramientas", "Python"),
    )


def test_does_not_publish_when_verifier_rejects_a_skill_and_summary(ports):
    rejected = {"Automated tests", "Python API development"}

    def verify(payload):
        return {
            "checks": [
                check(
                    fragment["id"],
                    claims_supported=fragment["proposed"] not in rejected,
                )
                for fragment in payload["fragments"]
            ]
        }

    respond(ports, selection(), verify)

    with pytest.raises(CvAdapterError) as raised:
        prepare(ports)

    assert raised.value.reason == "invalid_response"
    assert ports.chat.call_count == 2
    ports.publisher.publish_cv.assert_not_called()


def use_offer_language(ports, language, source):
    if language == "en":
        ports.memory.find_offer.return_value = replace(
            OFFER,
            title="Backend developer",
            description="You will work with our team and build tools for the company.",
        )
    ports.cv_source.read_cv.return_value = replace(MASTER, summary=(source,))


@pytest.fixture(
    params=[
        pytest.param(
            (
                "es",
                "Automaticé los informes semanales de incidencias",
                "Automated weekly incident reports",
            ),
            id="oferta-es-regresion",
        ),
        pytest.param(
            (
                "en",
                "Catalogué manuscritos iluminados para el archivo",
                "Catalogued illuminated manuscripts for the archive",
            ),
            id="oferta-en-manuscritos",
        ),
    ]
)
def offer_language(request, ports):
    language, source, translation = request.param
    use_offer_language(ports, language, source)
    return source, translation


def localized_selection(language, summary_text):
    if language == "es":
        return selection(summary=[point(0, summary_text)])
    return selection(
        language="en",
        headline=None,
        summary=[point(0, summary_text)],
        skills=[skill(1, 0)],
        experience=[role(0, point(0), point(1)), role(1, point(0), point(1))],
    )


def test_publishes_exact_copy_without_sending_it_to_verification(ports):
    source = "Take part in sales."
    rewrite = "Cut build time by 20%"
    use_offer_language(ports, "en", source)
    selected = localized_selection("en", source)
    selected["experience"][0] = role(0, point(0, rewrite), point(1))

    def verify(payload):
        return {
            "checks": [
                check(fragment["id"], claims_supported=fragment["proposed"] != source)
                for fragment in payload["fragments"]
            ]
        }

    respond(ports, selected, verify)

    prepare(ports)

    _, verification = ports.chat.call_args_list
    payload = json.loads(verification.kwargs["messages"][1]["content"])
    assert payload == {
        "language": "en",
        "fragments": [
            {
                "id": 0,
                "source": MASTER.experience[0].achievements[0],
                "proposed": rewrite,
            }
        ],
    }
    [publication] = ports.publisher.publish_cv.call_args_list
    adapted = publication.args[1]
    assert adapted.summary == (source,)
    assert adapted.experience[0].achievements[0] == rewrite


def test_accepts_grounded_english_rewrite(ports):
    source = "Automated tests"
    translation = "Automated testing"
    use_offer_language(ports, "en", source)
    respond(
        ports,
        localized_selection("en", translation),
        verify_pair("en", source, translation),
    )

    prepare(ports)

    assert ports.chat.call_count == 2
    assert ports.publisher.publish_cv.call_args.args[1].summary == (translation,)


def test_faithful_english_translation_is_published_for_any_offer_language(
    ports, offer_language
):
    source, translation = offer_language
    respond(
        ports,
        selection(summary=[point(0, translation)]),
        verify_pair("en", source, translation),
    )

    prepare(ports)

    adaptation, _ = ports.chat.call_args_list
    payload = json.loads(adaptation.kwargs["messages"][1]["content"])
    offer = ports.memory.find_offer.return_value
    assert payload["offer"]["title"] == offer.title
    assert payload["offer"]["description"] == offer.description
    assert ports.publisher.publish_cv.call_args.args[1].summary == (translation,)


@pytest.mark.parametrize(
    ("language", "source", "translation"),
    [
        pytest.param(
            "es",
            "Trabajé con más de 200 clientes en 50.752 pedidos",
            "Worked with over 200 clients on 50,752 orders",
            id="spanish-offer-thousands-point",
        ),
        pytest.param(
            "en",
            "Trabajé con más de 200 clientes en 50.752 pedidos",
            "Worked with over 200 clients on 50752 orders",
            id="english-ungrouped",
        ),
        pytest.param(
            "en",
            "Trabajé con más de 200 clientes en 50 752 pedidos",
            "Worked with 200+ clients on 50,752 orders",
            id="english-thousands-comma",
        ),
    ],
)
def test_publishes_translation_with_localized_numbers(
    ports, language, source, translation
):
    use_offer_language(ports, language, source)
    respond(
        ports,
        localized_selection(language, translation),
        verify_pair("en", source, translation),
    )

    prepare(ports)

    assert ports.chat.call_count == 2
    assert ports.publisher.publish_cv.call_args.args[1].summary == (translation,)


@pytest.mark.parametrize(
    "translation",
    [
        pytest.param(
            "Worked with over 300 clients on 50,752 orders", id="changed-count"
        ),
        pytest.param(
            "Worked with over 200 clients on 50,753 orders", id="changed-thousands"
        ),
        pytest.param(
            "Worked with over 200 clients on 50,75 orders", id="incomplete-group"
        ),
    ],
)
def test_rejects_changed_localized_numbers_before_verification(ports, translation):
    use_offer_language(ports, "es", "Trabajé con más de 200 clientes en 50.752 pedidos")
    respond(ports, localized_selection("es", translation))

    with pytest.raises(DomainError) as raised:
        prepare(ports)

    assert raised.value.code == "application_cv.selection.invalid_response"
    ports.chat.assert_called_once()
    ports.publisher.publish_cv.assert_not_called()


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(lambda text: text + ".", id="puntuacion"),
        pytest.param(str.upper, id="mayusculas"),
        pytest.param(lambda text: text.replace(" ", "  ", 1), id="espacio-interno"),
    ],
)
def test_reformulation_in_other_language_is_not_published(ports, offer_language, edit):
    source, _ = offer_language
    rewrite = edit(source)
    respond(
        ports,
        selection(summary=[point(0, rewrite)]),
        verify_pair("en", source, rewrite, language_ok=False),
    )

    with pytest.raises(CvAdapterError) as raised:
        prepare(ports)

    assert raised.value.reason == "invalid_response"
    assert ports.chat.call_count == 2
    ports.publisher.publish_cv.assert_not_called()


@pytest.mark.parametrize(
    ("language", "source", "proposed"),
    [
        pytest.param("es", "Supervisé la revisión de inventarios", None, id="null"),
        pytest.param(
            "en", "Take part in sales.", "Take part in sales.", id="explicito"
        ),
        pytest.param(
            "es", " PostgreSQL\t", " \tPostgreSQL  ", id="espacios-exteriores"
        ),
    ],
)
def test_publishes_exact_copies_without_calling_verifier(
    ports, language, source, proposed
):
    use_offer_language(ports, language, source)
    selected = selection(
        headline=None,
        summary=[point(0, proposed)],
        skills=[skill(0, 0)],
        experience=[role(0, point(0), point(1)), role(1, point(0), point(1))],
    )
    respond(ports, selected)

    prepare(ports)

    ports.chat.assert_called_once()
    ports.publisher.publish_cv.assert_called_once()
    assert ports.publisher.publish_cv.call_args.args[1].summary == (source.strip(),)


@pytest.mark.parametrize(
    "modify",
    [
        pytest.param(lambda checks: checks[:-1], id="faltante"),
        pytest.param(lambda checks: [*checks[:-1], checks[0]], id="duplicado"),
        pytest.param(
            lambda checks: [*checks[:-1], check(len(checks))], id="desconocido"
        ),
        pytest.param(lambda checks: [check(False), *checks[1:]], id="indice-booleano"),
        pytest.param(
            lambda checks: [check(0, language_ok="true"), *checks[1:]],
            id="idioma-no-booleano",
        ),
        pytest.param(
            lambda checks: [check(0, claims_supported=1), *checks[1:]],
            id="respaldo-no-booleano",
        ),
        pytest.param(
            lambda checks: [{"id": 0, "language_ok": True}, *checks[1:]],
            id="campo-faltante",
        ),
        pytest.param(
            lambda checks: [check(0, comments="marca-ficticia"), *checks[1:]],
            id="campo-ajeno",
        ),
    ],
)
def test_rejects_incomplete_or_invalid_verification(ports, modify):
    reject_skill = verify_pair(
        "en", "Automated testing", "Automated tests", claims_supported=False
    )
    respond(
        ports,
        selection(),
        lambda payload: {"checks": modify(reject_skill(payload)["checks"])},
    )

    with pytest.raises(CvAdapterError) as raised:
        prepare(ports)

    assert raised.value.reason == "invalid_response"
    assert "marca-ficticia" not in str(raised.value)
    assert ports.chat.call_count == 2
    ports.publisher.publish_cv.assert_not_called()
