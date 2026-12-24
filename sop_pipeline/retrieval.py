"""Resolve explicit references and rank natural language using SQLite vectors."""

import re
import weakref
from collections import Counter
from unicodedata import normalize

from .models import Passage
from .local_models import EMBEDDER, THRESHOLDS, current_models
from .vector_store import VectorStore

STOP_WORDS = {"a", "an", "and", "the", "of", "to", "in", "from", "this", "for", "is"}
WORDS = re.compile(r"[^\W_]+")
PROVISIONS = re.compile(r"(?:\b(?:sections?|sec\.?|s\.)|§{1,2})\s*(\d+[a-z]?(?:\s*\(\s*[a-z0-9]+\s*\))*)")
PASSAGE_IDS = re.compile(r"\b[a-z]+(?:-[a-z0-9]+){2,}\b")


def words(text: str) -> list[str]:
    normalized = normalize("NFKC", text).casefold()
    return [word for word in WORDS.findall(normalized) if word not in STOP_WORDS]


def tokens(text: str) -> set[str]:
    return set(words(text))


def provisions(text: str) -> set[str]:
    return {"".join(reference.split()) for reference in PROVISIONS.findall(normalize("NFKC", text).casefold())}


class PassageIndex:
    """Build a search index once for the evidence available to a chapter."""

    def __init__(self, passages: list[Passage], *, include_actions: bool = False, hybrid=False):
        self.passages = {passage.id: passage for passage in passages}
        self._ids = {key.casefold(): key for key in self.passages}
        self._prefixes = {key.split("-", 1)[0] for key in self._ids if "-" in key}
        self._provisions = {p.id: provisions(p.locator) for p in passages}
        documents = {}
        self._models = current_models() if hybrid else None
        self._texts = {}
        self.semantic_matches = {}
        for passage in passages:
            text = f"{passage.excerpt} {passage.locator}"
            if include_actions and passage.procedure:
                text += f" {passage.procedure.action}"
            documents[passage.id] = Counter(words(text))
            self._texts[passage.id] = text
        self._vectors = VectorStore(documents)
        self._close = weakref.finalize(self, self._vectors.close)

    def close(self):
        """Release the private database on the worker that created it."""
        self._close()

    def _rank(self, query, limit):
        """Fuse lexical and semantic ranks. Only the evidence gate can accept a hit."""
        terms = tokens(query)
        if not self._models or EMBEDDER not in self._models.models or not terms or not self._texts:
            return self._vectors.nearest(terms, limit)
        lexical = self._vectors.nearest(terms, limit * 2)
        vectors = self._models.encode([*self._texts.values(), query])
        dense = self._vectors.semantic_nearest(zip(self._texts, vectors[:-1]), vectors[-1], THRESHOLDS["retrieval"])
        self.semantic_matches = {key: round(score, 4) for key, score in dense[:limit * 2]}
        fused = Counter()
        for ranking in (lexical, self.semantic_matches):
            for rank, key in enumerate(ranking, 1):
                fused[key] += 1 / (60 + rank)
        return sorted(fused, key=lambda key: (-fused[key], key))[:limit]

    def search(self, query: str, limit: int = 3) -> list[Passage]:
        self.semantic_matches = {}
        if limit <= 0:
            return []
        normalized = normalize("NFKC", query).strip().casefold()
        requested_provisions = provisions(normalized)
        requested_ids = set(PASSAGE_IDS.findall(normalized))
        # A standalone locator is a lookup. Its section number alone cannot
        # support a neighboring subsection when the requested one is absent.
        locator = normalized.rstrip(".").rstrip()
        provision_lookup = PROVISIONS.fullmatch(locator) is not None
        id_lookup = PASSAGE_IDS.fullmatch(locator) is not None and (
            any(c.isdigit() for c in locator) or query.isupper() or locator.split("-", 1)[0] in self._prefixes
        )
        ids = {self._ids[key] for key in requested_ids if key in self._ids}
        sections = set()
        if requested_provisions:
            sections = {key for key, refs in self._provisions.items() if refs & requested_provisions}
        if id_lookup:
            ranked = sorted(ids)
        elif provision_lookup:
            # A parent section can be evidenced by its indexed subsections.
            children = {
                key for key, refs in self._provisions.items()
                if any(ref.startswith(parent + "(") for ref in refs for parent in requested_provisions)
            }
            ranked = sorted(sections) + sorted(children - sections)
        else:
            nearest = self._rank(normalized, limit)
            # Explicit references take precedence even when absent from the nearest neighbours.
            ranked = sorted(ids) + sorted(sections - ids)
            ranked.extend(key for key in nearest if key not in ids and key not in sections)
        return [self.passages[key] for key in ranked[:limit]]


def search(query: str, passages: list[Passage], limit: int = 3) -> list[Passage]:
    """Search a corpus directly when only one query is needed."""
    return PassageIndex(passages).search(query, limit)
