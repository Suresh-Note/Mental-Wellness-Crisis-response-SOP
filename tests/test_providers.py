"""Exercise the hosted provider contract without making a live request."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from groq import APIStatusError, RateLimitError
from pydantic import ValidationError

from sop_pipeline.export import export
from sop_pipeline.workflow import model_metadata
from section_review import review
from sop_pipeline.models import Query
from sop_pipeline.providers.groq import GroqProvider


def raw_response(choices):
    return SimpleNamespace(headers={}, parse=lambda: SimpleNamespace(choices=choices))


def test_groq_defaults_to_20b_without_a_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.delenv("GROQ_FALLBACK_MODEL", raising=False)
    provider = GroqProvider(tmp_path / ".env")
    with provider.client:
        assert provider.model == provider.active_model == "openai/gpt-oss-20b"
        assert provider.fallback_model is None


def test_groq_draft_rate_limit_switches_and_records_models(tmp_path, monkeypatch):
    primary, backup = "openai/gpt-oss-20b", "test-backup"
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", primary)
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", backup)
    monkeypatch.setattr("groq._base_client.time.sleep", lambda _: None)
    calls = []

    def respond(request):
        body = json.loads(request.content)
        schema = body["response_format"]["json_schema"]
        assert schema["strict"] is True
        role = schema["name"]
        calls.append((role, body["model"]))
        if role == "draft" and body["model"] == primary:
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        decision = {
            "evidence": {"query": "discharge planning"},
            "draft": {"citation": "MHCA-98-3"},
            "review": {"supported": True, "reason": "The excerpt covers all discharges."},
        }[role]
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(decision)}
        }]})

    provider = GroqProvider(tmp_path / ".env")
    provider.client.close()
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(provider.client, "_client", client)
        result = review(provider)
        result.update(provider="groq", **model_metadata(provider, result))
        directory = export(result, tmp_path / "outputs")
    assert calls == [("evidence", primary), ("draft", primary),
                     ("draft", backup), ("review", backup)]
    assert result["status"] == "supported"
    saved = json.loads((directory / "review_summary.json").read_bytes())
    assert saved["rate_limited_model"] == primary
    assert saved["model"] == backup
    assert saved["attempts"][0]["models"] == {"evidence": primary, "draft": backup, "review": backup}


@pytest.mark.parametrize("fallback, expected", [("backup", 2), ("primary", 1), ("", 1)])
def test_rate_limit_exhaustion_is_bounded(tmp_path, monkeypatch, fallback, expected):
    monkeypatch.setenv("GROQ_MAX_WAIT_SECONDS", "0")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "primary")
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", fallback)
    provider = GroqProvider(tmp_path / ".env")
    response = httpx.Response(429, request=httpx.Request("POST", "https://example.org"),
                              headers={"retry-after": "32"})
    error = RateLimitError("private detail", response=response, body=None)
    with patch.object(provider.client.chat.completions, "create", side_effect=error) as send:
        with pytest.raises(RuntimeError, match="429.*retry in 32 seconds") as failure:
            provider.decide("evidence", {}, Query)
    assert "private detail" not in str(failure.value)
    assert send.call_count == expected


def test_groq_does_not_change_models_for_auth_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    provider = GroqProvider(tmp_path / ".env")
    response = httpx.Response(401, request=httpx.Request("POST", "https://example.org"))
    error = APIStatusError("bad credentials", response=response, body=None)
    with patch.object(provider.client.chat.completions, "create", side_effect=error) as send:
        with pytest.raises(RuntimeError, match="401"):
            provider.decide("evidence", {}, Query)
    assert send.call_count == 1


def test_groq_submits_schema_and_validates_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    provider = GroqProvider(tmp_path / ".env")
    message = SimpleNamespace(content='{"query":"discharge planning"}')
    response = raw_response([SimpleNamespace(finish_reason="stop", message=message)])
    with patch.object(provider.client.chat.completions, "create", return_value=response) as send:
        decision = provider.decide("evidence", {}, Query)

    assert send.call_args.kwargs["response_format"]["json_schema"]["schema"] == Query.model_json_schema()
    assert decision == {"query": "discharge planning"}


@pytest.mark.parametrize("choices", [
    [],
    [SimpleNamespace(finish_reason="length", message=SimpleNamespace(content='{"query":"test"}'))],
    [SimpleNamespace(finish_reason="stop", message=None)],
])
def test_groq_rejects_incomplete_decision(tmp_path, monkeypatch, choices):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    provider = GroqProvider(tmp_path / ".env")
    with patch.object(provider.client.chat.completions, "create", return_value=raw_response(choices)):
        with pytest.raises(RuntimeError, match="Groq returned"):
            provider.decide("evidence", {}, Query)


@pytest.mark.parametrize(
    "content",
    ["not JSON", '{"query":null}', '{"query":"discharge planning","extra":"unexpected"}'],
    ids=["invalid-json", "invalid-field-type", "unexpected-field"],
)
def test_groq_rejects_malformed_structured_decisions(tmp_path, monkeypatch, content):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    provider = GroqProvider(tmp_path / ".env")
    message = SimpleNamespace(content=content)
    response = raw_response([SimpleNamespace(finish_reason="stop", message=message)])

    with patch.object(provider.client.chat.completions, "create", return_value=response):
        with pytest.raises(ValidationError):
            provider.decide("evidence", {}, Query)
