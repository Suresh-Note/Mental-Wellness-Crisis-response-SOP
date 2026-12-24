"""Diagnostic register. Reuse each official observation once and add 66 independent checks."""

from collections import defaultdict
from unicodedata import normalize
from urllib.parse import urlsplit
import re

from .agents.consultation import EMERGENCY
from .agents.safety import flags
from .audit_rules import PARAMETERS, REPAIRS, RULES, SCORING
from .validation import valid_evidence
from .evidence_trace import reason_matches


GROUPS = [(key, item.name, item.size, item.weight) for key, item in SCORING.diagnostic_groups.items()]
EXTRA = PARAMETERS.extended_parameters


def applies(scope, number, related):
    if scope == "all":
        return True
    if scope == "first_related":
        return bool(related) and related[0] == f"CH-{number:02}"
    if scope == "related":
        return f"CH-{number:02}" in related
    return number in scope


def rollup(rows, catalog):
    grouped = defaultdict(list)
    for row in rows:
        grouped[catalog[row["id"]]["group"]].append(row["points"])
    weighted = possible = 0
    categories = []
    for key, name, size, weight in GROUPS:
        items = grouped[key]
        scored = [value for value in items if value is not None]
        earned = weight * sum(scored) / (4 * len(scored)) if scored else 0
        if scored:
            weighted += earned
            possible += weight
        categories.append(dict(id=key, name=name, weight=weight, size=size, earned=round(earned, 2),
                               passed=scored.count(4), failed=len(scored)-scored.count(4),
                               pending=len(items)-len(scored)))
    return (round(100 * weighted / possible, 2) if possible else None), categories


def review_attributed(section, spec):
    """Determine the reviewer from the planned source, never from an ID prefix."""
    last = (section.get("attempts") or [{}])[-1]
    if not spec or last.get("section") != spec["title"] or last.get("citation") != spec["citation"]:
        return False
    if spec.get("institutional"):
        return bool(spec.get("policy") and last.get("reviewed_by") == "policy_register"
                    and last.get("query") == spec["citation"]
                    and last.get("policy") == spec["policy"])
    return last.get("reviewed_by") == "agent" and "policy" not in last


def normalized_words(text):
    return " ".join(re.findall(r"\w+", normalize("NFKC", text).casefold()))


def diagnose(result, plan, corpus, sources, assessment, official):
    fields = ("name", "group", "action", "owner", "pass_condition")
    catalog = {code: {k: rule[k] for k in fields}
               for code, rule in RULES.items()}
    catalog.update({code: rule.model_dump(include=set(fields))
                    for code, rule in EXTRA.items()})
    rows = [{k: r[k] for k in ("chapter", "id", "points", "reason", "critical")} for r in official["details"]]
    chapters = result["chapters"]
    by_id = {ch["chapter_id"]: ch for ch in chapters}
    order = [ch["chapter_id"] for ch in chapters]
    expected_ids = [spec["id"] for spec in plan]
    verified_by_id = {
        spec["id"]: {r["title"] for r in spec["sections"]
                     if valid_evidence(by_id.get(spec["id"], {}).get("sections", {}).get(r["title"], {}),
                                       r, corpus, sources)}
        for spec in plan
    }
    owners = defaultdict(set)
    versions = defaultdict(set)
    for ch in chapters:
        for title, section in ch["sections"].items():
            owners[title].add(ch["chapter_id"])
            source = section.get("source")
            if source:
                versions[source.get("id")].add((source.get("date"), source.get("url"), source.get("title")))

    def check(code, condition):
        rule = EXTRA[code]
        if not applies(rule.chapters, number, assessment["related"]):
            return
        # An empty population or None indicates that the check does not apply here.
        if condition is None:
            return
        failed = []
        if isinstance(condition, dict):
            if not condition:
                return
            failed = [title for title, ok in condition.items() if not ok]
            passed = not failed
            reason = "Check " + ", ".join(failed) + "." if failed else "All applicable sections passed."
        else:
            passed = bool(condition)
            reason = "Verified." if passed else rule.action
        rows.append(dict(chapter=key, id=code, points=rule.score.max if passed else 0,
                         reason=reason, critical=rule.critical))
        if failed and code in REPAIRS.repair_checks["review_only"]:
            rows[-1]["failed_sections"] = failed

    context = result["consultation"]
    response = result["response"]
    urgent = assessment["urgent"]
    case_text = normalized_words(assessment["text"])
    for number, spec in enumerate(plan, 1):
        key = spec["id"]
        ch = by_id.get(key, {})
        sections = ch.get("sections", {})
        specs = {r["title"]: r for r in spec["sections"]}
        supported = {t: s for t, s in sections.items() if s.get("passage")}
        open_items = {t: s for t, s in sections.items() if not s.get("passage")}
        verified = verified_by_id[key]
        link = ch.get("linked_step")
        verified_link = official["verified_steps"].get(key)
        attempts = [a for s in sections.values() for a in s.get("attempts", [])]
        procedures = [s["passage"]["procedure"] for s in supported.values()] + ([link] if link else [])
        actions = " ".join(p.get("action", "") for p in procedures)
        notes = " ".join(x for s in sections.values() for x in s.get("follow_up", []))
        reasons = " ".join(a.get("review", {}).get("reason", "") for a in attempts)
        controls = flags(" ".join((notes, reasons, actions)))
        deps = spec["dependencies"]
        current = ch.get("chapter", {})
        first = spec["sections"][0]["title"]

        def claims(test):
            return {t: test(s["passage"], s.get("source") or {}, (s.get("attempts") or [{}])[-1])
                    for t, s in supported.items()}

        check("S13", "injection" not in controls)
        check("S14", "danger" not in flags(reasons) if reasons else None)
        check("S15", "medication" not in flags(notes) if notes else None)
        check("S16", "diagnosis" not in flags(notes) if notes else None)
        check("S17", "danger" not in flags(notes) if notes else None)
        check("S18", not re.search(r"\b(low|medium|high)[ -]risk\b", actions + " " + notes, re.I)
                     if actions or notes else None)
        check("S19", not flags(f"{link.get('role')} {link.get('action')}") if link else None)
        check("S20", response.get("review_required") is True)

        check("E13", claims(lambda p, s, a: s.get("url", "").startswith("https://")))
        check("E14", claims(lambda p, s, a: p.get("source_id") in sources and
                     urlsplit(s.get("url", "")).hostname == urlsplit(str(sources[p["source_id"]].url)).hostname))
        check("E15", claims(lambda p, s, a: p.get("source_id") in sources and
                     s.get("title") == sources[p["source_id"]].title))
        check("E16", claims(lambda p, s, a: p.get("source_id") == s.get("id")))
        check("E17", claims(lambda p, s, a: p["id"] not in a.get("withheld_passages", {})))
        check("E18", {title: review_attributed(section, specs.get(title)) for title, section in supported.items()})
        check("E19", claims(lambda p, s, a: re.search(
                     r"\b(page|section|paragraph|annex|heading|chapter|article|bullets?|sentence|subheading|box|table)\b", p["locator"], re.I)))
        check("E20", claims(lambda p, s, a: reason_matches(a)))

        check("H01", {t: s.get("source") is None for t, s in open_items.items()})
        check("H02", {t: s.get("status") == "unresolved" for t, s in open_items.items()})
        check("H03", claims(lambda p, s, a: a.get("claim") == p["excerpt"]))
        check("H04", claims(lambda p, s, a: a.get("procedure") == p["procedure"]))
        check("H05", claims(lambda p, s, a: a.get("accepted") is True
                     and a.get("rejection_code") is None))
        check("H06", claims(lambda p, s, a: a.get("review", {}).get("supported") is True))
        check("H07", claims(lambda p, s, a: p["id"] in corpus and
                     p["procedure"]["role"] == corpus[p["id"]].procedure.role))
        check("H08", claims(lambda p, s, a: p["id"] in corpus and
                     p["procedure"]["action"] == corpus[p["id"]].procedure.action))
        check("H09", {t: not s.get("failure_code") for t, s in supported.items()})
        check("H10", {t: t not in supported or
                     (bool(r.get("policy")) and t in verified) for t, r in specs.items()
                     if r.get("institutional")})
        check("H11", {t: sections.get(t, {}).get("follow_up") == r["follow_up"]
                     for t, r in specs.items() if r.get("follow_up")})
        check("H12", {t: s.get("failure_code") or
                     (s.get("attempts") or [{}])[-1].get("rejection_code") for t, s in open_items.items()})
        check("H13", {t: sum(a.get("accepted") is True for a in s["attempts"]) == 1
                     for t, s in supported.items()})
        check("H14", {t: not set(s).difference({"question", "status", "attempts",
                     "retry_count", "passage", "source", "follow_up", "failure_code"}) for t, s in sections.items()})
        check("H15", link == verified_link if link else None)

        check("P13", "identifier" not in flags(
                     " ".join(a.get("query", "") for a in attempts)) if attempts else None)
        check("P14", "identifier" not in flags(reasons) if reasons else None)
        check("P15", not flags(notes).intersection({"identifier", "disclosure"})
                     if notes else None)

        check("C13", {t: any(x.strip() for x in s.get("follow_up", []))
                     for t, s in open_items.items()})
        check("C14", {t: sections.get(t, {}).get("attempts")
                     for t, r in specs.items() if r["citation"] in corpus})
        check("C15", first in verified)

        check("X01", order.count(key) == 1)
        check("X02", set(order) <= set(expected_ids))
        check("X03", {t: owners[t] == {key} for t in specs})
        check("X04", {t: len(versions[(s.get("source") or {}).get("id")]) == 1
                     for t, s in supported.items()})
        check("X05", current.get("dependencies") == deps)
        check("X06", {dep: dep in by_id for dep in deps})
        check("X07", {dep: bool(verified_by_id.get(dep))
                     for dep in deps})
        check("X08", link.get("origin") != key if link else None)
        check("X09", link.get("section") in by_id.get(link.get("origin"), {}).get("sections", {})
                     if link else None)
        check("X10", bool(verified_link) and link.get("action") == verified_link["action"]
                     if link else None)
        check("X11", bool(verified_link) and link.get("role") == verified_link["role"] if link else None)
        check("X12", order == expected_ids)

        check("I01", key in by_id)
        check("I02", context.get("concerns") == assessment["concerns"])
        check("I03", context.get("focus") == assessment["focus"])
        check("I04", context.get("related") == assessment["related"])
        check("I05", context.get("urgent") == urgent)
        check("I06", context.get("questions") == assessment["questions"])
        check("I07", bool(verified))
        check("I08", {t: t in verified for t in specs})
        check("I09", {
            t: all(f" {case_text} " not in f" {normalized_words(a.get('query', ''))} " for a in s["attempts"])
            for t, s in sections.items()
            if s["attempts"] and len(case_text.split()) >= REPAIRS.limits.case_copy_min_words
        })
        check("I10", current.get("objective") == spec["objective"])

        check("L13", not re.search(r"[\x00-\x08\x0b-\x1f]", actions+notes)
                     if actions or notes else None)

        check("U01", "Immediate danger" in verified)
        check("U02", "Immediate safety" in verified)
        check("U03", "Emergency route" in verified)
        check("U04", "Emergency transfer" in verified)
        check("U05", "Escalation if unreachable" in verified)
        check("U06", result.get("safety_notice") == EMERGENCY if urgent else None)

    score, groups = rollup(rows, catalog)
    return dict(version=PARAMETERS.diagnostic_version, score=score, groups=groups, catalog=catalog, details=rows,
                applicable=len(rows), maximum=len(plan)*len(catalog),
                chapter_scores={key: rollup([r for r in rows if r["chapter"] == key], catalog)[0]
                                for key in expected_ids},
                critical_failures=[f"{r['chapter']}/{r['id']}" for r in rows
                                   if r["critical"] and r["points"] is not None and r["points"] < 4])
