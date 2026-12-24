"""Per-run HTTP accounting. Never retain prompts, keys, headers or reply text."""

from contextlib import contextmanager
from math import isfinite
from time import perf_counter


# USD per million tokens, December 2026. See docs/operator_manual.md.
PRICES = {
    "openai/gpt-oss-20b": (0.17, 0.36),
    "openai/gpt-oss-120b": (0.33, 0.71),
    "qwen/qwen3.8-27b": (0.80, 4.00),
}


def counts(model, usage):
    def read(field):
        value = usage.get(field) if isinstance(usage, dict) else getattr(usage, field, None)
        return value if type(value) is int and 0 <= value < 10**10 else None

    inputs, outputs = read("prompt_tokens"), read("completion_tokens")
    total = read("total_tokens")
    estimate = None
    if inputs is not None and outputs is not None:
        if total is None:
            total = inputs + outputs
        if model in PRICES:
            prompt, completion = PRICES[model]
            estimate = round((inputs * prompt + outputs * completion) / 1_000_000, 8)
    reported = usage.get("cost") if isinstance(usage, dict) else None
    if type(reported) in (float, int) and 0 <= reported < 10**6 and isfinite(reported):
        estimate = reported
    return dict(input_tokens=inputs, output_tokens=outputs, total_tokens=total, estimated_usd=estimate)


class Usage:
    def __init__(self, previous=None):
        self.calls = list((previous or {}).get("calls", []))

    @contextmanager
    def request(self, role, model, retry):
        started = perf_counter()
        call = dict(role=role, model=model, retry=retry, status="error")
        try:
            yield call
        finally:
            call["elapsed_ms"] = round((perf_counter() - started) * 1000)
            self.calls.append(call)

    def summary(self):
        def subtotal(key):
            values = [c[key] for c in self.calls if c.get(key) is not None]
            return round(sum(values), 8) if values else None

        return {
            "calls": self.calls, "requests": len(self.calls),
            "retries": sum(c["retry"] for c in self.calls),
            "unmetered": sum(c.get("total_tokens") is None for c in self.calls),
            **{key: subtotal(key) for key in
               ("input_tokens", "output_tokens", "total_tokens", "estimated_usd", "elapsed_ms")},
        }
