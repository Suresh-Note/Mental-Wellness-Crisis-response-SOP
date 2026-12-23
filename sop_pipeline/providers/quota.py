"""Per-model admission control shared by Groq runs in this process."""

from collections import deque
from email.utils import parsedate_to_datetime
from functools import lru_cache
import json
from math import ceil, isfinite
import re
from threading import Lock
import time

from ..progress import notify


def seconds(value):
    """Groq durations include values such as 7.66s, 2m59.56s and 500ms."""
    text = str(value or "").strip().lower()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        result = float(text)
    elif re.fullmatch(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h|d))+", text):
        scale = {"d": 86400, "h": 3600, "m": 60, "s": 1, "ms": .001}
        result = sum(float(n) * scale[unit] for n, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", text))
    else:
        return None
    return ceil(result) if isfinite(result) else None


def retry_delay(headers):
    value = headers.get("retry-after", "")
    delay = seconds(value)
    if delay is None and value:
        try:
            delay = ceil(parsedate_to_datetime(value).timestamp() - time.time())
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    if delay is None:
        if headers.get("x-ratelimit-remaining-requests") == "0":
            delay = seconds(headers.get("x-ratelimit-reset-requests"))
        delay = delay or seconds(headers.get("x-ratelimit-reset-tokens")) or 60
    return max(1, delay)


def token_estimate(request):
    """Conservative planning estimate only. The provider supplies actual usage."""
    prompt = json.dumps([request["messages"], request["response_format"]], ensure_ascii=False)
    return ceil(len(prompt.encode("utf-8")) / 3) + 64 + request["max_completion_tokens"]


def number(headers, key):
    value = headers.get("x-ratelimit-" + key, "")
    return int(value) if value.isdecimal() and len(value) < 13 else None


class Window:
    """Hold the lock through one HTTP attempt, never through a cooldown."""

    def __init__(self):
        self.lock = Lock()
        self.blocked_until = 0
        self.token_reset = 0
        self.request_reset = 0
        self.tokens = None
        self.requests = None
        self.limit = 8000
        self.usage = deque()

    def delay(self, estimate):
        now = time.monotonic()
        if self.blocked_until > now:
            return ceil(self.blocked_until - now), "provider cooldown"
        if self.requests == 0 and self.request_reset > now:
            return ceil(self.request_reset - now), "request allowance"
        # A single large call cannot accumulate more than one full window.
        required = min(estimate, self.limit)
        if self.tokens is not None:
            if self.tokens < required and self.token_reset > now:
                return ceil(self.token_reset - now), "token allowance"
        else:
            # Use measured usage when an intermediary omits the remaining-token header.
            while self.usage and self.usage[0][0] <= now - 60:
                self.usage.popleft()
            if sum(count for _, count in self.usage) + required > self.limit:
                return ceil(self.usage[0][0] + 60 - now), "recent token usage"
        return 0, ""

    def success(self, headers, usage):
        now = time.monotonic()
        self.limit = number(headers, "limit-tokens") or self.limit
        self.tokens = number(headers, "remaining-tokens")
        self.requests = number(headers, "remaining-requests")
        self.token_reset = now + (seconds(headers.get("x-ratelimit-reset-tokens")) or 60)
        self.request_reset = now + (seconds(headers.get("x-ratelimit-reset-requests")) or 60)
        while self.usage and self.usage[0][0] <= now - 60:
            self.usage.popleft()
        total = getattr(usage, "total_tokens", None)
        if total:
            self.usage.append((now, total))
        return total


@lru_cache(maxsize=32)
def window_for(model):
    return Window()


class WaitBudget:
    """Account for cumulative waiting separately from individual HTTP timeouts."""

    def __init__(self, limit):
        self.remaining = limit

    def wait(self, role, model, reason, delay, estimate):
        if delay > self.remaining:
            return False
        self.remaining -= delay
        notify("quota_wait", role, model=model, reason=reason, seconds=delay,
               until=time.time() + delay, estimated_tokens=estimate)
        time.sleep(delay)
        return True
