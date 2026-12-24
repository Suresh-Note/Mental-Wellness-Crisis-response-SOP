"""Local checks on generated reading guides. No provider calls or raw prompt logging."""

from itertools import combinations
import re

from .local_models import EMBEDDER, THRESHOLDS, current_models


TASKS = {
    "CH-01": r"role|scope|limit|boundar|responsib|remit|profession|competenc",
    "CH-02": r"responsib|role|handover|hand.over|owner|assign|accountab|lead|contact",
    "CH-03": r"assess|notice|chang|daily|day|pattern|history|impact|function",
    "CH-04": r"listen|acknowledg|first|respond|immediate|support|pace|concern",
    "CH-05": r"emergen|urgent|danger|escalat|safety",
    "CH-06": r"refer|specialist|further support|another (?:professional|service)|connect",
    "CH-07": r"shift|after.hours|on.call|overnight|out.of.hours|night|backup|cover",
    "CH-08": r"privacy|confidential|consent|shar|access|permission|disclos",
    "CH-09": r"record|document|note|report|log",
    "CH-10": r"review|follow.up|next (?:visit|conversation|contact)|discharg|progress",
    "CH-11": r"practi[cs]|train|supervis|learn|coach|skill|rehears",
    "CH-12": r"approv|audit|verif|review|govern|policy|policies|sign.off|authoris",
}


def addresses_chapter(key, points):
    return bool(re.search(r"\b(?:" + TASKS[key] + ")", " ".join(points["case"]), re.I))


def _features(lines):
    session = current_models()
    vectors = session.encode(lines) if session and EMBEDDER in session.models else [None] * len(lines)
    return [(set(re.findall(r"[a-z]+", line.casefold())), vector)
            for line, vector in zip(lines, vectors, strict=True)]


def _similar(left, right):
    a, x = left
    b, y = right
    overlap = len(a & b)
    if overlap >= 6 and overlap / len(a | b) >= 0.80:
        return True
    # Similarity signals repetition only. It never confirms factual support.
    return (x is not None and y is not None and overlap >= 2
            and sum(i * j for i, j in zip(x, y)) >= THRESHOLDS["duplicate_similarity"])


def repeated_points(points):
    tagged = [(f"{field} {i}", line) for field, lines in points.items() for i, line in enumerate(lines, 1)]
    features = _features([line for _, line in tagged])
    for i, j in combinations(range(len(features)), 2):
        if _similar(features[i], features[j]):
            return [tagged[i][0], tagged[j][0]]
    return []


def reused_cases(records):
    """Three different matching steps indicate a copied case, even if reordered."""
    cases = {key: _features(row["points"]["case"]) for key, row in records.items() if "points" in row}
    duplicates = set()
    for left, right in combinations(cases, 2):
        remaining = list(cases[right])
        for item in cases[left]:
            match = next((i for i, other in enumerate(remaining) if _similar(item, other)), None)
            if match is not None:
                remaining.pop(match)
        if len(cases[right]) - len(remaining) >= 3:
            duplicates.update((left, right))
    return duplicates


def guide_summary(guides):
    """Keep writer coverage separate from policy readiness and fallback quality."""
    counts = dict(llm=0, fallback=0, local=0, withheld=0)
    chapters = {}
    for key, guide in guides.items():
        origin = guide.get("origin", "withheld")
        counts[origin] += 1
        chapters[key] = dict(origin=origin, words=guide.get("word_count"),
                             reason=guide.get("fallback_reason"))
    attempted = counts["llm"] + counts["fallback"]
    return {**counts, "total": len(guides), "chapters": chapters,
            "retention_percent": round(100 * counts["llm"] / attempted, 2) if attempted else None}
