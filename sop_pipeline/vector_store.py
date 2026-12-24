"""Offline cosine search over the passages in one review scope."""

import sqlite3
from collections import Counter
from math import log

import sqlite_vec


# Collapse a small set of common variants before computing TF-IDF.
ALIASES = {
    "confidentiality": "privacy",
    "confidential": "privacy",
    "private": "privacy",
    "secrecy": "privacy",
    "assistance": "help",
    "counselor": "counsellor",
    "physician": "doctor",
    "trusted": "trust",
    "trusts": "trust",
}


def canonical_terms(terms):
    counts = Counter()
    for term, frequency in terms.items():
        counts[ALIASES.get(term, term)] += frequency
    return counts


class VectorStore:
    """A private sqlite-vec index with a vocabulary fitted to this review only."""

    def __init__(self, documents):
        counts = {key: canonical_terms(terms) for key, terms in documents.items() if terms}
        self.size = len(counts)
        frequencies = Counter(term for terms in counts.values() for term in terms)
        self.weights = {
            term: 1 + log((1 + len(counts)) / (1 + frequencies[term]))
            for term in sorted(frequencies)
        }
        self.db = sqlite3.connect(":memory:")
        if not self.size:
            return
        self.db.enable_load_extension(True)
        try:
            sqlite_vec.load(self.db)
        finally:
            self.db.enable_load_extension(False)
        self.db.execute(
            "CREATE VIRTUAL TABLE passages USING vec0("
            f"id TEXT PRIMARY KEY, embedding float[{len(self.weights)}] distance_metric=cosine)"
        )
        self.db.executemany(
            "INSERT INTO passages(id, embedding) VALUES (?, ?)",
            ((key, self.encode(terms)) for key, terms in counts.items()),
        )

    def encode(self, counts):
        return sqlite_vec.serialize_float32([
            counts[term] * weight for term, weight in self.weights.items()
        ])

    def nearest(self, terms, limit: int) -> list[str]:
        """Return the nearest positive cosine matches, resolving ties by passage ID."""
        counts = canonical_terms(Counter(terms))
        if limit <= 0 or self.weights.keys().isdisjoint(counts):
            return []
        vector = self.encode(counts)
        # Fetch one extra neighbour to detect a tie that crosses the top-k boundary.
        k = min(self.size, limit + 1)
        while True:
            rows = self.db.execute(
                "SELECT id, distance FROM passages WHERE embedding MATCH ? AND k = ? ORDER BY distance",
                (vector, k),
            ).fetchall()
            if len(rows) <= limit or k == self.size or rows[limit - 1][1] < rows[-1][1] or rows[-1][1] >= 1:
                break
            k = min(self.size, k * 2)
        rows.sort(key=lambda row: (row[1], row[0]))
        return [key for key, distance in rows[:limit] if distance < 1]

    def close(self):
        self.db.close()

    def semantic_nearest(self, documents, query, cutoff):
        """Return MiniLM neighbours from this review's private SQLite database."""
        if not self.size:
            return []
        if not getattr(self, "_dense_ready", False):
            self.db.execute("CREATE TABLE dense(id TEXT PRIMARY KEY, embedding BLOB)")
            self.db.executemany("INSERT INTO dense VALUES (?, ?)", (
                (key, sqlite_vec.serialize_float32(row)) for key, row in documents
            ))
            self._dense_ready = True
        rows = self.db.execute(
            "SELECT id, 1 - vec_distance_cosine(embedding, ?) AS similarity "
            "FROM dense ORDER BY similarity DESC, id", (sqlite_vec.serialize_float32(query),)
        )
        return [(key, score) for key, score in rows if score is not None and score >= cutoff]
