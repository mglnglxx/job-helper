import json
import re
from dataclasses import replace
from traceback import format_exception
from unittest.mock import Mock

import pytest

from job_helper.application.ports import CoverLetterRequest
from job_helper.domain.cover_letter import CoverLetterDraft
from job_helper.infrastructure.ai.ollama_cover_letter_generator import (
    CoverLetterGeneratorError,
    CoverLetterGeneratorSettings,
    OllamaCoverLetterGenerator,
)

SETTINGS = CoverLetterGeneratorSettings("http://127.0.0.1:11434")
REQUEST = CoverLetterRequest(
    "Data Analyst",
    "Studio Bruma",
    "Our team is hiring for the product role.",
    "I built 7 reports with the design engineers.",
    "I documented the product for the account team.",
)
RESPONSE = {
    "language": "en",
    "greeting": "Dear Studio Bruma team",
    "paragraphs": [
        "I documented the product for the account team.",
        "I built 7 reports with the design engineers.",
        "I can talk about this work with your team.",
    ],
}


def test_sends_offer_and_sources_to_the_required_model_with_a_closed_schema():
    chat = Mock(return_value={"message": {"content": json.dumps(RESPONSE)}})

    draft = OllamaCoverLetterGenerator(SETTINGS, chat=chat).generate_cover_letter(
        REQUEST
    )

    assert draft == CoverLetterDraft(
        RESPONSE["language"], RESPONSE["greeting"], tuple(RESPONSE["paragraphs"])
    )
    chat.assert_called_once()
    request = chat.call_args.kwargs
    assert request["model"] == "qwen3:4b-instruct"
    schema = request["format"]
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"language", "greeting", "paragraphs"}
    assert set(schema["properties"]) == set(schema["required"])
    assert set(schema["properties"]["language"]["enum"]) == {"es", "en"}
    assert schema["properties"]["greeting"]["type"] == "string"
    paragraphs = schema["properties"]["paragraphs"]
    assert (paragraphs["minItems"], paragraphs["maxItems"]) == (3, 4)
    assert paragraphs["items"]["type"] == "string"
    system, user = request["messages"]
    assert (system["role"], user["role"]) == ("system", "user")
    assert json.loads(user["content"]) == {
        "offer": {
            "title": REQUEST.title,
            "company": REQUEST.company,
            "description": REQUEST.description,
        },
        "greetings": {
            "es": "Hola, equipo de Studio Bruma",
            "en": "Dear Studio Bruma team",
        },
        "cv": REQUEST.cv,
        "profile": REQUEST.profile,
    }


def test_prompt_requests_factual_prose_and_leaves_veto_examples_to_validation():
    chat = Mock(return_value={"message": {"content": json.dumps(RESPONSE)}})
    generator = OllamaCoverLetterGenerator(SETTINGS, chat=chat)

    generator.generate_cover_letter(REQUEST)

    system = " ".join(
        chat.call_args.kwargs["messages"][0]["content"].casefold().split()
    )
    for requirement in (
        "language of the job offer",
        "exact greeting",
        "250-word limit",
        "three or four body paragraphs",
        "two sentences, name the role and company",
        "closest concrete evidence",
        "two or three sentences, link two requirements",
        "separate facts",
        "figure for each fact",
        "one or two sentences, connect design and coding in the same team",
        "product, tech stack or stage",
        "one or two sentences, mention the work arrangement and city",
        "suggest a call",
        "for three paragraphs, combine",
        "offer, cv or profile",
        "first person and active voice",
        "one idea per sentence",
        "past tense",
        "affirmative statements",
        "accents",
        "ustedes",
        "voseo",
    ):
        assert requirement in system

    for form in ("apologies", "justifications"):
        assert re.search(
            rf"\b(?:omit|avoid|exclude|do not include)\b[^.!?]*\b{form}\b", system
        )

    for expression in (
        "apasionado",
        "entusiasmado",
        "motivado",
        "dinámico",
        "único",
        "passionate",
        "excited",
        "thrilled",
        "dynamic",
        "unique",
        "perfect fit",
        "les escribo para",
        "quedo a su disposición",
        "i am writing to",
        "i'm writing to",
        "i’m writing to",
        "thank you for your consideration",
        "convincente",
        "profesional",
        "de calidad",
        "compelling",
        "engaging",
        "—",
    ):
        assert expression not in system


def test_sends_detected_issues_in_the_retry_request():
    chat = Mock(return_value={"message": {"content": json.dumps(RESPONSE)}})
    corrections = ("perfect fit", "— (em dash)")
    generator = OllamaCoverLetterGenerator(SETTINGS, chat=chat)

    generator.generate_cover_letter(replace(REQUEST, corrections=corrections))

    user_message = json.loads(chat.call_args.kwargs["messages"][1]["content"])
    assert user_message["corrections"] == list(corrections)


@pytest.mark.parametrize(
    "content",
    [
        "texto sin JSON",
        '{"greeting": "Dear Studio Bruma team"}',
        json.dumps(RESPONSE | {"signature": "Nombre ficticio"}),
        json.dumps(RESPONSE | {"language": "fr"}),
        json.dumps(RESPONSE | {"greeting": 123}),
        json.dumps(RESPONSE | {"paragraphs": ["First.", "Second."]}),
        json.dumps(RESPONSE | {"paragraphs": ["First.", "Second.", 7]}),
        json.dumps(RESPONSE).replace('"language":', '"language": "en", "language":'),
    ],
)
def test_rejects_an_invalid_response_with_a_fixed_reason(content):
    chat = Mock(return_value={"message": {"content": content}})
    generator = OllamaCoverLetterGenerator(SETTINGS, chat=chat)

    with pytest.raises(CoverLetterGeneratorError) as error:
        generator.generate_cover_letter(REQUEST)

    assert error.value.reason == "invalid_response"
    assert content not in "".join(format_exception(error.value))


@pytest.mark.parametrize(
    "url,model",
    [
        ("http://model.example:11434", "qwen3:4b-instruct"),
        ("http://localhost:11434@model.example:11434", "qwen3:4b-instruct"),
        ("http://127.0.0.1:11434", "qwen3:8b"),
    ],
)
def test_requires_local_ollama_and_the_configured_model(url, model):
    chat = Mock()

    with pytest.raises(CoverLetterGeneratorError) as error:
        OllamaCoverLetterGenerator(CoverLetterGeneratorSettings(url, model), chat=chat)

    assert error.value.reason == "invalid_config"
    chat.assert_not_called()


@pytest.mark.parametrize(
    "status_code,reason", [(404, "model_not_found"), (500, "ollama_unavailable")]
)
def test_maps_ollama_errors_without_leaking_request_contents(
    status_code, reason, caplog
):
    private_marker = "valor privado ficticio"
    failure = OSError(private_marker)
    failure.status_code = status_code
    chat = Mock(side_effect=failure)
    generator = OllamaCoverLetterGenerator(SETTINGS, chat=chat)

    with pytest.raises(CoverLetterGeneratorError) as error:
        generator.generate_cover_letter(REQUEST)

    assert error.value.reason == reason
    assert private_marker not in "".join(format_exception(error.value))
    assert all(private_marker not in record.getMessage() for record in caplog.records)
