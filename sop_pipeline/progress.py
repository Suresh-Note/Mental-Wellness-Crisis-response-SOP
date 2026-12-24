"""Optional, request-local notifications. Do not emit case text or model prompts."""

from contextlib import contextmanager
from contextvars import ContextVar
import sys

_sink = ContextVar("pipeline_events", default=None)


@contextmanager
def track(callback):
    token = _sink.set(callback)
    try:
        yield
    finally:
        _sink.reset(token)


def notify(stage, section="", **fields):
    callback = _sink.get()
    if callback:
        callback({"stage": stage, "section": section, **fields})
    elif stage == "quota_wait":
        print(f"Provider · {section} · waiting {fields['seconds']}s for {fields['model']}. "
              "This step will continue automatically.", file=sys.stderr, flush=True)
