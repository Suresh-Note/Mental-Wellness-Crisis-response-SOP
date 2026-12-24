"""Groq scheduling tests with a simulated clock, SDK transport and synthetic data."""

from types import SimpleNamespace
import json

import httpx
import pytest

from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.export import response_visible
from sop_pipeline.models import Query
from sop_pipeline.progress import track
from sop_pipeline.providers import groq, quota
from sop_pipeline.providers.groq import GroqProvider, ProviderLimitError
from sop_pipeline.workflow import model_metadata
from test_groq_clinical import REPLY


class Clock:
    def __init__(self):
        self.sleeps = []
        self.now = 10000

    def monotonic(self):
        return self.now

    def time(self):
        return self.now

    def sleep(self, delay):
        self.sleeps.append(delay)
        self.now += delay


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(groq, "time", clock)
    monkeypatch.setattr(quota, "time", clock)
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    monkeypatch.delenv("GROQ_FALLBACK_MODEL", raising=False)
    monkeypatch.delenv("GROQ_SECOND_FALLBACK_MODEL", raising=False)
    monkeypatch.delenv("GROQ_MAX_WAIT_SECONDS", raising=False)
    return clock


def reply(answer, headers=None, total=200):
    return httpx.Response(200, headers=headers, json={
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(answer)}}],
        "usage": {"total_tokens": total, "prompt_tokens": total-100, "completion_tokens": 100},
    })


def local_client(tmp_path, transport):
    provider = GroqProvider(tmp_path / ".env")
    provider.client.close()
    provider.client._client = httpx.Client(transport=httpx.MockTransport(transport))
    return provider


def test_automatic_routing_respects_pinned_model_and_usage(tmp_path, clock, monkeypatch):
    from sop_pipeline.agents.wording import Wording

    large = "openai/gpt-oss-120b"
    small = "openai/gpt-oss-20b"
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setenv("GROQ_SECOND_FALLBACK_MODEL", large)
    provider = local_client(tmp_path, lambda req: reply(REPLY))
    request = {"request_context": {"intent": "professional guidance"}}
    with provider.client:
        provider.decide("consultation", request, Wording)
        assert model_metadata(provider, {"chapters": []}) == {"model": large, "model_route": "complex_task"}
        provider.pin(small)
        provider.decide("consultation", request, Wording)
        assert provider.active_model == small
    assert [call["model"] for call in provider.usage.calls] == [large, small]
    assert provider.usage.summary()["total_tokens"] == 400


@pytest.mark.parametrize("text, expected", [
    ("2m59.56s", 180), ("250ms", 1), ("1h2m5s", 3725), ("13.4", 14), ("unknown", None),
])
def test_groq_reset_durations(text, expected):
    assert quota.seconds(text) == expected


def test_header_budget_is_shared_and_waits_only_when_needed(tmp_path, clock):
    responses = iter([
        reply({"query": "a"}, {"x-ratelimit-remaining-tokens": "40", "x-ratelimit-reset-tokens": "7.66s"}),
        reply({"query": "b"}, {"x-ratelimit-remaining-tokens": "7000", "x-ratelimit-reset-tokens": "1m",
                               "x-ratelimit-remaining-requests": "95", "x-ratelimit-reset-requests": "2h"}),
        reply({"query": "c"}, {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "2m1s"}),
        reply({"query": "d"}),
    ])
    first = local_client(tmp_path, lambda req: next(responses))
    second = local_client(tmp_path, lambda req: next(responses))
    events = []
    with track(events.append), first.client, second.client:
        assert first.decide("evidence", {}, Query)["query"] == "a"
        assert second.decide("evidence", {}, Query)["query"] == "b"
        assert second.decide("evidence", {}, Query)["query"] == "c"
        assert clock.sleeps == [8]
        assert first.decide("evidence", {}, Query)["query"] == "d"
    assert clock.sleeps == [8, 121]
    assert [e["tokens"] for e in events if e["stage"] == "quota_usage"] == [200]*4
    assert all("test-key" not in str(e) for e in events)


def test_measure_recent_usage_when_remaining_tokens_omitted(tmp_path, clock):
    provider = local_client(tmp_path, lambda req: reply({"query": "test"}, total=7900))
    with provider.client:
        provider.decide("evidence", {}, Query)
        provider.decide("evidence", {}, Query)
    assert clock.sleeps == [60]


PRIMARY = "openai/gpt-oss-20b"
BACKUP = "qwen/qwen3.8-27b"


@pytest.mark.parametrize("writer,expected", [
    (PRIMARY, BACKUP), ("openai/gpt-oss-120b", BACKUP), (BACKUP, PRIMARY),
])
def test_manual_writer_has_independent_review_without_writer_fallback(tmp_path, clock, monkeypatch, writer, expected):
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", BACKUP)
    monkeypatch.setenv("GROQ_SECOND_FALLBACK_MODEL", "openai/gpt-oss-120b")
    monkeypatch.delenv("GROQ_REVIEW_MODEL", raising=False)
    provider = local_client(tmp_path, lambda _: pytest.fail("Selection alone should never make a request"))
    with provider.client:
        provider.pin(writer)
        assert provider.wording_reviewer(writer, uncertain=False) is provider
        reviewer = provider.wording_reviewer(writer, uncertain=True)
        assert reviewer.active_model == expected
        assert writer not in (reviewer.model, reviewer.fallback_model, reviewer.second_fallback)
        assert reviewer.usage is provider.usage and reviewer.wait_budget is provider.wait_budget
        assert provider.active_model == writer and provider.fallback_model is provider.second_fallback is None


def test_review_quota_excludes_the_writer_and_preserves_its_identity(tmp_path, clock, monkeypatch):
    from sop_pipeline.agents.wording import WordingReview

    large = "openai/gpt-oss-120b"
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", BACKUP)
    monkeypatch.setenv("GROQ_SECOND_FALLBACK_MODEL", large)
    monkeypatch.delenv("GROQ_REVIEW_MODEL", raising=False)
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(body["model"])
        if body["model"] == BACKUP:
            return httpx.Response(429, headers={"retry-after": "360"}, json={"error": {"message": "quota"}})
        return reply({"checked_citations": ["WHO-PFA-14"], "issues": [], "unsupported_citations": []})

    provider = local_client(tmp_path, respond)
    with provider.client:
        provider.pin(large)
        reviewer = provider.wording_reviewer(large, uncertain=True)
        reviewer.decide("check_wording", {}, WordingReview)
        assert calls == [BACKUP, PRIMARY] and not clock.sleeps
        assert provider.active_model == large and reviewer.active_model == PRIMARY
        assert provider.usage.summary()["requests"] == 2


def test_review_precedence_and_no_alternative(tmp_path, clock, monkeypatch):
    monkeypatch.setenv("GROQ_REVIEW_MODEL", PRIMARY)
    provider = local_client(tmp_path, lambda _: pytest.fail("Unexpected request"))
    with provider.client:
        provider.pin(PRIMARY)
        assert provider.wording_reviewer(PRIMARY, uncertain=True) is None
        provider.pin(BACKUP)
        reviewer = provider.wording_reviewer(BACKUP, uncertain=True)
        assert reviewer.active_model == PRIMARY and reviewer.fallback_model is None


def test_second_groq_backup_and_explicit_pin(tmp_path, monkeypatch, clock):
    large = "openai/gpt-oss-120b"
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", BACKUP)
    monkeypatch.setenv("GROQ_SECOND_FALLBACK_MODEL", large)
    calls = []

    def respond(request):
        body = json.loads(request.content)
        assert request.url.host == "api.groq.com"
        calls.append(body["model"])
        if body["model"] != large:
            return httpx.Response(429, headers={"retry-after": "77"}, json={"error": {"message": "quota"}})
        assert body["reasoning_effort"] == "low"
        return reply({"query": "example"})

    provider = local_client(tmp_path, respond)
    assert provider.decide("evidence", {}, Query)["query"] == "example"
    assert calls == [PRIMARY, BACKUP, large]
    assert model_metadata(provider, {"sections": {}}) == {"model": large, "rate_limited_model": PRIMARY}
    provider.pin(large)
    assert provider.model == provider.active_model == large
    assert provider.fallback_model is None and provider.second_fallback is None
    provider.client.close()


@pytest.mark.parametrize(("headers", "reason"), [
    ({"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "23h58m",
      "x-ratelimit-remaining-tokens": "6212"}, "request allowance"),
    ({"x-ratelimit-remaining-tokens": "1", "x-ratelimit-reset-tokens": "24s"}, "token allowance"),
])
def test_saved_quota_switches_before_another_request(tmp_path, monkeypatch, clock, headers, reason):
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", BACKUP)
    monkeypatch.setenv("GROQ_MAX_WAIT_SECONDS", "0")
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(body["model"])
        assert body["response_format"]["json_schema"]["strict"] is True
        if len(calls) == 1:
            return reply({"query": "first"}, headers)
        assert body["reasoning_effort"] == "none"
        return reply({"query": "second"})

    first = local_client(tmp_path, respond)
    second = local_client(tmp_path, respond)
    events = []
    with track(events.append), first.client, second.client:
        first.decide("evidence", {}, Query)
        assert second.decide("evidence", {}, Query) == {"query": "second"}
    assert calls == [PRIMARY, BACKUP] and not clock.sleeps
    switch, = [e for e in events if e["stage"] == "model_switch"]
    assert (switch["previous_model"], switch["model"], switch["reason"]) == (PRIMARY, BACKUP, reason)


@pytest.mark.parametrize("budget", [0, 30])
def test_both_limited_use_earliest_reset(tmp_path, clock, monkeypatch, budget):
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", BACKUP)
    monkeypatch.setenv("GROQ_MAX_WAIT_SECONDS", str(budget))
    calls = []

    def respond(request):
        calls.append(json.loads(request.content)["model"])
        if len(calls) <= 2:
            delay = "12" if len(calls) == 1 else "86300"
            return httpx.Response(429, headers={"retry-after": delay})
        return reply({"query": "verified"})

    provider = local_client(tmp_path, respond)
    with provider.client:
        if not budget:
            with pytest.raises(ProviderLimitError) as error:
                provider.decide("evidence", {}, Query)
            assert error.value.retry_after == 12
            assert calls == [PRIMARY, BACKUP] and not clock.sleeps
        else:
            assert provider.decide("evidence", {}, Query) == {"query": "verified"}
            assert calls == [PRIMARY, BACKUP, PRIMARY] and clock.sleeps == [12]
            assert provider.active_model == PRIMARY


@pytest.mark.parametrize("recover_primary", [False, True])
def test_zero_daily_requests_still_finishes_clinical_review(tmp_path, clock, monkeypatch, recover_primary):
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", BACKUP)
    primary = quota.window_for(PRIMARY)
    primary.success({"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "23h58m",
                     "x-ratelimit-remaining-tokens": "6212"}, None)
    calls = []

    def respond(request):
        body = json.loads(request.content)
        role = body["response_format"]["json_schema"]["name"]
        calls.append((role, body["model"]))
        if role == "clinical_review":
            rows = json.loads(body["messages"][-1]["content"])["rows"]
            assert len(rows) == 20
            return reply({"decisions": [dict(key=r["key"], citation=r["citation"], verdict="supported")
                                        for r in rows]})
        if role == "consultation":
            if recover_primary:
                clock.now += 86400
                return reply(REPLY, {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "2h"})
            return reply(REPLY)
        assert role == "check_wording"
        return reply({"issues": [], "checked_citations": [s["citation"] for s in REPLY["suggestions"]]})

    provider = local_client(tmp_path, respond)
    with provider.client:
        report = build_clinical(provider, consultation_request(role="Psychiatrist", service_profile="sample"))
    reviewer = PRIMARY if recover_primary else BACKUP
    assert calls == [("clinical_review", BACKUP), ("consultation", BACKUP), ("check_wording", reviewer)]
    assert not clock.sleeps and response_visible(report)
    assert len(report["audit"]["service"]["verified"]) == 15
    assert report["audit"]["publication"] == "blocked"
    assert model_metadata(provider, report)["model"] == reviewer
    provider.active_model = PRIMARY
    assert model_metadata(provider, report)["model"] == reviewer


def test_two_throttled_models_finish_same_verification_after_wait(clock, tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", "qwen/qwen3.8-27b")
    calls = []

    def respond(request):
        body = json.loads(request.content)
        role = body["response_format"]["json_schema"]["name"]
        data = json.loads(body["messages"][-1]["content"])
        calls.append((role, body["model"], data))
        if len(calls) in (1, 4, 5):
            delay = {1: "864", 4: "13", 5: "2m1s"}[len(calls)]
            return httpx.Response(429, headers={"retry-after": delay}, json={"error": {"message": "quota"}})
        if role == "clinical_review":
            return reply({"decisions": [dict(key=r["key"], citation=r["citation"], verdict="supported")
                                        for r in data["rows"]]})
        if role == "consultation":
            return reply(REPLY)
        return reply({"issues": [], "checked_citations": [s["citation"] for s in REPLY["suggestions"]]})

    provider = local_client(tmp_path, respond)
    events = []
    with track(events.append), provider.client:
        result = build_clinical(provider, consultation_request(role="Psychiatrist"))
    assert response_visible(result) and result["response"]["opening"] == REPLY["opening"]
    assert [c[0] for c in calls] == ["clinical_review", "clinical_review", "consultation",
                                     "check_wording", "check_wording", "check_wording"]
    assert calls[-1] == calls[-2] == calls[-3]
    assert clock.sleeps == [13, 121]
    assert all(e["section"] == "check_wording" for e in events if e["stage"] == "quota_wait")
    assert REPLY["opening"] not in json.dumps(events)
    assert result["wording_review"]["attempts"][0]["checked"] is True


def test_wait_budget_and_persistent_429_are_bounded(tmp_path, monkeypatch, clock):
    monkeypatch.setenv("GROQ_MAX_WAIT_SECONDS", "20")
    provider = local_client(tmp_path, lambda req: httpx.Response(429, headers={"retry-after": "13"}))
    with provider.client, pytest.raises(ProviderLimitError) as error:
        provider.decide("evidence", {}, Query)
    assert error.value.retry_after == 13 and clock.sleeps == [13]
    assert quota.retry_delay({"retry-after": "nonsense"}) == 60


def test_repeated_short_429_cannot_loop_forever(tmp_path, clock):
    provider = local_client(tmp_path, lambda req: httpx.Response(429, headers={"retry-after": "0"}))
    with provider.client, pytest.raises(ProviderLimitError):
        provider.decide("evidence", {}, Query)
    assert len(clock.sleeps) == groq.MAX_QUOTA_RETRIES
