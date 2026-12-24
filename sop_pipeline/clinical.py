"""Professional SOP drafts for psychiatrists and psychologists using synthetic inputs."""

from contextlib import closing

from .agents.actions import INTERRUPTIONS, LINKS, improve, verified_link
from .service_policies import retrieve_policies, service_inputs
from .agents.clinical_review import ClinicalReviewer, MissingVerdict
from .agents.chapter_guides import generate_guides
from .chapter_responses import GUIDE_FORMAT
from .agents.routing import repair_unmatched, route_consultation
from .agents.wording import prepare_wording
from .agents.verification import snapshot, target_met
from .audit_rules import PARAMETER_FILE_HASH, PARAMETER_HASH, SCORECARD_HASH, PARAMETERS, REPAIRS
from .agents.consultation import assess, compose, EMERGENCY
from .clinical_audit import audit_clinical
from .evidence_cache import evidence_scope
from .evidence_trace import MOCK_SUPPORT, section_query
from .international import build_guidance
from .checkpoint import digest
from .local_models import EvidenceModels, model_manifest, model_scope
from .models import Rubric
from .progress import notify
from .providers.hosted import HostedProvider, ProviderLimitError, ProviderTimeoutError, ProviderUnavailableError
from .providers.mock import MockProvider
from .reply_scorecard import score_reply
from .reply_cycle import repair_feedback
from .response_audit import assess_response, response_points, response_target
from .parameter_scores import comparison, response_reason
from .retrieval import PassageIndex
from .workflow import read, review_section


def review_candidates(rows, index):
    candidates = {}
    for (chapter, title), row in rows.items():
        citation = row["citation"]
        if citation not in index.passages:
            continue
        matches = index.search(section_query(row, True))
        passage = next((p for p in matches if p.id == citation), None)
        if passage is None:
            # The same approved locator is used by the targeted retrieval retry.
            passage = next(iter(index.search(citation)), None)
        if passage and passage.id == citation:
            candidates[title] = {"key": f"{chapter}/{title}", "question": row["question"],
                                 "citation": citation, "excerpt": passage.excerpt,
                                 "action": passage.procedure.action}
    return candidates


def consultation_request(case_id="stress", role="Psychologist", text=None, immediate_concern=False, *,
                         service_profile="international"):
    cases = read("config/clinical_cases.json")
    if text is not None:
        case_id = "custom"
    elif case_id in cases:
        text = cases[case_id]["description"]
    else:
        raise ValueError("Unknown consultation type.")
    request = dict(case_id=case_id, role=role, text=text, immediate_concern=immediate_concern)
    if service_profile != "international":
        request["service_profile"] = service_profile
    assess(request)
    return request


def unresolved(row, reason):
    return {
        "question": row["question"], "status": "unresolved", "passage": None, "source": None,
        "attempts": [], "retry_count": 0, "failure_code": reason,
        "follow_up": row.get("follow_up", ["Verify the source and repeat this section with a clinical reviewer."]),
    }


def build_clinical(provider, request, *, checkpoint=None, generate_only=False, llm_guides=False):
    notify("intake")
    # A resumed legacy request must use the current repair policy.
    request = {key: value for key, value in request.items() if key != "reply_mode"}
    assessment = assess(request)
    notify("compliance")
    plan, sources, corpus = service_inputs(assessment.get("service_profile"))
    local = {row["citation"] for spec in plan for row in spec["sections"] if row.get("institutional")}
    mode = getattr(provider, "local_models", "off")
    protected = assessment["urgent"] or {"Medication", "Clinical questions"}.intersection(assessment["concerns"])
    session = EvidenceModels(mode) if mode != "off" and not protected else None
    assessment = route_consultation(provider, assessment, checkpoint)
    with model_scope(session), closing(PassageIndex(
        [p for p in corpus.values() if p.id not in local], include_actions=True, hybrid=True
    )) as index:
        return run_clinical(provider, assessment, plan, sources, corpus, index, checkpoint, generate_only, llm_guides)


def screen_reply(result, reply):
    """Collect local guard failures without creating a reviewer verdict or publishing a score."""
    previous = {r["id"]: r["status"] for r in result.get("audit", {}).get("response_checks", [])}
    checks = assess_response(
        result["consultation"], result["chapters"], {**reply, "review_required": True},
        verified=previous.get("AI04") != "fail", contradictions=previous.get("AI15") == "fail",
        screening=True,
    )
    target = response_target(checks, REPAIRS.goal_above)
    feedback = {}
    for row in checks:
        if row["status"] != "fail":
            continue
        rule = PARAMETERS.response_parameters[row["id"]]
        fields = comparison(rule, response_points(row), None, response_reason(row, rule), row["status"])
        feedback[row["id"]] = {k: fields[k] for k in
                               ("actual_score", "expected_score", "gap", "reason", "corrective_action")}
    return dict(score=target["score"], feedback=feedback,
                parameter_scores={r["id"]: response_points(r) for r in checks})


def run_clinical(provider, assessment, plan, sources, corpus, index, checkpoint, generate_only, llm_guides=False):
    rubric = Rubric.model_validate(read("config/rubric.json")).model_dump()
    if type(provider) is MockProvider:
        provider = MockProvider({
            row["title"]: {"queries": [row["citation"]], "citation": row["citation"],
                           "supported_reason": MOCK_SUPPORT,
                           "rejected_reason": "The approved source is unavailable."}
            for spec in plan for row in spec["sections"] if row["citation"]
        })
    rows = {(spec["id"], row["title"]): row for spec in plan for row in spec["sections"]}
    policies = None
    live = isinstance(provider, HostedProvider)
    reviewer = provider
    if live:
        scope = evidence_scope(assessment, plan, sources, corpus)
        if model_manifest():
            scope = digest([scope, model_manifest()])
        reviewer = ClinicalReviewer(provider, review_candidates(rows, index), checkpoint, scope)
    prompts = read("config/clinical_review.json") if live else {}
    unavailable = None
    retry_after = None

    def generate(chapter, title, task=None, round_number=0):
        nonlocal unavailable, retry_after, policies
        key = chapter["chapter_id"]
        row = rows[key, title]
        citation = row["citation"]
        if row.get("policy"):
            # First establish the WHO-only baseline. Retrieve service clauses once on demand.
            if not task and not generate_only:
                return unresolved(row, "policy_available")
            if policies is None:
                notify("evidence", "Matching local policy clauses against the approval register")
                policies = retrieve_policies(plan, sources, corpus)
            return policies.get((key, title)) or unresolved(row, "policy_not_retrieved")
        if citation not in corpus:
            return unresolved(row, row.get("withheld", "local_policy_required"))
        if unavailable and not (live and f"{key}/{title}" in reviewer.decisions):
            return unresolved(row, unavailable)

        # Never include the fictional account or model-generated review text in a repair prompt.
        context = {"clinical": True, "question": row["question"], "description": chapter["chapter"]["objective"],
                   "audience": assessment["role"], "jurisdiction": "International guidance"}
        if key in assessment["related"]:
            context["topics"] = assessment["concerns"]
        scope = key
        budget = rubric
        if task:
            context["repair"] = {"checks": task["checks"], "action": task["action"],
                                 "point_gaps": task["gaps"],
                                 "previous_failure": task["reason"]}
            scope = f"actions/{round_number}/{key}"
            budget = {**rubric, "max_retries": 0}
        try:
            query = citation if task else section_query(row, live)
            section = review_section(reviewer, title, chapter["chapter"], context, budget,
                                     {**row, "initial_query": query}, sources, index, {citation},
                                     checkpoint=checkpoint, scope=scope)
        except MissingVerdict:
            return unresolved(row, "missing_verdict")
        except ProviderTimeoutError:
            if live:
                unavailable = "provider_timeout"
            return unresolved(row, "provider_timeout")
        except ProviderUnavailableError:
            unavailable = "provider_unavailable"
            return unresolved(row, unavailable)
        except RuntimeError as error:
            if not isinstance(error, ProviderLimitError) and not str(error).startswith("Groq rate limit"):
                raise
            unavailable = "rate_limited"
            retry_after = getattr(error, "retry_after", None)
            return unresolved(row, unavailable)
        if not section["passage"]:
            section = {**section, "follow_up": ["Check the approved passage and rerun this section."]}
        elif type(provider) is MockProvider:
            section["attempts"][-1]["review_method"] = "mock"
        return section

    chapters = []
    for position, spec in enumerate(plan, 1):
        notify("chapter", spec["title"], position=position, total=len(plan))
        chapter = {"chapter_id": spec["id"], "scenario": {"description": spec["objective"]},
                   "chapter": {k: spec[k] for k in ("title", "objective", "dependencies")}}
        if live:
            owner, question = prompts[spec["id"]]
            chapter["review_prompt"] = {"owner": owner, "question": question}
        chapter["sections"] = {row["title"]: generate(chapter, row["title"]) for row in spec["sections"]}
        chapters.append(chapter)

    guidance = build_guidance(plan, sources)
    result = assemble_clinical(assessment, chapters, generate_only, guidance=guidance)
    revised = repair_unmatched(assessment, result.get("audit", {}).get("response_target"))
    if revised != assessment:
        assessment = revised
        result = assemble_clinical(assessment, chapters, generate_only, guidance=guidance)

    def regenerate(chapter, task, round_number):
        return generate(chapter, task["section"], task, round_number)

    def available_links(current):
        by_id = {c["chapter_id"]: c for c in current}
        return {key: verified_link(key, by_id, plan, corpus, sources) for key in LINKS}

    if not generate_only:
        result = improve(result, regenerate, lambda updated: assemble_clinical(assessment, updated, guidance=guidance),
                         available_links=available_links, provider_stop=unavailable)
    if live:
        if checkpoint and reviewer.batches:
            checkpoint.state["evidence_batches"] = reviewer.batches
            checkpoint.state.pop("partial_evidence", None)
            checkpoint.save()
        result["evidence_batches"] = (checkpoint.state.get("evidence_batches", []) if checkpoint
                                      else reviewer.batches)
        if unavailable:
            trace = {"status": unavailable, "retry_after": retry_after, "attempts": []}
        else:
            def grade(proposal):
                # Audit each reviewed candidate before retaining it or marking its checkpoint complete.
                trace = {name: value for name, value in proposal.items() if name != "response"}
                candidate = {**result, "wording_review": trace, "response": proposal["response"]}
                audit = audit_clinical(candidate)
                points = {row["id"]: row["points"] for row in audit["response_checks"]}
                target = audit["response_target"]
                scores = audit["parameter_scores"]["response_parameters"]
                feedback = {
                    code: {key: scores[code][key] for key in
                           ("actual_score", "expected_score", "gap", "reason", "corrective_action")}
                    for code in target["failed"] if code in scores
                }
                comparison = audit["scorecard"]["response"]
                feedback.update({k: v for k, v in repair_feedback(comparison).items() if k in target["failed"]})
                return {**target, "parameter_scores": points, "feedback": feedback,
                        "reply_score": comparison["score"]}

            trace = dict(prepare_wording(
                provider, result, checkpoint, grade=None if generate_only else grade,
                measure=lambda reply, **signals: score_reply(assessment, reply, corpus, **signals),
                screen=lambda reply: screen_reply(result, reply),
            ))
        if "response" in trace:
            result["response"] = trace.pop("response")
        result["wording_review"] = trace
    if not generate_only:
        notify("audit", "Final wording, safety and evidence")
        result["audit"] = audit_clinical(result, report_progress=True)
        if live and llm_guides:
            result["guide_drafts"] = generate_guides(provider, result, checkpoint)
            result["audit"] = audit_clinical(result)
        review = result["action_review"]
        wording_status = result.get("wording_review", {}).get("status")
        if wording_status in INTERRUPTIONS:
            review["stop"] = INTERRUPTIONS[wording_status]
        elif review["stop"] == "Score above target" and not target_met(result["audit"]):
            review["stop"] = "Final wording requires review"
        snapshot(result["audit"], review["initial_score"], review["rounds"], review["remaining"],
                 "Final verification", review["stop"])
    return result


def assemble_clinical(assessment, chapters, generate_only=False, *, guidance=None):
    """Recompute consultation wording and status from the retained sections."""
    gaps = [f"{ch['chapter_id']} / {title} · {section['question']}"
            for ch in chapters for title, section in ch["sections"].items() if not section["passage"]]
    total = sum(len(c["sections"]) for c in chapters)
    status = "supported" if not gaps else ("unresolved" if len(gaps) == total else "partially_supported")
    result = {
        "case": "clinical-manual", "title": "Mental health practice · Clinical SOP",
        "audit_parameters_sha256": PARAMETER_HASH,
        "audit_parameters_file_sha256": PARAMETER_FILE_HASH,
        "scorecard_sha256": SCORECARD_HASH,
        "policy_guidance_version": 1,
        "guide_format": GUIDE_FORMAT,
        "scope_description": {
            "training": "Fictional clinic policies for training only. Never use for patient care or publication.",
            "sample": "Sample organisation. Fictional policies for testing only. Never use for patient care or publication.",
            "organisation": "Organisation policy review. Verify the service approvals before use.",
        }.get(assessment.get("service_profile"), "International guidance only. Local policy and professional review required."),
        "consultation": assessment, "response": compose(assessment, chapters), "chapters": chapters,
        "status": status, "unresolved_claims": gaps,
        "retry_count": sum(s["retry_count"] for c in chapters for s in c["sections"].values()),
    }
    if model_manifest() is not None:
        result["local_models"] = model_manifest()
    if guidance is not None:
        result["international_guidance"] = guidance
    if assessment["urgent"]:
        result["safety_notice"] = EMERGENCY
    if generate_only:
        result["generation_only"] = True
    else:
        notify("audit")
        result["audit"] = audit_clinical(result, report_progress=True)
    return result
