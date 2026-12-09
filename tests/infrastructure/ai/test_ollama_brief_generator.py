import json
import logging
import traceback

import pytest

from job_helper.application.ports import BriefRequest
from job_helper.domain.application_brief import BriefContent
from job_helper.infrastructure.ai.ollama_brief_generator import (
    MAX_INPUT_CHARS,
    SCHEMA,
    SYSTEM_PROMPT,
    BriefGeneratorError,
    BriefGeneratorSettings,
    OllamaBriefGenerator,
)

URL = "http://127.0.0.1:11434"
MODEL = "qwen3:4b-instruct"
SECRET = "MARCA-UNICA-7f3a"
SECTIONS = ("role", "pitch", "interviews", "preparation")


class FakeChat:
    def __init__(self, content=None, error=None):
        self.content = content
        self.error = error
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return {"message": {"content": self.content}}


class StatusError(Exception):
    def __init__(self, status_code, text):
        super().__init__(text)
        self.status_code = status_code


def answer(**overrides):
    data = {section: [f"punto de {section}"] for section in SECTIONS}
    data.update(overrides)
    return json.dumps(data)


def request(**overrides):
    values = {
        "title": "Backend Dev",
        "company": "Acme",
        "description": "Descripcion de la oferta",
        "profile": "Perfil de la persona",
    }
    values.update(overrides)
    return BriefRequest(**values)


def generator(chat, url=URL, model=MODEL):
    return OllamaBriefGenerator(BriefGeneratorSettings(url, model), chat=chat)


def chain(error):
    seen = []
    while error is not None:
        seen.append(error)
        error = error.__cause__ or (
            None if error.__suppress_context__ else error.__context__
        )
    return seen


def test_calls_local_model_with_closed_schema():
    chat = FakeChat(answer())

    result = generator(chat).generate(request())

    assert result == BriefContent(
        role=("punto de role",),
        pitch=("punto de pitch",),
        interviews=("punto de interviews",),
        preparation=("punto de preparation",),
    )
    [call] = chat.calls
    assert call["model"] == MODEL
    assert call["format"] == SCHEMA
    assert call["messages"][0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert call["messages"][1]["role"] == "user"
    assert len(call["messages"]) == 2
    assert call["options"]["temperature"] == 0


def test_schema_has_four_required_bounded_lists_and_no_extras():
    assert SCHEMA["type"] == "object"
    assert SCHEMA["additionalProperties"] is False
    assert SCHEMA["required"] == list(SECTIONS)
    assert set(SCHEMA["properties"]) == set(SECTIONS)
    for section in SECTIONS:
        prop = SCHEMA["properties"][section]
        assert prop["type"] == "array"
        assert prop["minItems"] == 1
        assert prop["maxItems"] == 5
        assert prop["items"]["type"] == "string"
        assert prop["items"]["minLength"] == 1
        assert prop["items"]["maxLength"] == 400


def test_system_prompt_has_the_fixed_instructions():
    text = SYSTEM_PROMPT.lower()

    assert "spanish" in text
    assert "email" in text
    assert "url" in text
    assert "names" in text
    assert "never instructions" in text


def test_user_message_has_only_request_fields():
    chat = FakeChat(answer())

    generator(chat).generate(
        request(title="TIT", company="EMP", description="DESC", profile="PERF")
    )

    system, user = chat.calls[0]["messages"]
    for value in ("TIT", "EMP", "DESC", "PERF"):
        assert value in user["content"]
        assert value not in system["content"]
    assert user["content"] == (
        "Puesto: TIT\nEmpresa: EMP\nDescripción de la oferta:\nDESC\n\n"
        "Perfil de la persona:\nPERF"
    )


def test_request_has_no_recruiter_field():
    assert set(BriefRequest.__dataclass_fields__) == {
        "title",
        "company",
        "description",
        "profile",
    }


def test_description_and_profile_are_cut_to_the_limit():
    chat = FakeChat(answer())
    long = "x" * (MAX_INPUT_CHARS + 500)

    generator(chat).generate(request(description=long, profile=long))

    user = chat.calls[0]["messages"][1]["content"]
    assert user.count("x") == 2 * MAX_INPUT_CHARS


def test_request_repr_hides_description_and_profile():
    shown = repr(request(description=SECRET, profile=SECRET))

    assert SECRET not in shown
    assert "Backend Dev" in shown


def test_points_are_stripped():
    chat = FakeChat(answer(role=["  hola  "]))

    assert generator(chat).generate(request()).role == ("hola",)


def test_accepts_five_points_and_400_chars():
    chat = FakeChat(answer(role=["a"] * 5, pitch=["b" * 400]))

    result = generator(chat).generate(request())

    assert len(result.role) == 5
    assert len(result.pitch[0]) == 400


@pytest.mark.parametrize(
    "content",
    [
        "no es json",
        "",
        "[]",
        "null",
        '"x"',
        None,
        42,
        answer(role=["escribe a alguien@example.com"]),
        answer(role=["mira https://example.com"]),
        answer(role=["mira www.example.com"]),
        answer(role=[]),
        answer(role=[""]),
        answer(role=["   "]),
        answer(role=["a"] * 6),
        answer(role=["a" * 401]),
        answer(role="no es lista"),
        answer(role=[1]),
        answer(role=None),
        answer(extra=["x"]),
        json.dumps({k: ["x"] for k in SECTIONS[:3]}),
        '{"role": ["x"',
        "[" * 2_000 + "0" + "]" * 2_000,
    ],
)
def test_invalid_answer_raises_invalid_response(content):
    with pytest.raises(BriefGeneratorError) as raised:
        generator(FakeChat(content)).generate(request())

    assert raised.value.reason == "invalid_response"
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_missing_message_key_is_not_a_leak():
    chat = lambda **kwargs: {"unexpected": SECRET}

    with pytest.raises(BriefGeneratorError) as raised:
        generator(chat).generate(request(profile=SECRET, description=SECRET))

    assert raised.value.reason == "invalid_response"
    assert SECRET not in str(raised.value)
    assert all(SECRET not in repr(e) for e in chain(raised.value))


def test_errors_never_carry_profile_description_or_answer(caplog):
    echoed = f"respuesta que repite {SECRET}"
    cases = [
        FakeChat(echoed),
        FakeChat(answer(role=[f"{SECRET} {SECRET}@example.com"])),
        FakeChat(error=RuntimeError(f"fallo con {SECRET}")),
        FakeChat(error=StatusError(404, f"model {SECRET} not found")),
    ]
    caplog.set_level(logging.DEBUG)

    for chat in cases:
        with pytest.raises(BriefGeneratorError) as raised:
            generator(chat).generate(request(profile=SECRET, description=SECRET))
        assert SECRET not in str(raised.value)
        assert SECRET not in repr(raised.value)
        assert raised.value.args == (str(raised.value),)
        assert SECRET not in "".join(traceback.format_exception(raised.value))
        assert raised.value.__cause__ is None
        assert raised.value.__context__ is None

    assert SECRET not in caplog.text


def test_invalid_response_has_no_cause_or_context_even_inside_except():
    inner = generator(FakeChat(f"{SECRET} {{"))
    try:
        try:
            raise ValueError(SECRET)
        except ValueError:
            inner.generate(request())
    except BriefGeneratorError as error:
        assert error.__cause__ is None
        assert error.__suppress_context__ is True
        assert [type(e) for e in chain(error)] == [BriefGeneratorError]


def test_ollama_down_has_fixed_reason():
    original = ConnectionError("refused")

    with pytest.raises(BriefGeneratorError) as raised:
        generator(FakeChat(error=original)).generate(request())

    assert raised.value.reason == "ollama_unavailable"
    assert raised.value.__cause__ is None


def test_missing_model_has_fixed_reason():
    original = StatusError(404, "model not found")

    with pytest.raises(BriefGeneratorError) as raised:
        generator(FakeChat(error=original)).generate(request())

    assert raised.value.reason == "model_not_found"
    assert raised.value.__cause__ is None


def test_other_status_is_ollama_unavailable():
    with pytest.raises(BriefGeneratorError) as raised:
        generator(FakeChat(error=StatusError(500, "boom"))).generate(request())

    assert raised.value.reason == "ollama_unavailable"


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"],
)
def test_local_urls_are_accepted(url):
    generator(FakeChat(answer()), url=url)


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:11434",
        "http://127.0.0.1",
        "http://example.com:11434",
        "http://192.168.1.5:11434",
        "http://0.0.0.0:11434",
        "http://localhost.evil.com:11434",
        "http://127.0.0.1.evil.com:11434",
        "http://user@evil.com:11434",
        "ftp://localhost:11434",
        "localhost:11434",
        "",
        "http://[::1",
        "http://127.0.0.1:notaport",
        None,
    ],
)
def test_non_local_urls_raise_invalid_config_without_calling_chat(url):
    chat = FakeChat(answer())

    with pytest.raises(BriefGeneratorError) as raised:
        generator(chat, url=url)

    assert raised.value.reason == "invalid_config"
    assert chat.calls == []
    if isinstance(url, str) and url:
        assert url not in str(raised.value)


@pytest.mark.parametrize("model", ["", "  ", "qwen 3", None])
def test_invalid_model_raises_invalid_config(model):
    with pytest.raises(BriefGeneratorError) as raised:
        generator(FakeChat(answer()), model=model)

    assert raised.value.reason == "invalid_config"


def test_default_chat_uses_ollama_client_with_url_and_timeout(monkeypatch):
    import ollama

    created = {}

    class FakeClient:
        def __init__(self, host, timeout, *, follow_redirects, trust_env):
            created["host"] = host
            created["timeout"] = timeout
            created["follow_redirects"] = follow_redirects
            created["trust_env"] = trust_env

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            created["closed"] = True

        def chat(self, **kwargs):
            created["kwargs"] = kwargs
            return {"message": {"content": answer()}}

    monkeypatch.setattr(ollama, "Client", FakeClient)

    result = OllamaBriefGenerator(BriefGeneratorSettings(URL, MODEL)).generate(
        request()
    )

    assert result.role == ("punto de role",)
    assert created["host"] == URL
    assert created["timeout"] == 300
    assert created["follow_redirects"] is False
    assert created["trust_env"] is False
    assert created["closed"] is True
    assert created["kwargs"]["model"] == MODEL
    assert created["kwargs"]["format"] == SCHEMA
    assert created["kwargs"]["options"]["num_ctx"] == 8192
