import json
import logging

import pytest

from job_helper.domain.application_tracking import (
    ApplicationStage,
    NextStep,
    StageReading,
)
from job_helper.infrastructure.ai.ollama_stage_classifier import (
    SCHEMA,
    SYSTEM_PROMPT,
    OllamaStageClassifier,
    StageClassifierError,
    StageClassifierSettings,
)

URL = "http://127.0.0.1:11434"
MODEL = "qwen3:4b-instruct"
SECRET = "MARCA-UNICA-7f3a"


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


def answer(stage="interview", next_step="prepare_interview", **extra):
    return json.dumps({"stage": stage, "next_step": next_step, **extra})


def classifier(chat, url=URL, model=MODEL):
    return OllamaStageClassifier(StageClassifierSettings(url, model), chat=chat)


def chain(error):
    seen = []
    while error is not None:
        seen.append(error)
        error = error.__cause__ or (
            None if error.__suppress_context__ else error.__context__
        )
    return seen


class StatusError(Exception):
    def __init__(self, status_code, text):
        super().__init__(text)
        self.status_code = status_code


def test_calls_local_model_with_closed_schema():
    chat = FakeChat(answer())

    reading = classifier(chat).classify("hola")

    assert reading == StageReading(
        ApplicationStage.INTERVIEW, NextStep.PREPARE_INTERVIEW
    )
    [call] = chat.calls
    assert call["model"] == MODEL
    assert call["format"] == SCHEMA
    assert call["options"] == {"temperature": 0}
    assert call["messages"] == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "hola"},
    ]


def test_schema_has_two_required_keys_with_enums_and_no_extras():
    assert SCHEMA["type"] == "object"
    assert SCHEMA["additionalProperties"] is False
    assert set(SCHEMA["required"]) == {"stage", "next_step"}
    assert set(SCHEMA["properties"]) == {"stage", "next_step"}
    assert SCHEMA["properties"]["stage"]["enum"] == [
        "applied",
        "responded",
        "interview",
        "offer",
        "rejected",
    ]
    assert SCHEMA["properties"]["next_step"]["enum"] == [
        "wait_for_response",
        "prepare_interview",
        "send_documents",
        "reply_to_recruiter",
        "negotiate_offer",
        "none",
    ]


def test_message_goes_only_as_user_content_not_in_prompt():
    chat = FakeChat(answer())

    classifier(chat).classify(SECRET)

    system, user = chat.calls[0]["messages"]
    assert SECRET not in system["content"]
    assert user == {"role": "user", "content": SECRET}


@pytest.mark.parametrize("stage", [s.value for s in ApplicationStage])
@pytest.mark.parametrize("next_step", [s.value for s in NextStep])
def test_every_closed_pair_is_accepted(stage, next_step):
    reading = classifier(FakeChat(answer(stage, next_step))).classify("x")

    assert reading == StageReading(ApplicationStage(stage), NextStep(next_step))


@pytest.mark.parametrize(
    "content",
    [
        "no es json",
        "",
        "[]",
        '"interview"',
        "null",
        json.dumps({"stage": "interview"}),
        json.dumps({"next_step": "none"}),
        answer(extra="x"),
        answer(stage="hired"),
        answer(next_step="call_me"),
        answer(stage=None),
        answer(next_step=3),
        answer(stage=["interview"]),
        None,
        42,
    ],
)
def test_invalid_answer_raises_invalid_response(content):
    with pytest.raises(StageClassifierError) as raised:
        classifier(FakeChat(content)).classify("x")

    assert raised.value.reason == "invalid_response"
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_missing_message_key_is_not_a_secret_leak():
    chat = lambda **kwargs: {"unexpected": SECRET}

    with pytest.raises(StageClassifierError) as raised:
        classifier(chat).classify(SECRET)

    assert SECRET not in str(raised.value)
    assert all(SECRET not in repr(e) for e in chain(raised.value))


def test_errors_never_carry_message_or_answer(caplog):
    echoed = f"respuesta que repite {SECRET}"
    cases = [
        FakeChat(echoed),
        FakeChat(json.dumps({"stage": echoed, "next_step": "none"})),
        FakeChat(error=RuntimeError(f"fallo con {SECRET}")),
        FakeChat(error=StatusError(404, f"model {SECRET} not found")),
    ]
    caplog.set_level(logging.DEBUG)

    for chat in cases:
        with pytest.raises(StageClassifierError) as raised:
            classifier(chat).classify(SECRET)
        assert SECRET not in str(raised.value)
        assert SECRET not in repr(raised.value)
        assert raised.value.args == (str(raised.value),)

    assert SECRET not in caplog.text


def test_invalid_response_has_no_cause_or_context_even_inside_except():
    inner = classifier(FakeChat(f"{SECRET} {{"))
    try:
        try:
            raise ValueError(SECRET)
        except ValueError:
            inner.classify(SECRET)
    except StageClassifierError as error:
        assert error.__cause__ is None
        assert error.__suppress_context__ is True
        assert [type(e) for e in chain(error)] == [StageClassifierError]


def test_ollama_down_keeps_cause_and_reason():
    original = ConnectionError("refused")

    with pytest.raises(StageClassifierError) as raised:
        classifier(FakeChat(error=original)).classify("x")

    assert raised.value.reason == "ollama_unavailable"
    assert raised.value.__cause__ is original


def test_missing_model_is_model_not_found_and_keeps_cause():
    original = StatusError(404, "model not found")

    with pytest.raises(StageClassifierError) as raised:
        classifier(FakeChat(error=original)).classify("x")

    assert raised.value.reason == "model_not_found"
    assert raised.value.__cause__ is original


def test_other_status_is_ollama_unavailable():
    with pytest.raises(StageClassifierError) as raised:
        classifier(FakeChat(error=StatusError(500, "boom"))).classify("x")

    assert raised.value.reason == "ollama_unavailable"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:11434",
        "http://localhost:11434",
        "http://[::1]:11434",
    ],
)
def test_local_urls_are_accepted(url):
    classifier(FakeChat(answer()), url=url)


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

    with pytest.raises(StageClassifierError) as raised:
        classifier(chat, url=url)

    assert raised.value.reason == "invalid_config"
    assert chat.calls == []
    if isinstance(url, str) and url:
        assert url not in str(raised.value)


@pytest.mark.parametrize("model", ["", "  ", "qwen 3", None])
def test_invalid_model_raises_invalid_config(model):
    with pytest.raises(StageClassifierError) as raised:
        classifier(FakeChat(answer()), model=model)

    assert raised.value.reason == "invalid_config"


def test_default_chat_uses_ollama_client_with_url_and_timeout(monkeypatch):
    import ollama

    created = {}

    class FakeClient:
        def __init__(self, host, timeout):
            created["host"] = host
            created["timeout"] = timeout

        def chat(self, **kwargs):
            created["kwargs"] = kwargs
            return {"message": {"content": answer()}}

    monkeypatch.setattr(ollama, "Client", FakeClient)

    reading = OllamaStageClassifier(StageClassifierSettings(URL, MODEL)).classify("x")

    assert reading.stage is ApplicationStage.INTERVIEW
    assert created["host"] == URL
    assert created["timeout"] == 120
    assert created["kwargs"]["model"] == MODEL
    assert created["kwargs"]["format"] == SCHEMA
