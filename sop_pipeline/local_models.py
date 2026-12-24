"""Offline-only, versioned model access scoped to one consultation or comparison."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from math import isfinite
from pathlib import Path
from threading import RLock

from .checkpoint import digest


EMBEDDER = "sentence-transformers/all-MiniLM-L6-v2"
CLASSIFIER = "cross-encoder/nli-deberta-v3-base"
LABELS = ("contradiction", "entailment", "neutral")
# Provisional engineering cutoffs, not calibrated estimates of clinical correctness.
THRESHOLDS = {"retrieval": 0.35, "entailment": 0.90, "contradiction": 0.80,
              "neutral_review": 0.90, "duplicate_similarity": 0.88}
VERSION = "hybrid-v1"
_lock = RLock()
_current = ContextVar("local_evidence", default=None)


class LocalModelError(ValueError):
    """An unavailable or invalid model must not be mistaken for a low-scoring answer."""


def _snapshot(repo):
    # A partially downloaded snapshot is not a usable model. Never start a download.
    from huggingface_hub import try_to_load_from_cache

    path = try_to_load_from_cache(repo, "model.safetensors")
    if not isinstance(path, (str, Path)):
        raise FileNotFoundError(repo)
    folder = Path(path).parent
    if not (folder / "config.json").is_file() or not (folder / "tokenizer_config.json").is_file():
        raise FileNotFoundError(repo)
    if repo == EMBEDDER and not (folder / "modules.json").is_file():
        raise FileNotFoundError(repo)
    return folder


@lru_cache(maxsize=2)
def _load(repo, folder):
    from sentence_transformers import CrossEncoder, SentenceTransformer

    cls = SentenceTransformer if repo == EMBEDDER else CrossEncoder
    model = cls(str(folder), local_files_only=True, trust_remote_code=False, device="cpu")
    if repo == CLASSIFIER:
        mapping = model.config.id2label
        labels = tuple(mapping[i].lower() for i in range(len(mapping)))
        if labels != LABELS:
            raise ValueError("Unexpected NLI labels")
    return model


class EvidenceModels:
    """Share the frozen weights, but never cache a person's wording across runs."""

    def __init__(self, mode, *, expected=None):
        if mode not in {"auto", "required", "off"}:
            raise ValueError("SOP_LOCAL_MODELS must be auto, required or off.")
        self.models = {}
        self.manifest = {"version": VERSION, "thresholds": dict(THRESHOLDS),
                         "revisions": {}, "unavailable": {}}
        self.vectors = {}
        self.verdicts = {}
        if mode == "off":
            return
        for repo in (EMBEDDER, CLASSIFIER):
            if expected is not None and repo not in expected["revisions"]:
                self.manifest["unavailable"][repo] = expected["unavailable"][repo]
                continue
            try:
                folder = _snapshot(repo)
                with _lock:
                    self.models[repo] = _load(repo, folder)
                self.manifest["revisions"][repo] = folder.name
            except Exception as error:
                # Optional third-party loaders raise different errors on missing DLLs,
                # old tokenizers and incomplete files. Do not log paths or model input.
                if expected is not None or mode == "required":
                    raise LocalModelError(
                        f"Required local model unavailable ({repo}). Run python -m sop_pipeline.model_check."
                    ) from error
                self.manifest["unavailable"][repo] = type(error).__name__
        if expected is not None and self.manifest != expected:
            raise ValueError("The saved evidence models or thresholds have changed. Run a fresh review.")

    def encode(self, texts):
        missing = list(dict.fromkeys(text for text in texts if text not in self.vectors))
        if missing:
            with _lock:
                encoded = self.models[EMBEDDER].encode(
                    missing, normalize_embeddings=True, show_progress_bar=False, convert_to_numpy=True,
                )
            for text, vector in zip(missing, encoded, strict=True):
                values = [float(n) for n in vector]
                if len(values) != 384 or not all(isfinite(n) for n in values) or not any(values):
                    raise LocalModelError("Invalid MiniLM vector.")
                self.vectors[text] = values
        return [self.vectors[text] for text in texts]

    def predict(self, pairs):
        """The source is always the premise and the proposed claim the hypothesis."""
        keys = [digest(pair) for pair in pairs]
        missing = {k: pair for k, pair in zip(keys, pairs) if k not in self.verdicts}
        if missing:
            with _lock:
                rows = self.models[CLASSIFIER].predict(
                    list(missing.values()), apply_softmax=True, show_progress_bar=False, convert_to_numpy=True,
                )
            for key, row in zip(missing, rows, strict=True):
                probabilities = dict(zip(LABELS, map(float, row), strict=True))
                if (not all(0 <= p <= 1 for p in probabilities.values())
                        or abs(sum(probabilities.values()) - 1) > 0.001):
                    raise LocalModelError("Invalid DeBERTa probabilities.")
                self.verdicts[key] = probabilities
        return [self.verdicts[k] for k in keys]


def current_models():
    return _current.get()


def model_manifest():
    session = current_models()
    return session.manifest if session else None


@contextmanager
def model_scope(session):
    token = _current.set(session)
    try:
        yield
    finally:
        _current.reset(token)


def saved_session(manifest):
    """Re-audit only with the original model versions. Older runs remain rules-only."""
    if manifest is None:
        return None
    if not isinstance(manifest, dict) or manifest.get("version") != VERSION:
        raise ValueError("Unknown local evidence version.")
    if manifest == model_manifest():
        return current_models()
    try:
        return EvidenceModels("auto", expected=manifest)
    except (KeyError, TypeError) as error:
        raise ValueError("Invalid local model record.") from error
