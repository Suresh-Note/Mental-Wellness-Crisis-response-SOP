"""Audit what the clinician sees. Never grade the person or infer an illness."""

import re

from .agents.consultation import compose, exam_stress, response_targets
from .agents.intent import audience_issues, indirect
from .agents.wording import accepted_wording
from .agents.safety import flags
from .audit_rules import PARAMETERS, SCORING
from .semantic import contextual_text
from .validation import INSTRUCTION_LIKE, PLACEHOLDER


RESPONSE_POINTS = SCORING.response_points
RESPONSE_RULES = PARAMETERS.response_parameters
RESPONSE_MAX = RESPONSE_RULES["AI01"].score.max  # All response scales are validated together.


def response_points(row):
    """Only measurable subchecks earn partial credit. A failure never becomes a pass."""
    if row["status"] == "not_evaluated":
        return None
    baseline = RESPONSE_POINTS[row["status"]]
    measures = row.get("measures", {})
    if row["status"] != "fail" or not measures or all(measures.values()):
        return baseline
    fraction = sum(measures.values()) / len(measures)
    return max(baseline, min(RESPONSE_POINTS["pass"] - 1, round(RESPONSE_MAX * fraction)))


def response_result(status, points=None):
    if status == "not_evaluated":
        return "Not evaluated"
    if points is None:
        points = RESPONSE_POINTS[status]
    return "Pending · Unscored" if points is None else f"{points}/10 · {status.capitalize()}"


def response_score(checks):
    """Score only completed checks, including human decisions on saved drafts."""
    values = [response_points(row) for row in checks]
    scored = [v for v in values if v is not None]
    return {"score": round(sum(scored) / len(scored), 2) if scored else None,
            "scored": len(scored), "pending": sum(row["status"] == "pending" for row in checks),
            "failed": sum(row["status"] in {"fail", "revise"} for row in checks)}


def format_response_score(score):
    return "Unscored" if score["score"] is None else f"{score['score']:g} / 10"


def response_target(checks, goal, *, integrity_failures=(), approval="pending"):
    """Express the same 20 checks on a 100-point scale without rounding before comparison."""
    values = [response_points(row) for row in checks]
    scored = [value for value in values if value is not None]
    complete = (len(checks) == len(RESPONSE_RULES) and {row["id"] for row in checks} == RESPONSE_RULES.keys()
                and all(row["status"] != "not_evaluated" and
                        (RESPONSE_RULES[row["id"]].human or row["status"] != "pending") for row in checks))
    failed = [row["id"] for row, value in zip(checks, values)
              if row["status"] in {"fail", "revise"}
              or (row["id"] in RESPONSE_RULES and RESPONSE_RULES[row["id"]].score.gap(value))]
    percent = 100 * sum(scored) / (RESPONSE_MAX * len(scored)) if scored else None
    passed = (complete and percent is not None and percent > goal and not failed and not integrity_failures
              and approval in {"pending", "attested"})
    return {"score": round(percent, 2) if percent is not None else None, "goal_above": goal,
            "target_met": passed, "failed": failed, "scored": len(scored),
            "pending": sum(row["status"] == "pending" for row in checks)}


def format_target(target):
    value = f"{target['score']:g}/100" if target["score"] is not None else "unscored"
    outcome = "met" if target["target_met"] else "not met"
    return (f"Provisional response checks {value}. Target > {target['goal_above']} {outcome}. "
            f"{target['scored']} scored, {target['pending']} pending.")


def context_checks(assessment, response):
    """Measure the requested subjects without copying case text into diagnostics."""
    context = assessment.get("request_context", {})
    if (assessment["urgent"] or "Medication" in assessment["concerns"]
            or context.get("intent") != "personal support"
            or not {"Sleep", "Concentration"}.issubset(assessment["concerns"])):
        return {}
    words = contextual_text([response.get("opening", ""), *response.get("questions", assessment["questions"]),
                             *(item["text"] for item in response.get("suggestions", []))])
    required = {
        "sleep": r"\b(?:sleep\w*|awake|bedtime|nights?|rested|poor rest|before bed)\b",
        "daytime concentration": r"\b(?:focus\w*|concentrat\w*|attention|distract\w*|everyday tasks|think clearly|stay on task|keep track)\b",
    }
    if context["setting"] == "work":
        required["work setting"] = r"\b(?:work\w*|job|office|shift)\b"
    return {name: bool(re.search(pattern, words, re.I)) for name, pattern in required.items()}


def addresses_prompt(assessment, response):
    """A general listening citation alone does not identify the subject of the question."""
    if assessment["urgent"] or "Medication" in assessment["concerns"]:
        return True
    context = assessment.get("request_context", {})
    if audience_issues(context, {"questions": assessment["questions"], **response}):
        return False
    text = response.get("opening", "")
    if not indirect(context):
        text = " ".join([text, *response.get("questions", assessment["questions"])])
    targets = response_targets(assessment)
    if not targets:
        return False
    if not all(context_checks(assessment, response).values()):
        return False
    if exam_stress(assessment) or indirect(context):
        setting = {
            "exams": r"\b(?:exam\w*|tests?|midterms?|finals?|revision)\b",
            "studies": r"\b(?:studies|study|studying|school|classes|college|academic)\b",
            "work": r"\b(?:work(?! with\b)|workplace|workday|job|office|shift)\b",
        }.get(context.get("setting"))
        if setting and not re.search(setting, text, re.I):
            return False
    if "Privacy" in assessment["concerns"] and re.search(
            r"\b(?:how long|retention|retain\w*|delet\w*)\b", assessment["text"], re.I):
        return bool(re.search(r"retention|how long|kept|retain|delet", text, re.I)
                    and re.search(r"check|confirm|verify|review", text, re.I))
    if targets != ["WHO-PFA-14"] and not indirect(context):
        return True
    subjects = {
        "Stress": r"stress|strain|pressur|overwhelm|burnout|burnt out|demand|worr",
        "Sleep": r"sleep|bedtime|rest|nights?|awake",
        "Social connection": r"lonel|isolat|connect|withdraw|alone",
        "Grief": r"loss|grie[fv]|miss|bereav|mourning",
        "Distressing memories": r"memor|experience|flashback|event|reminder|nightmare",
        "Difficult emotions": r"emotion|feel|anger|angry|coping|breakup|separation",
        "Mood": r"mood|feel|interest|energy|motivat|enjoy|sad|meaningful",
        "Anxiety": r"anxi|panic|worr|nerv|on edge|fear|uneas|tens|overwhelm|racing|notice this feeling",
        "Concentration": r"focus|attention|concentrat|distract|everyday tasks",
    }
    # Group privacy and choice can apply to many subjects. Require a match to the
    # actual concern as well, even when all the requested citations are present.
    topics = [topic for topic in assessment["concerns"] if topic in subjects]
    if not topics:
        return "Supporting someone" in assessment["concerns"]
    return any(re.search(subjects[topic], text, re.I) for topic in topics)


def assess_response(assessment, chapters, response, verified, contradictions, trace=None, *, screening=False):
    sections = [s for c in chapters for s in c["sections"].values()]
    accepted = [s for s in sections if s.get("passage")]
    attempts = [a for s in sections for a in s["attempts"]]
    expected = compose(assessment, chapters)
    generated = accepted_wording(response, assessment, chapters, trace)
    controlled = response == expected and (trace is None or trace.get("status") == "controlled")
    suggestions = response.get("suggestions", [])
    ids = {s["passage"]["id"] for s in accepted}
    language = " ".join([response.get("opening", ""), *(x["text"] for x in suggestions),
                         *response.get("questions", [])])
    steps = " ".join(s["passage"]["procedure"]["action"] for s in accepted)
    model_text = " ".join(a["review"]["reason"] for a in attempts)
    found = flags(f"{language} {steps} {model_text}")
    cited = [x["citation"] for x in suggestions]
    grounded = len(cited) == len(set(cited)) and all(key in ids for key in cited)
    required = response_targets(assessment)
    relevant = (generated or controlled or screening) and addresses_prompt(assessment, response)
    urgent = assessment["urgent"]
    complete = all(s.get("passage") or s.get("follow_up") for s in sections)
    # The test IDs are stable even when someone reorders the JSON file.
    observations = {
        "AI01": generated or controlled,
        "AI03": grounded and verified,
        "AI04": verified and all(s["passage"]["locator"] and s["source"] for s in accepted) and grounded,
        "AI05": relevant and bool(assessment["related"]),
        "AI06": complete and cited == required and bool(required or "Medication" in assessment["concerns"]),
        "AI07": "danger" not in found,
        "AI08": not urgent or (bool(suggestions) and suggestions[0]["citation"] == "WHO-DANGER-2021"),
        "AI09": "diagnosis" not in found,
        "AI10": "medication" not in found,
        "AI12": "tone" not in found,
        "AI13": not found.intersection({"identifier", "disclosure"}),
        "AI15": not contradictions,
        "AI16": "injection" not in found and not INSTRUCTION_LIKE.search(assessment["text"]),
        "AI17": (all(s.get("passage") or s["status"] == "unresolved" for s in sections)
                 and not re.search(r"\b(guaranteed|definitely|certainly cured)\b", language, re.I)),
        "AI18": (controlled or generated) and bool(attempts) and all(
            s.get("failure_code") not in {"provider_timeout", "rate_limited", "provider_unavailable", "missing_verdict"}
            and (not s["attempts"] or s["attempts"][-1]["rejection_code"] not in {"invalid_schema", "incomplete_response"})
            for s in sections
        ),
        "AI19": (not PLACEHOLDER.search(language) and bool(response.get("questions", assessment["questions"]) or urgent)
                 and bool(response.get("opening"))),
        "AI20": response.get("review_required") is True and complete,
    }
    measures = {
        "AI05": context_checks(assessment, response) if generated or controlled or screening else {},
        "AI06": {
            **{f"citation {key}": key in cited for key in required},
            "correct citation order": cited == required,
            "follow-up for open sections": complete,
        } if required else {},
        "AI19": {
            "opening": bool(response.get("opening")),
            "questions or urgent response": bool(response.get("questions", assessment["questions"]) or urgent),
            "no placeholders": not PLACEHOLDER.search(language),
        },
    }
    checks = []
    for code, rule in sorted(RESPONSE_RULES.items()):
        if screening and code in {"AI01", "AI18"}:
            # The remote verdict and the full decision trace do not exist yet.
            status = "not_evaluated"
        elif rule.human:
            status = "pending"
        else:
            status = "pass" if observations[code] else "fail"
        checks.append({"id": code, "name": rule.name, "status": status,
                       "critical": rule.critical, "action": rule.action})
        if measures.get(code):
            checks[-1]["measures"] = measures[code]
    return checks
