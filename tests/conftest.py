"""Each test starts with a fresh local Groq allowance."""

import pytest

from sop_pipeline.providers.quota import window_for


@pytest.fixture(autouse=True)
def isolate_model_quota():
    window_for.cache_clear()
    yield
    window_for.cache_clear()
