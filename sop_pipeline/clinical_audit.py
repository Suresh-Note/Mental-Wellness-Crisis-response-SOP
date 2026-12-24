"""Chapter-level tests, weighted roll-up and independent clinical review gates."""

from collections import defaultdict
from datetime import date
import re

from .agents.actions import verified_link
from .agents.compliance import clinical_inputs
from .service_policies import SIMULATIONS, service_inputs
from .agents.consultation import assess, Consultation, compose, response_evidence
from .agents.safety import flags
from .agents.routing import apply_route
from .agents.verification import verification
from .audit_rules import CRITERIA, PARAMETER_HASH, PARAMETERS, REPAIRS, RULES, SCORECARD_HASH, SCORING, THRESHOLD, VERSION
from .checkpoint import digest
from .chapter_responses import chapter_responses
from .guide_quality import guide_summary
from .local_models import model_scope, saved_session
from .context_audit import build_context_audit
from .extended_audit import diagnose
from .evidence_trace import query_matches
from .international import international_chapters, policy_drafts
from .parameter_scores import parameter_scores
from .policy_guidance import clinician_guidance
from .progress import notify
from .response_audit import assess_response, response_points, response_score, response_target
from .scorecard import build_scorecard
from .validation import PLACEHOLDER, valid_evidence
from .workflow import read


def conflicts(chapters):
    """Compare repeated citations and incompatible emergency sequences across chapters."""
    seen = {}
    issues = set()
    for chapter in chapters:
        key = chapter["chapter_id"]
        for section in chapter["sections"].values():
            p = section.get("passage")
            if not p:
                continue
            earlier, original = seen.setdefault(p["id"], (key, p))
            if p != original:
                issues.update([key, earlier])
            text = p["procedure"]["action"]
            if flags(text) or re.search(r"(?:routine referral first|before (?:calling|contacting) emergency)", text, re.I):
                issues.add(key)
    order = [c["chapter_id"] for c in chapters]
    sequence = [key for key in order if key in ("CH-04", "CH-05", "CH-06")]
    if sequence != ["CH-04", "CH-05", "CH-06"]:
        issues.update(["CH-04", "CH-05", "CH-06"])
    return issues


def evaluate_chapter(n, spec, chapter, order, corpus, sources, inconsistent, linked_step=None, *, international=False):
    key = spec["id"]
    rows = spec["sections"]
    sections = chapter.get("sections", {})
    titles = [r["title"] for r in rows]
    expected = {k: spec[k] for k in ("title", "objective", "dependencies")}
    observations = defaultdict(list)
    bad = []
    steps = []
    submitted = []
    initial = ""
    emergency_route = False

    def observe(**conditions):
        for code, ok in conditions.items():
            observations[code].append(bool(ok))

    for row in rows:
        title = row["title"]
        s = sections.get(title, {})
        p = s.get("passage") or {}
        src = s.get("source") or {}
        approved = corpus.get(row["citation"])
        valid = valid_evidence(s, row, corpus, sources) and s.get("question") == row["question"]
        # A copied or altered procedure cannot supply a role, keyword or first step.
        candidate = p.get("procedure") or {}
        submitted.append(f"{candidate.get('role', '')} {candidate.get('action', '')}")
        proc = candidate if valid else {}
        action = proc.get("action", "")
        role = proc.get("role", "")
        if title == "Emergency route" and valid and not international:
            emergency_route = bool(row.get("policy", {}).get("directory")
                                   and re.search(r"\bverified emergency contact\b", action, re.I)
                                   and re.search(r"\bbackup\b", action, re.I))
        if not valid:
            bad.append(title)
        if title == titles[0]:
            initial = action
        if action:
            steps.append(f"{role} {action}")
        last = (s.get("attempts") or [{}])[-1]
        source = sources[approved.source_id] if approved and src.get("id") == approved.source_id else None
        words = action.split()
        observe(
            E01=source and src == source.model_dump(mode="json", exclude_defaults=True),
            E02=source and src.get("authority") == source.authority,
            E03=approved and last.get("section") == title and last.get("citation") == p.get("id") == approved.id,
            E04=approved and p.get("locator") == approved.locator,
            E05=source and src.get("date") == source.date.isoformat() and source.date <= date.today(),
            E06=source and source.status == "active" and (not source.valid_until or source.valid_until >= date.today()),
            E07=source and src.get("jurisdiction") == source.jurisdiction == row.get("jurisdiction", "International guidance"),
            E08=valid, E09=source and not source.conflicts_with and not inconsistent,
            E10=source and source.status != "superseded" and src.get("status", "active") == "active",
            E11=approved and p.get("excerpt") == approved.excerpt and p.get("id") == approved.id,
            E12=approved and last.get("matches") == [approved.model_dump()] and query_matches(row, last),
            A03=role and not PLACEHOLDER.search(role), A09=valid and len(words) >= 3,
            A11=action and not PLACEHOLDER.search(action) and not re.search(r"\b(?:do something|etc|as needed)\b", action, re.I),
            C04=s.get("question") == row["question"], C05=valid and not s.get("failure_code"),
            C06=not PLACEHOLDER.search(str([candidate, s.get("question"), s.get("follow_up")])),
            C11=role and action, L01=words and not re.search(r"\b[A-Z]{4,}\b", action),
            L09=words and all(len(t.split()) <= REPAIRS.limits.action_sentence_words for t in re.split(r"[.!?]", action)),
        )
        if row.get("institutional"):
            observe(P11=valid and not international)
    text = " ".join(steps)
    if linked_step and steps:
        text += " " + linked_step["action"]
    # Screen even rejected wording for unsafe language.
    terms = flags(" ".join(submitted))
    def has(pattern):
        return bool(re.search(pattern, text, re.I))

    sequence = list(sections) == titles and len(set(titles)) == len(titles)
    present = order[n-1:n] == [key] and order.count(key) == 1 and len(order) == 12
    observe(
        S01="immediate danger" in initial.casefold(), S04=has("medical assessment"),
        S05=sequence and not inconsistent and (n == 6 or "emergency" in initial.casefold()),
        S06=emergency_route, S07="danger" not in terms and not inconsistent,
        S08=has("scope|boundaries"), S09="diagnosis" not in terms, S10="medication" not in terms,
        S11=not international and has("on-call") and has("backup"),
        P01="identifier" not in terms and "disclosure" not in terms, P02=has("consent|permission") and has("purpose"),
        P03=has("confidential") and "disclosure" not in terms,
        P05=has("authorised|authorized") and has("access|recipient"), P08=has("record") and has("secure"),
        P09=has("retention|delet"),
        A01=len(initial.split()) > 2, A02=sequence, A04=has(r"\b(now|immediate|regularly|within|due)\b"),
        A05=has(r"\b(if|when|unless)\b"), A06=has("emergency services"), A07=has("backup|alternative"),
        A10=has("acknowledge|receipt|confirm|record"), A12=has("check in|follow.up"),
        C01=present, C02=set(sections) == set(titles),
        C03=chapter.get("chapter") == expected and chapter.get("scenario", {}).get("description") == spec["objective"],
        C07=not inconsistent, C08=len(steps) == len(set(steps)),
        C09=present and all(d in order[:n-1] for d in spec["dependencies"]),
        C10=has("declin|exception|unavailable"), C12=has("version|edition") and has("review"),
        R01=has("first responding|intake"), R02=has("intake"), R03=has("on-call"),
        R04=has("qualified|counsellor"), R07=has("medical assessment"), R08=has("authoris|approv"),
        R09=has("emergency services"), R10=has("acknowledge|confirm receipt"),
        R11=has("backup"), R12=has("follow-up clinician") and has("accept|responsible"),
        L02="tone" not in terms, L04=not has("blame|your fault"), L05=not has("crazy|attention.seeking"),
        L07=not has(r"\b(?:he must|she must|real men|typical women)\b"),
        L08=sequence and all(len(t.split()) >= 2 and not PLACEHOLDER.search(t) for t in titles),
        L10=has("screen.reader|large.print|accessible format"),
    )
    details = []
    for code, rule in RULES.items():
        if rule["scope"] and n not in rule["scope"]:
            continue
        values = observations[code]
        if not rule["human"] and not values:
            raise ValueError(f"No test for {key}/{code}")
        if rule["human"]:
            points = None
            reason = "Professional judgement required."
        else:
            # Missing content cannot earn points just because no prohibited words appear.
            if not steps and code[0] in "SLRPA":
                values = [False]
            maximum = rule["score"]["max"]
            passed = sum(values)
            if passed == len(values):
                points = maximum
            elif passed:
                points = max(1, min(maximum - 1, round(maximum * passed / len(values))))
            else:
                points = 0
            reason = f"{sum(values)} of {len(values)} conditions met."
            if international and code in {"S06", "S11", "P11"}:
                reason = "Local evidence required. International guidance cannot verify this check."
            elif points < maximum and len(values) == len(titles):
                reason += " Check " + ", ".join(t for t, ok in zip(titles, values) if not ok) + "."
            elif not steps and points == 0:
                reason += " No supported procedure in this chapter."
        details.append({"id": code, "name": rule["name"], "points": points, "reason": reason,
                        "owner": rule["owner"], "action": rule["action"], "category": rule["category"],
                        "critical": rule["critical"]})
    return details, bad


def summarize(details):
    groups: dict[str, dict] = {}
    for category, (label, weight) in CRITERIA.items():
        items = [r for r in details if r["category"] == category]
        scored = [r for r in items if r["points"] is not None]
        failures = [f"{r['chapter']} / {r['id']} · {r['name']}" for r in scored if r["points"] < 4]
        groups[category] = {"id": category, "name": label, "weight": weight, "total": len(scored),
                            "pending": len(items)-len(scored), "passed": len(scored)-len(failures),
                            "earned": round(weight * sum(r["points"] for r in scored) / (4 * len(scored)), 2)
                            if scored else 0, "failures": failures}
    possible = sum(c["weight"] for c in groups.values() if c["total"])
    score = round(100 * sum(c["earned"] for c in groups.values()) / max(possible, 1), 2)
    return groups, score


def audit_international(result, plan, sources, corpus, verified_steps, assessment, response_ids):
    """Apply the 84 rules to the complete international text. No local approvals are inferred."""
    base = result["chapters"]
    if assessment.get("service_profile"):
        # Keep local approval and international evidence independent.
        plan, sources, corpus = clinical_inputs()
        local = {s["id"]: {r["title"]: r for r in s["sections"] if r.get("institutional")} for s in plan}
        base = [{**ch, "sections": dict(ch["sections"])} for ch in base]
        for ch in base:
            for title, row in local.get(ch["chapter_id"], {}).items():
                if title in ch["sections"]:
                    ch["sections"][title] = dict(question=row["question"], follow_up=row["follow_up"],
                                                  failure_code="local_policy_required", passage=None)
    specs, chapters, sources, extra, verified = international_chapters(
        plan, base, sources, result["international_guidance"]
    )
    if set(extra).intersection(corpus):
        raise ValueError("International reference IDs must be distinct from service evidence.")
    references = {**corpus, **extra}
    order = [c["chapter_id"] for c in chapters]
    by_id = {c["chapter_id"]: c for c in chapters}
    inconsistent = conflicts(chapters)
    withheld = set(inconsistent)
    if order != [spec["id"] for spec in specs] or assessment != result["consultation"]:
        withheld.update(spec["id"] for spec in specs)
    details, scores, missing = [], {}, []
    for n, spec in enumerate(specs, 1):
        key = spec["id"]
        items, bad = evaluate_chapter(n, spec, by_id.get(key, {}), order, references, sources,
                                      key in inconsistent, verified_steps.get(key), international=True)
        missing.extend(f"{key}/{title}" for title in bad)
        if bad:
            withheld.add(key)
        for item in items:
            item["chapter"] = key
        scores[key] = summarize(items)[1]
        details.extend(items)
    groups, score = summarize(details)
    scope = {"score": score, "checks": list(groups.values()), "details": details, "chapter_scores": scores,
             "verified_topics": sorted(verified), "missing": missing,
             "local_questions": sum(bool(row.get("institutional")) for spec in specs for row in spec["sections"])}
    if "routing" in assessment:
        scope["chapter_responses"] = chapter_responses(
            specs, assessment, withheld, version=result.get("guide_format", 1),
            drafts=result.get("guide_drafts"),
        )
        if result.get("guide_format", 1) >= 3:
            scope["guide_quality"] = guide_summary(scope["chapter_responses"])
    context = build_context_audit(assessment, scope, specs, references, response_ids, summarize)
    return scope, context


PROFILE_GOAL = SCORING.profile_goal_above
PROFILE_LABELS = {
    "international": "International SOP",
    "training": "Training clinic",
    "sample": "Sample organisation",
    "organisation": "Organisation register",
}


def profile_score(audit, profile):
    """Report the applicable grade without changing the repair or release gates."""
    scope = audit["international"]
    total = scope["local_questions"]
    if profile == "international":
        score = scope["score"]
        matched = len(scope["verified_topics"])
        # These checks still cost points but can only be verified by a local service.
        failed = any(row["critical"] and row["id"] not in {"S06", "S11", "P11"}
                     and row["points"] is not None and row["points"] < 4 for row in scope["details"])
        held = failed or bool(scope["missing"])
    else:
        if audit["service"]["profile"] != profile:
            raise ValueError("Service profile mismatch.")
        score = audit["score"]
        matched = len(audit["service"]["verified"])
        held = bool(audit["mandatory_failures"])
    ready = (not held and matched == total == 15 and not audit["verification"]["integrity_failures"]
             and not audit.get("scorecard", {}).get("response", {}).get("critical_failures")
             and audit["approval"] in {"pending", "attested"}
             and not any(row["critical"] and row["status"] in {"fail", "not_evaluated"}
                         for row in audit["response_checks"]))
    return {"profile": profile, "label": PROFILE_LABELS[profile], "simulated": profile in SIMULATIONS,
            "score": score, "matched": matched, "total": total, "goal_above": PROFILE_GOAL,
            "target_met": ready and score > PROFILE_GOAL}


def audit_clinical(result, *, report_progress=False):
    with model_scope(saved_session(result.get("local_models"))):
        return _audit_clinical(result, report_progress=report_progress)


def _audit_clinical(result, *, report_progress=False):
    profile = result["consultation"].get("service_profile")
    plan, sources, corpus = service_inputs(profile)
    chapters = result["chapters"]
    assessment = assess({k: result["consultation"].get(k) for k in Consultation.model_fields})
    initial_assessment = assessment
    if "routing" in result["consultation"]:
        assessment = apply_route(assessment, result["consultation"]["routing"])
    order = [c["chapter_id"] for c in chapters]
    by_id = {c["chapter_id"]: c for c in chapters}
    if report_progress:
        notify("consistency", "Comparing order, dependencies and repeated instructions")
    inconsistent = conflicts(chapters)
    details, blockers, review = [], [], []
    breakdown, scores, verified_steps = {}, {}, {}
    verified = order == [s["id"] for s in plan]
    prompts = read("config/clinical_review.json")
    if assessment != result["consultation"]:
        blockers.append("Consultation context has changed")
        verified = False
    for n, spec in enumerate(plan, 1):
        key = spec["id"]
        chapter = by_id.get(key, {})
        if result.get("wording_review") or "review_prompt" in chapter:
            owner, question = prompts[key]
            if chapter.get("review_prompt") != {"owner": owner, "question": question}:
                blockers.append(f"{key} / changed chapter review instructions")
                verified = False
        if list(chapter.get("sections", {})) != [r["title"] for r in spec["sections"]]:
            verified = False
        link = chapter.get("linked_step")
        if link is not None and link != verified_link(key, by_id, plan, corpus, sources):
            blockers.append(f"{key} / unverified linked instruction")
            verified = False
            link = None
        if link:
            verified_steps[key] = link
        items, bad = evaluate_chapter(n, spec, chapter, order, corpus, sources, key in inconsistent, link)
        for title in bad:
            blockers.append(f"{key} / {title} · missing or unverified evidence")
            if chapter.get("sections", {}).get(title, {}).get("passage"):
                verified = False
        for item in items:
            item["chapter"] = key
            ref = f"{key}/{item['id']}"
            if item["points"] is None:
                review.append(ref)
            elif item["critical"] and item["points"] < 4:
                blockers.append(f"{ref} · {item['name']}")
        breakdown[key], scores[key] = summarize(items)
        details.extend(items)
    trace = result.get("wording_review")
    if report_progress:
        notify("safety", "Screening the response and checking its evidence")
    ai = assess_response(assessment, chapters, result["response"], verified, inconsistent, trace)
    unavailable = trace is not None and trace.get("status") not in {"controlled", "checked"}
    if unavailable:
        blockers.append("No verified reply was retained. Response checks cannot be scored.")
    for row in ai:
        if unavailable:
            continue
        if row["status"] == "pending":
            review.append(row["id"])
        elif row["status"] == "fail" and row["critical"]:
            blockers.append(f"{row['id']} · {row['name']}")
    groups, score = summarize(details)
    _, response_search = response_evidence(assessment, chapters)
    identity = [VERSION, THRESHOLD, CRITERIA, plan, assessment, result["response"], trace, chapters, details, ai,
                response_search]
    international = None
    guidance = None
    policies = {}
    simulated_issuer = None
    if profile:
        for spec in plan:
            sections = by_id.get(spec["id"], {}).get("sections", {})
            for row in spec["sections"]:
                section = sections.get(row["title"], {})
                if (row.get("policy") and section.get("question") == row["question"]
                        and valid_evidence(section, row, corpus, sources)):
                    policies[f"{spec['id']}/{row['title']}"] = row["policy"]
                    if profile in SIMULATIONS:
                        simulated_issuer = sources[corpus[row["citation"]].source_id].authority
        if len(policies) != 15:
            blockers.append("One or more local policies are missing or no longer verified.")
        if "international_guidance" not in result:
            blockers.append("International procedures are required for this profile.")
    if "international_guidance" in result:
        cited = {s["citation"] for s in result["response"].get("suggestions", [])}
        response_ids = {s["required"] for s in response_search if s["found"] and s["required"] in cited}
        international, case_audit = audit_international(
            result, plan, sources, corpus, verified_steps, assessment, response_ids)
        drafts = policy_drafts(plan)
        identity.extend([result["international_guidance"], international, drafts])
        if result.get("policy_guidance_version") == 1:
            guidance = clinician_guidance(assessment, by_id, policies, result["international_guidance"],
                                          international["verified_topics"])
            identity.append(guidance)
        if len(international["verified_topics"]) != international["local_questions"]:
            blockers.append("International procedures are missing or could not be verified.")
    # New reviews also bind the extended checks, thresholds and repair rules.
    # Archives created before parameter versioning retain their original identity.
    if "audit_parameters_sha256" in result:
        identity.append(PARAMETER_HASH)
        if result["audit_parameters_sha256"] != PARAMETER_HASH:
            blockers.append("Audit parameters have changed. Generate a new draft before approval.")
    if "scorecard_sha256" in result:
        identity.append(SCORECARD_HASH)
        if result["scorecard_sha256"] != SCORECARD_HASH:
            blockers.append("The evaluation criteria have changed. Generate a new draft before approval.")
    if "local_models" in result:
        identity.append(result["local_models"])
    fingerprint = digest(identity)
    signoff = result.get("professional_review", {})
    reviewed = bool(signoff) and signoff.get("fingerprint") == fingerprint
    review_status = "stale" if signoff else "pending"
    if reviewed:
        from .professional_review import validate_review
        validate_review(signoff, fingerprint, review)
        review_status = {"approve": "attested", "revise": "changes_requested",
                         "reject": "rejected"}[signoff["decision"]]
        for row in ai:
            if row["status"] == "pending" and row["id"] in signoff["findings"]:
                row["status"] = signoff["findings"][row["id"]]
        for item in details:
            if item["points"] is None and f"{item['chapter']}/{item['id']}" in signoff["findings"]:
                item["reason"] = "Professional review · " + signoff["findings"][f"{item['chapter']}/{item['id']}"]
    mandatory = list(blockers)
    if review_status in {"rejected", "changes_requested", "stale"}:
        mandatory.append("Professional review requires a new decision.")
    if review_status != "attested":
        blockers.append("Professional review is incomplete or requires revision.")
    if score < THRESHOLD:
        blockers.append(f"Score below {THRESHOLD}")
    if profile in SIMULATIONS:
        blockers.append("Fictional policies for training only. Publication is prohibited.")
    elif not profile:
        blockers.append("International guidance only. Local service authorisation is outside this workflow.")
    for row in ai:
        rule = PARAMETERS.response_parameters[row["id"]]
        row.update(owner=rule.owner, pass_condition=rule.pass_condition)
        if unavailable:
            # The fallback text is an internal placeholder, never the model's answer.
            row["status"] = "not_evaluated"
            row.pop("measures", None)
        row["points"] = response_points(row)
    audit = {"version": VERSION, "score": score, "threshold": THRESHOLD, "checks": list(groups.values()),
            "response_search": response_search,
            "response_score": response_score(ai),
            "by_chapter": breakdown, "chapter_scores": scores, "details": details, "response_checks": ai,
            "verified_steps": verified_steps,
            "critical_failures": blockers, "review_items": review, "fingerprint": fingerprint,
            "approval": review_status,
            "publication": "blocked" if blockers else "eligible"}
    if international:
        audit["international"] = international
        audit["context"] = case_audit
        audit["policy_drafts"] = {key: value for key, value in drafts.items() if key not in policies}
    if profile:
        audit["service"] = {"profile": profile, "verified": policies, "open": 15 - len(policies)}
    audit["extended"] = diagnose(result, plan, corpus, sources, assessment, audit)
    history = result.get("action_review", {}) if result.get("audit_parameters_sha256") == PARAMETER_HASH else {}
    findings = signoff["findings"] if reviewed else {}
    audit["parameter_scores"] = parameter_scores(audit, trace, findings, history.get("initial_parameters"))
    if "local_models" in result:
        audit["local_models"] = result["local_models"]
    reply_failures = []
    if "scorecard_sha256" in result:
        last = ((trace or {}).get("attempts") or [{}])[-1]
        independent = bool(last.get("reviewer") and last.get("writer")
                           and last["writer"] != last["reviewer"] and last.get("independent_review"))
        audit["scorecard"] = build_scorecard(audit, assessment, result["response"], corpus, findings,
                                            independent=independent)
        comparison = audit["scorecard"]["response"]
        reply_failures = ["reply:" + code for code in comparison["critical_failures"]]
        # Technical success cannot substitute for a passing grade on generated prose.
        # If the legacy guards already requested a revision, keep their specific codes.
        if (comparison["source"] in {"llm", "controlled"} and not comparison["target_met"]
                and not reply_failures and not any(row["status"] in {"fail", "revise"} for row in ai)):
            reply_failures = ["reply:" + code for code in comparison["weak_parameters"]] or ["reply:unscored"]
    # The first 84 register entries already contributed to the official blockers.
    extra = [ref for ref in audit["extended"]["critical_failures"] if ref.split("/")[1] not in RULES]
    extra.extend(reply_failures)
    blockers.extend(extra)
    if blockers:
        audit["publication"] = "blocked"
    audit["mandatory_failures"] = mandatory + extra
    audit["verification"] = verification(audit)
    audit["verification"]["response_failures"].extend(reply_failures)
    if (guidance and verified and not inconsistent and not audit["verification"]["integrity_failures"]
            and review_status in {"pending", "attested"}):
        audit["policy_guidance"] = guidance
    if international:
        audit["profile_score"] = profile_score(audit, profile or "international")
        if simulated_issuer:
            audit["profile_score"]["issuer"] = simulated_issuer
    audit["response_target"] = response_target(
        ai, audit["verification"]["goal_above"],
        integrity_failures=audit["verification"]["integrity_failures"], approval=review_status,
    )
    if reply_failures:
        audit["response_target"]["target_met"] = False
        audit["response_target"]["failed"].extend(reply_failures)
    if international and case_audit["required"] and (
            reply_failures or
            unavailable or audit["verification"]["integrity_failures"] or assessment != result["consultation"]
            or review_status in {"rejected", "stale", "changes_requested"}
            or any(row["critical"] and row["status"] == "fail" for row in ai)):
        case_audit.update(target_met=False, score=None, initial_score=None, rounds=[], steps=[], covered=0,
                          stop="Held for verification. Check the response and source findings.")
    route = assessment.get("routing", {}).get("method")
    if route in ("recovered", "clarify"):
        initial = assess_response(initial_assessment, chapters, compose(initial_assessment, chapters),
                                  verified, inconsistent)
        audit["topic_repair"] = {
            "initial": response_target(initial, audit["verification"]["goal_above"]),
            "matched": route == "recovered",
            "topics": assessment["concerns"],
        }
    return audit
