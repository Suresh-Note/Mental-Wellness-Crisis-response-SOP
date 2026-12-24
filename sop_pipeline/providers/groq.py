"""Groq adapter for schema-constrained agent decisions."""

import os
import time
from pathlib import Path

from dotenv import dotenv_values
from groq import APIConnectionError, APIError, APITimeoutError, Groq, RateLimitError
from pydantic import BaseModel

from ..progress import notify
from .hosted import (GROQ_MODELS, HostedProvider, InvalidDecisionError, ProviderLimitError,
                     ProviderTimeoutError, ProviderUnavailableError)
from .quota import WaitBudget, retry_delay, token_estimate, window_for
from .usage import Usage, counts

MAX_QUOTA_RETRIES = 8


class GroqProvider(HostedProvider):
    name = "groq"

    def __init__(self, env_path: Path):
        config = {**dotenv_values(env_path), **os.environ}
        self.local_models = config.get("SOP_LOCAL_MODELS") or "auto"
        self.review_model = config.get("GROQ_REVIEW_MODEL") or None
        if self.review_model and self.review_model not in GROQ_MODELS:
            raise ValueError("Choose a listed Groq model for GROQ_REVIEW_MODEL.")
        if not config.get("GROQ_API_KEY"):
            raise ValueError("Set GROQ_API_KEY for the Groq provider.")
        self.model = config.get("GROQ_MODEL") or "openai/gpt-oss-20b"
        fallback = config.get("GROQ_FALLBACK_MODEL")
        self.fallback_model = fallback if fallback and fallback != self.model else None
        second = config.get("GROQ_SECOND_FALLBACK_MODEL")
        if second and second not in (self.model, self.fallback_model):
            if self.fallback_model:
                self.second_fallback = second
            else:
                self.fallback_model = second
        # Keep the same-provider review pool independent of the writer selection.
        # With the bundled settings both GPT writers prefer Qwen for a second opinion.
        self.review_candidates = tuple(
            m for m in (self.fallback_model, self.model, self.second_fallback) if m in GROQ_MODELS
        )
        self.active_model = self.model
        self.usage = Usage()
        self.supports_patches = True
        self.complex_route = False
        limit = config.get("GROQ_MAX_WAIT_SECONDS") or "1800"
        if not limit.isdecimal() or len(limit) > 6:
            raise ValueError("GROQ_MAX_WAIT_SECONDS must be a non-negative whole number.")
        self.wait_budget = WaitBudget(int(limit))
        self.client = Groq(
            api_key=config["GROQ_API_KEY"],
            base_url="https://api.groq.com",
            timeout=45,
            max_retries=0,  # The scheduler controls retries and cooldowns.
        )

    def decide(self, role: str, context: dict, schema: type[BaseModel]) -> dict:
        request = self.request_body(role, context, schema)
        # Only the default Groq chain may route complex work to its configured 120B.
        large = "openai/gpt-oss-120b"
        complex_task = (context.get("request_context", {}).get("intent") in
                        {"professional guidance", "group support"} or "change_strategy" in context)
        if (role in {"consultation", "repair_suggestion"} and complex_task
                and self.model == "openai/gpt-oss-20b" and self.active_model != large
                and large in (self.fallback_model, self.second_fallback)):
            window = window_for(large)
            with window.lock:
                if not window.delay(token_estimate(request))[0]:
                    self.active_model = large
                    self.complex_route = True
                    notify("reasoning_route", role, model=large)
        response = self._scheduled(role, request)
        if not response.choices:
            raise InvalidDecisionError(f"Groq returned no choices for {role}.")
        choice = response.choices[0]
        if choice.finish_reason != "stop" or not choice.message or not choice.message.content:
            raise InvalidDecisionError(f"Groq returned an incomplete {role} decision.")
        return schema.model_validate_json(choice.message.content).model_dump()

    def _scheduled(self, role, request):
        estimate = token_estimate(request)
        throttles = transient = requests = 0
        while True:
            model = self.active_model
            window = window_for(model)
            with window.lock:
                delay, reason = window.delay(estimate)
                if not delay:
                    notify("provider_call", role, model=model, estimated_tokens=estimate)
                    try:
                        with self.usage.request(role, model, requests > 0) as call:
                            requests += 1
                            raw = self._request(role, request)
                            response = raw.parse()
                            call.update(status="received", **counts(model, getattr(response, "usage", None)))
                    except RateLimitError as error:
                        call["status"] = "rate_limited"
                        delay = retry_delay(error.response.headers)
                        window.blocked_until = time.monotonic() + delay
                        reason = "provider cooldown"
                        throttles += 1
                    except (ProviderTimeoutError, ProviderUnavailableError):
                        if transient:
                            raise
                        transient += 1
                        delay, reason = 1, "temporary service interruption"
                    else:
                        total = window.success(raw.headers, getattr(response, "usage", None))
                        notify("quota_usage", role, model=model, tokens=total,
                               tokens_remaining=window.tokens, requests_remaining=window.requests)
                        return response

            if reason == "temporary service interruption":
                time.sleep(delay)
                continue

            # Check one quota window at a time. Groq never falls back to a paid external route.
            wait_for = model
            for other in (self.model, self.fallback_model, self.second_fallback):
                if not other or other == model:
                    continue
                alternative = window_for(other)
                with alternative.lock:
                    other_delay, other_reason = alternative.delay(estimate)
                if not other_delay and throttles <= MAX_QUOTA_RETRIES:
                    self.active_model = other
                    self.complex_route = False
                    notify("model_switch", role, model=other, previous_model=model, reason=reason)
                    break
                if 0 < other_delay < delay:
                    wait_for, delay, reason = other, other_delay, other_reason

            if self.active_model != model:
                continue
            if throttles > MAX_QUOTA_RETRIES or not self.wait_budget.wait(role, wait_for, reason, delay, estimate):
                raise ProviderLimitError(role, str(delay))

    def _request(self, role, request):
        if self.active_model.startswith("openai/gpt-oss-"):
            request = {**request, "reasoning_effort": "low", "include_reasoning": False}
        elif self.active_model == "qwen/qwen3.8-27b":
            # Use instruct mode so the completion budget is available for the JSON decision.
            request = {**request, "reasoning_effort": "none"}
        try:
            return self.client.chat.completions.with_raw_response.create(model=self.active_model, **request)
        except RateLimitError:
            raise
        except APITimeoutError:
            raise ProviderTimeoutError(f"Groq {role} timed out after request retries.") from None
        except APIConnectionError:
            raise ProviderUnavailableError("Groq connection failed after request retries.") from None
        except APIError as error:
            status = getattr(error, "status_code", None) or type(error).__name__
            if status == 400 and role in {"chapter_guides", "check_guides"}:
                raise InvalidDecisionError(f"Groq rejected the structured {role} request.") from None
            if isinstance(status, int) and status >= 500:
                raise ProviderUnavailableError(f"Groq service unavailable ({status}).") from None
            raise RuntimeError(f"Groq {role} request failed ({status}).") from None
