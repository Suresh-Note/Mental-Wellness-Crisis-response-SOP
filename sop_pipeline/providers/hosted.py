"""Shared contracts for hosted structured decisions and provider selection."""

from copy import copy

from .base import messages


GROQ_MODELS = ("openai/gpt-oss-20b", "qwen/qwen3.8-27b", "openai/gpt-oss-120b")
LIVE_PROVIDERS = ("groq",)
OUTPUT_LIMITS = {"route": 400, "clinical_review": 3200, "consultation": 1500, "check_wording": 900,
                 "repair_suggestion": 640, "chapter_guides": 2200, "check_guides": 800}


def completion_limit(role, context):
    # Leave space for the model's reasoning and the strict JSON envelope.
    if role == "chapter_guides" and len(context.get("chapters", ())) == 1:
        return 1400
    if role == "clinical_review" and context.get("rows"):
        return min(OUTPUT_LIMITS[role], 640 + len(context["rows"]) * 120)
    if role in {"consultation", "check_wording"}:
        rows = len(context.get("evidence", []))
        base = 920 if role == "consultation" else 560
        return min(OUTPUT_LIMITS[role], base + 80 * rows)
    return OUTPUT_LIMITS.get(role, 1024)


def compact_schema(node):
    """Drop display titles only. Preserve every property and validation constraint."""
    if isinstance(node, list):
        return [compact_schema(child) for child in node]
    if isinstance(node, dict):
        return {k: compact_schema(v) for k, v in node.items() if k != "title" or not isinstance(v, str)}
    return node


def validate_selection(provider, model):
    if provider not in ("mock", *LIVE_PROVIDERS):
        raise ValueError("Choose Mock or Groq.")
    if model is not None and (provider != "groq" or model not in GROQ_MODELS):
        raise ValueError("Choose a listed Groq model or omit the model override.")


class ProviderTimeoutError(RuntimeError):
    """The provider exhausted its request retries."""


class ProviderUnavailableError(RuntimeError):
    """Transient service failure after the retry budget."""


class ProviderLimitError(RuntimeError):
    def __init__(self, role, delay):
        self.retry_after = int(delay) if delay.isdecimal() and len(delay) <= 8 else None
        advice = (f"Please retry in {self.retry_after} seconds."
                  if self.retry_after is not None else "Please try again later.")
        super().__init__(f"Groq rate limit reached (429) during {role}. {advice}")


class InvalidDecisionError(RuntimeError):
    """A provider returned unusable JSON or an incomplete answer."""


def invalid_decision(error):
    # Some legacy providers use a plain RuntimeError for malformed JSON.
    return isinstance(error, InvalidDecisionError) or str(error).startswith("Groq returned")


class HostedProvider:
    name: str
    review_model = None
    review_candidates: tuple[str, ...] = ()
    fallback_model = None
    second_fallback = None
    supports_patches = False
    evidence_cache = None

    def wording_reviewer(self, writer, *, uncertain):
        """Pin a separate decision to this provider and share usage and wait budgets."""
        model = self.review_model
        alternatives = ()
        if uncertain and (not model or model == writer):
            # Pinning a writer removes its generation fallbacks. Keep the configured
            # reviewer choices, excluding the writer even when a reviewer hits 429.
            pool = (self.model, self.fallback_model, self.second_fallback, *self.review_candidates)
            candidates = tuple(dict.fromkeys(m for m in pool if m and m != writer))
            if not candidates:
                return None
            model, *alternatives = candidates
        if not model:
            return self
        reviewer = copy(self)
        reviewer.pin(model)
        if alternatives:
            reviewer.fallback_model = alternatives[0]
        return reviewer

    def pin(self, model):
        """Keep an explicit model selection fixed across a comparison or consultation."""
        self.model = self.active_model = model
        self.fallback_model = self.second_fallback = None
        self.complex_route = False

    @staticmethod
    def request_body(role, context, schema):
        contract = schema.writer_schema() if role == "chapter_guides" else schema.model_json_schema()
        if role in OUTPUT_LIMITS:
            contract = compact_schema(contract)
        if role == "check_guides":
            verdict = contract["$defs"]["Verdict"]
            verdict["required"] = list(verdict["properties"])
            verdict["properties"]["reason"].pop("default", None)
        if role == "check_wording" and "unsupported_citations" in contract.get("properties", {}):
            contract["required"] = list(contract["properties"])
        return {
            "temperature": 0,
            "max_completion_tokens": completion_limit(role, context),
            "messages": messages(role, context),
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": role, "strict": True, "schema": contract},
            },
        }


def fallback_signature(provider):
    """Preserve the old checkpoint key when there is only one fallback."""
    second = getattr(provider, "second_fallback", None)
    return [provider.fallback_model, second] if second else provider.fallback_model
