"""Groq adapter for schema-constrained agent decisions."""

import os
import time
from pathlib import Path

from dotenv import dotenv_values
from groq import APIConnectionError, APIError, APITimeoutError, Groq, RateLimitError
from pydantic import BaseModel

from ..progress import notify
from .base import messages
from .quota import WaitBudget, retry_delay, token_estimate, window_for

MAX_QUOTA_RETRIES = 8


class ProviderTimeoutError(RuntimeError):
    """The provider exhausted its request retries."""


class ProviderUnavailableError(RuntimeError):
    """Transient service failure after the SDK retry budget."""


class ProviderLimitError(RuntimeError):
    def __init__(self, role, delay):
        self.retry_after = int(delay) if delay.isdecimal() and len(delay) <= 8 else None
        advice = (f"Please retry in {self.retry_after} seconds."
                  if self.retry_after is not None else "Please try again later.")
        super().__init__(f"Groq rate limit reached (429) during {role}. {advice}")


class GroqProvider:
    def __init__(self, env_path: Path):
        config = {**dotenv_values(env_path), **os.environ}
        if not config.get("GROQ_API_KEY"):
            raise ValueError("Set GROQ_API_KEY for the Groq provider.")
        self.model = config.get("GROQ_MODEL") or "openai/gpt-oss-20b"
        fallback = config.get("GROQ_FALLBACK_MODEL")
        self.fallback_model = fallback if fallback and fallback != self.model else None
        self.active_model = self.model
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
        request = {
            "temperature": 0,
            "max_completion_tokens": {"route": 400, "clinical_review": 3200, "consultation": 1500,
                                      "check_wording": 900}.get(role, 1024),
            "messages": messages(role, context),
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": role, "strict": True, "schema": schema.model_json_schema()},
            },
        }
        response = self._scheduled(role, request)
        if not response.choices:
            raise RuntimeError(f"Groq returned no choices for {role}.")
        choice = response.choices[0]
        if choice.finish_reason != "stop" or not choice.message or not choice.message.content:
            raise RuntimeError(f"Groq returned an incomplete {role} decision.")
        return schema.model_validate_json(choice.message.content).model_dump()

    def _scheduled(self, role, request):
        estimate = token_estimate(request)
        throttles = transient = 0
        while True:
            model = self.active_model
            window = window_for(model)
            with window.lock:
                delay, reason = window.delay(estimate)
                if not delay:
                    notify("provider_call", role, model=model, estimated_tokens=estimate)
                    try:
                        raw = self._request(role, request)
                    except RateLimitError as error:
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
                        response = raw.parse()
                        total = window.success(raw.headers, getattr(response, "usage", None))
                        notify("quota_usage", role, model=model, tokens=total,
                               tokens_remaining=window.tokens, requests_remaining=window.requests)
                        return response

            if reason == "temporary service interruption":
                time.sleep(delay)
                continue

            # Check the other model for both a 429 and quota known from a prior response.
            # Never hold both locks. The next iteration checks capacity again before sending.
            wait_for = model
            if self.fallback_model:
                other = self.fallback_model if model == self.model else self.model
                alternative = window_for(other)
                with alternative.lock:
                    other_delay, other_reason = alternative.delay(estimate)
                if not other_delay and throttles <= MAX_QUOTA_RETRIES:
                    self.active_model = other
                    notify("model_switch", role, model=other, previous_model=model, reason=reason)
                    continue
                if 0 < other_delay < delay:
                    wait_for, delay, reason = other, other_delay, other_reason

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
            if isinstance(status, int) and status >= 500:
                raise ProviderUnavailableError(f"Groq service unavailable ({status}).") from None
            raise RuntimeError(f"Groq {role} request failed ({status}).") from None
