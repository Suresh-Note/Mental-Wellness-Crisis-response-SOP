"""Short-lived local receipts for complete, positive evidence batches only."""

from contextlib import closing
import sqlite3
from threading import Lock
from time import time

from .audit_rules import PARAMETER_HASH, SCORECARD_HASH
from .checkpoint import digest


TTL_SECONDS = 24 * 60 * 60
_LOCKS = [Lock() for _ in range(64)]


def evidence_scope(assessment, plan, sources, corpus):
    """Bind the cache to verified inputs and fixed labels, never to free-text intake."""
    context = {key: assessment.get(key) for key in
               ("role", "concerns", "urgent", "service_profile", "request_context", "routing")}
    return digest(["clinical-evidence-v1", PARAMETER_HASH, SCORECARD_HASH, context, plan,
                   {k: v.model_dump(mode="json") for k, v in sources.items()},
                   {k: v.model_dump(mode="json") for k, v in corpus.items()}])


class EvidenceCache:
    def __init__(self, path):
        self.path = path

    def lock(self, key):
        return _LOCKS[int(key[:8], 16) % len(_LOCKS)]

    def supported(self, key, count, *, store=False):
        """A cache failure must fall back to normal verification."""
        now = int(time())
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
                db.execute("CREATE TABLE IF NOT EXISTS evidence_receipts "
                           "(signature TEXT PRIMARY KEY, size INTEGER NOT NULL, checked INTEGER NOT NULL)")
                if store:
                    db.execute("DELETE FROM evidence_receipts WHERE checked <= ? OR checked > ?",
                               (now - TTL_SECONDS, now))
                    db.execute("INSERT OR REPLACE INTO evidence_receipts VALUES (?, ?, ?)", (key, count, now))
                    return True
                return db.execute(
                    "SELECT 1 FROM evidence_receipts WHERE signature=? AND size=? AND checked>? AND checked<=?",
                    (key, count, now - TTL_SECONDS, now),
                ).fetchone() is not None
        except (OSError, sqlite3.Error):
            return False
