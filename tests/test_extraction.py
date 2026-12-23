from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.domain.models import FACT_FIELDS, estimate_tokens
from app.extraction import (
    ExtractionError,
    LlmStatus,
    LlmUnavailableError,
    OllamaClient,
    ProposedFact,
    build_json_schema,
    build_messages,
    normalize_note,
)
from app.extraction.prompt import SYSTEM_PROMPT


class FakeClient:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[list[dict[str, str]], dict[str, object]]] = []

    def chat_json(self, messages: list[dict[str, str]], schema: dict[str, object]) -> str:
        self.calls.append((messages, schema))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_schema_and_prompt_contract() -> None:
    schema = build_json_schema()
    assert schema["required"] == ["fields"]
    assert schema["additionalProperties"] is False
    assert schema["type"] == "object"
    fields_schema = schema["properties"]["fields"]
    assert fields_schema["type"] == "object"
    assert fields_schema["additionalProperties"] is False
    props = fields_schema["properties"]
    assert set(props.keys()) == set(FACT_FIELDS.keys())
    assert len(props) == 16
    assert props["age"]["type"] == "integer"
    assert props["age"]["minimum"] == 0 and props["age"]["maximum"] == 120
    assert props["sector"]["type"] == "string"
    assert props["sector"]["enum"] == ["manufacturing", "service", "trading"]
    assert props["family_availed_pmegp"]["type"] == "boolean"
    assert props["own_contribution_pct"]["type"] == "number"
    assert "citations" not in json.dumps(schema)

    note = "Synthetic applicant age 24 in manufacturing. " + " ".join(["word"] * 200)
    messages = build_messages(note)
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[0]["content"] == SYSTEM_PROMPT
    assert note not in messages[0]["content"]
    assert "<applicant_note>" in messages[1]["content"]
    assert note in messages[1]["content"]
    total = sum(estimate_tokens(m["content"]) for m in messages)
    assert total <= 2500
    for needle in ["canonical", "untrusted", "JSON only", "Never output citations"]:
        assert needle.lower() in SYSTEM_PROMPT.lower()
    for field_name in FACT_FIELDS:
        assert field_name in SYSTEM_PROMPT


def test_normalize_note_valid_ordering_and_types() -> None:
    payload = json.dumps(
        {
            "fields": {
                "own_contribution_pct": "10.5",
                "sector": "trading",
                "age": 31,
            }
        }
    )
    fake = FakeClient([payload])
    facts = normalize_note("synthetic note", fake)  # type: ignore[arg-type]
    assert all(isinstance(f, ProposedFact) for f in facts)
    assert [f.field_path for f in facts] == [
        "age",
        "sector",
        "own_contribution_pct",
    ]
    assert facts[0].value == 31
    assert facts[1].value == "trading"
    assert facts[2].value == Decimal("10.5")
    assert len(fake.calls) == 1
    assert fake.calls[0][1]["required"] == ["fields"]


@pytest.mark.parametrize(
    "bad_payload",
    [
        json.dumps({"fields": {"age": 24}, "citations": []}),
        json.dumps({"fields": {"age": 24, "unknown_field": 1}}),
        json.dumps({"fields": {"sector": "space"}}),
        json.dumps({"fields": {"own_contribution_pct": 10.5}}),
        json.dumps({"fields": {"age": True}}),
        json.dumps({"fields": []}),
        json.dumps({"age": 24}),
        "not json at all",
    ],
)
def test_normalize_note_rejects_strict_invalid_payloads(bad_payload: str) -> None:
    fake = FakeClient([bad_payload])
    with pytest.raises(ExtractionError) as exc:
        normalize_note("synthetic note", fake, max_repairs=0)  # type: ignore[arg-type]
    assert exc.value.code == "llm_invalid_output"
    assert len(fake.calls) == 1


def test_normalize_note_one_repair_then_success_or_failure() -> None:
    canary_note = "CANARY-NOTE-RAWTEXT-12345"
    good = json.dumps({"fields": {"age": 24, "sector": "service"}})
    fake = FakeClient([json.dumps({"fields": {"age": 24}, "x": 1}), good])
    facts = normalize_note(canary_note, fake, max_repairs=1)  # type: ignore[arg-type]
    assert [f.field_path for f in facts] == ["age", "sector"]
    assert len(fake.calls) == 2
    repair_messages = fake.calls[1][0]
    repair_text = " ".join(m["content"] for m in repair_messages)
    assert canary_note not in repair_text
    assert "invalid" in repair_text.lower()

    fake_fail = FakeClient(["bad", "still bad"])
    with pytest.raises(ExtractionError) as exc:
        normalize_note("note", fake_fail, max_repairs=1)  # type: ignore[arg-type]
    assert exc.value.code == "llm_invalid_output"
    assert len(fake_fail.calls) == 2


def test_normalize_note_llm_unavailable_maps_error() -> None:
    fake = FakeClient([LlmUnavailableError("down")])
    with pytest.raises(ExtractionError) as exc:
        normalize_note("synthetic note", fake)  # type: ignore[arg-type]
    assert exc.value.code == "llm_unavailable"


def test_ollama_client_loopback_validation() -> None:
    with pytest.raises(ValueError):
        OllamaClient("http://10.0.0.5:11434", "qwen2.5:1.5b")
    with pytest.raises(ValueError):
        OllamaClient("http://example.com:11434", "qwen2.5:1.5b")
    c = OllamaClient("127.0.0.1:11434", "qwen2.5:1.5b")
    try:
        assert c.base_url == "http://127.0.0.1:11434"
    finally:
        c.close()
    c2 = OllamaClient("http://localhost:11434/", "qwen2.5:1.5b")
    try:
        assert c2.base_url == "http://localhost:11434"
    finally:
        c2.close()


def _mock_client(handler, base_url: str = "http://127.0.0.1:11434") -> OllamaClient:
    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(transport=transport, follow_redirects=False)
    return OllamaClient(
        base_url,
        "qwen2.5:1.5b",
        health_timeout_s=0.5,
        extract_timeout_s=2.0,
        http_client=http_client,
    )


def test_ollama_preflight_modes_and_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:1.5b"}]})
        if request.url.path == "/api/ps":
            if handler.vram is None:
                return httpx.Response(200, json={"models": []})
            return httpx.Response(
                200,
                json={"models": [{"name": "qwen2.5:1.5b", "size_vram": handler.vram}]},
            )
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.3.1"})
        return httpx.Response(404, json={})

    handler.vram = 1024  # type: ignore[attr-defined]
    client = _mock_client(handler)
    status = client.preflight()
    assert isinstance(status, LlmStatus)
    assert status.reachable is True
    assert status.model_present is True
    assert status.mode == "gpu"
    assert status.ollama_version == "0.3.1"
    client.close()

    handler.vram = 0  # type: ignore[attr-defined]
    client = _mock_client(handler)
    assert client.preflight().mode == "cpu"
    client.close()

    handler.vram = None  # type: ignore[attr-defined]
    client = _mock_client(handler)
    assert client.preflight().mode == "unknown"
    client.close()

    def no_model(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": []})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        return httpx.Response(404, json={})

    client = _mock_client(no_model)
    status = client.preflight()
    assert status.reachable is True
    assert status.model_present is False
    client.close()

    def fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    client = _mock_client(fail)
    with pytest.raises(LlmUnavailableError):
        client.preflight()
    client.close()

    def raise_connect(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = _mock_client(raise_connect)
    with pytest.raises(LlmUnavailableError):
        client.preflight()
    client.close()


def test_ollama_chat_json_request_shape_and_errors() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            captured["method"] = request.method
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200, json={"message": {"role": "assistant", "content": '{"fields":{}}'}}
            )
        return httpx.Response(404, json={})

    schema = build_json_schema()
    messages = build_messages("synthetic note")
    client = _mock_client(handler)
    content = client.chat_json(messages, schema)
    assert content == '{"fields":{}}'
    assert captured["method"] == "POST"
    body = captured["body"]
    assert body["model"] == "qwen2.5:1.5b"
    assert body["stream"] is False
    assert body["format"] == schema
    assert body["options"] == {"temperature": 0, "seed": 0, "num_ctx": 4096}
    assert body["keep_alive"] == "10m"
    client.close()

    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:9/x"})

    client = _mock_client(redirect)
    with pytest.raises(LlmUnavailableError):
        client.chat_json(messages, schema)
    client.close()

    def malformed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"not_message": True})

    client = _mock_client(malformed)
    with pytest.raises(LlmUnavailableError):
        client.chat_json(messages, schema)
    client.close()
