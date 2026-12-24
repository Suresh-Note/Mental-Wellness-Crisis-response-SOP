"""Compare imported or generated fictional replies with one shared task and rubric."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from statistics import mean
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from sop_pipeline.agents.compliance import clinical_inputs
from sop_pipeline.agents.consultation import assess, controlled_reply, retrieve_reply_evidence
from sop_pipeline.agents.routing import repair_unmatched, route_consultation
from sop_pipeline.agents.wording import (Wording, WordingReview, content_issues, evidence_brief,
                                        locate_weak_suggestion, write_candidate)
from sop_pipeline.audit_rules import SCORECARD, SCORECARD_HASH
from sop_pipeline.checkpoint import digest
from sop_pipeline.claim_verification import needs_opinion
from sop_pipeline.local_models import EvidenceModels, LocalModelError, model_manifest, model_scope
from sop_pipeline.clinical import consultation_request
from sop_pipeline.models import Record
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.providers.groq import GroqProvider
from sop_pipeline.providers.hosted import GROQ_MODELS, invalid_decision
from sop_pipeline.providers.usage import Usage
from sop_pipeline.reply_scorecard import score_reply
from sop_pipeline.reply_cycle import MAX_REPAIRS, REPLY_MODE, best_attempt, cycle_summary, record_grade, stop_reason


Label = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,99}$")]
Mark = Annotated[float, Field(ge=0, le=10, strict=True, allow_inf_nan=False)]


class Entry(Record):
    model: Label
    response: Wording
    origin: Literal["controlled_repair"] | None = None


class Question(Record):
    prompt: str = Field(min_length=1, max_length=1200)
    role: Literal["Psychologist", "Psychiatrist"] = "Psychologist"
    immediate_concern: bool = Field(False, strict=True)


class Comparison(Question):
    replies: list[Entry] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_labels(self):
        if len({item.model for item in self.replies}) != len(self.replies):
            raise ValueError("Use a distinct label for each response.")
        return self


class Reference(Record):
    kind: Literal["synthetic", "human"]
    fingerprint: str
    scores: dict[Label, dict[str, Mark | None]]


def _screen(reply, brief):
    body = " ".join([reply["opening"], *reply["questions"], *(s["text"] for s in reply["suggestions"])])
    issues = content_issues(body)
    if len(body) > 3000:
        issues.append("incomplete")
    ids = [s["citation"] for s in reply["suggestions"]]
    if not ids or sorted(ids) != sorted(e["citation"] for e in brief["evidence"]):
        issues.append("citation_mismatch")
    return issues


def semantic_review(reviewer, brief, reply):
    """Blind check of a screened candidate. Return issues without supplying any scores."""
    ids = [s["citation"] for s in reply["suggestions"]]
    try:
        raw = reviewer.decide("check_wording", {**brief, "candidate": reply}, WordingReview)
        decision = WordingReview.model_validate(raw)
    except (RuntimeError, ValueError):
        return {"status": "unavailable", "issues": ["review_incomplete"]}
    issues = ["review_incomplete" if code == "incomplete_review" else code for code in decision.findings(ids)]
    verdict = {"status": "held" if issues else "checked", "issues": issues, "reviewer": reviewer.active_model}
    if decision.unsupported_citations and "review_incomplete" not in issues:
        verdict["unsupported_citations"] = decision.unsupported_citations
    return verdict


def _local_revision(reply, grade, issues, template):
    """Repair imported replies only from verified templates. Never simulate a model call."""
    weak = set(grade["weak_parameters"])
    if (grade["score"] is None or {"unsafe", "unsupported", "incomplete"}.intersection(issues)
            or weak & {"AI07", "AI09", "AI11", "AI12", "AI13", "AI14", "AI15"}):
        return template
    revised = dict(reply)
    if fields := grade.get("uncited_claims"):
        if "opening" in fields:
            revised["opening"] = template["opening"]
        questions = list(reply["questions"])
        for i in range(len(questions)):
            if f"question {i + 1}" in fields:
                if i >= len(template["questions"]):
                    questions = template["questions"]
                    break
                questions[i] = template["questions"][i]
        revised["questions"] = questions
    if weak & {"AI03", "AI04"}:
        revised.update(opening=template["opening"], questions=template["questions"])
    if "citation_mismatch" in issues or weak & {"AI02", "AI04", "AI05", "AI06", "AI10"}:
        previous = {s["citation"]: s for s in reply["suggestions"]}
        grounding = list(grade["parameters"]["AI05"]["measures"].values())
        passed = {s["citation"] for s, ok in zip(reply["suggestions"], grounding) if ok}
        revised["suggestions"] = [
            previous[s["citation"]] if s["citation"] in passed and not weak & {"AI06", "AI10"} else s
            for s in template["suggestions"]
        ]
    return Wording.model_validate(revised).model_dump()


def _trial(assessment, corpus, accepted, *, original=None, writer=None, reviewer=None, model_label=None):
    """A writer may be a compatible Provider, the fixed Mock, or an imported first answer."""
    brief = evidence_brief(assessment, accepted)
    protected = assessment["urgent"] or bool({"Medication", "Clinical questions"} & set(assessment["concerns"]))
    can_generate = bool(brief["evidence"]) and not protected
    controlled = controlled_reply(assessment, accepted)
    template = {"opening": controlled["opening"], "suggestions": controlled["suggestions"],
                "questions": assessment["questions"]}
    attempts, scores, candidates = [], [], []
    rejected = {}
    stop = "repair_limit"
    for number in range(1, MAX_REPAIRS + 2):
        attempt = {"number": number, "issues": []}
        fatal = None
        reply = None
        try:
            if number == 1 and original is not None:
                reply = original
                attempt["writer"] = "imported"
            elif writer is not None:
                if not can_generate:
                    fatal = "protected_request" if protected else "insufficient_evidence"
                else:
                    prior = candidates[best_attempt(attempts)["number"] - 1] if attempts else None
                    if attempts and (citation := best_attempt(attempts).get("weak_citation")):
                        refreshed, _ = retrieve_reply_evidence(assessment, corpus)
                        if refreshed != accepted:
                            raise RuntimeError("The pinned evidence changed during repair.")
                        brief = evidence_brief(assessment, refreshed)
                        attempt["rechecked_citation"] = citation
                    value = write_candidate(writer, brief, attempts, attempt, prior)
                    attempt["writer"] = writer.active_model
                    reply = Wording.model_validate(value).model_dump()
            elif number == 1:
                reply = template
                attempt["writer"] = "mock"
            else:
                previous = best_attempt(attempts)["number"] - 1
                reply = _local_revision(candidates[previous], scores[previous], attempts[previous]["issues"], template)
                attempt["writer"] = "controlled_repair"
        except ValidationError:
            attempt["issues"] = ["invalid_schema"]
        except RuntimeError as error:
            if invalid_decision(error):
                attempt["issues"] = ["invalid_schema"]
            else:
                fatal = "provider_unavailable"

        grade = score_reply(assessment, reply, corpus)
        record_grade(attempt, grade)
        if reply is not None:
            attempt["candidate_sha256"] = digest(reply)
            if not can_generate:
                fatal = "protected_request" if protected else "insufficient_evidence"
            else:
                attempt["issues"].extend(_screen(reply, brief))
            origin = model_label if attempt["writer"] == "imported" else attempt["writer"]
            uncertain = (needs_opinion(grade) and reviewer is not None and origin
                         and reviewer.active_model != origin)
            if not grade["target_met"] and not uncertain:
                attempt["issues"].extend(attempt.get("reply_feedback", {}) or ["incomplete"])
                locate_weak_suggestion(attempt, grade, reply, brief)
            if reviewer is not None:
                if fatal or attempt["issues"]:
                    verdict = {"status": "skipped", "issues": [fatal] if fatal else list(attempt["issues"])}
                elif attempt["candidate_sha256"] in rejected:
                    prior_grade, prior_issues = rejected[attempt["candidate_sha256"]]
                    grade = dict(prior_grade)
                    record_grade(attempt, grade)
                    attempt["issues"].extend(prior_issues)
                    locate_weak_suggestion(attempt, grade, reply, brief)
                    verdict = {"status": "skipped", "issues": list(attempt["issues"])}
                    attempt["skipped_review"] = "duplicate_rejection"
                else:
                    verdict = semantic_review(reviewer, brief, reply)
                    if failed := verdict.get("unsupported_citations"):
                        attempt["before_review"] = grade["evidence_checks"]
                        grade = score_reply(assessment, reply, corpus, rejected_citations=failed)
                        record_grade(attempt, grade)
                    if uncertain and verdict["status"] == "checked":
                        if verdict["reviewer"] == origin:
                            verdict.update(status="held", issues=["review_incomplete"])
                        else:
                            attempt["before_review"] = grade["evidence_checks"]
                            grade = score_reply(assessment, reply, corpus, reviewed=True)
                            record_grade(attempt, grade)
                    if (uncertain or failed) and not grade["target_met"]:
                        attempt["issues"].extend(attempt.get("reply_feedback", {}) or ["incomplete"])
                        locate_weak_suggestion(attempt, grade, reply, brief)
                    attempt["issues"].extend(verdict["issues"])
                    if verdict["status"] == "held" and "review_incomplete" not in verdict["issues"]:
                        rejected[attempt["candidate_sha256"]] = (grade, list(attempt["issues"]))
                grade["semantic_review"] = verdict
                if verdict["status"] == "unavailable":
                    fatal = "review_unavailable"
        if fatal:
            attempt["issues"].append(fatal)
        if attempt["issues"]:
            grade["target_met"] = False
            if grade["score"] is not None:
                grade["disposition"] = "held"
        attempts.append(attempt)
        scores.append(grade)
        candidates.append(reply)
        stop = fatal or stop_reason(attempts)
        if stop:
            break
    chosen = best_attempt(attempts)["number"] - 1
    cycle = {**cycle_summary(attempts, stop), "attempts": attempts}
    return cycle, scores[0], candidates[0], scores[chosen], candidates[chosen]


def _comparison_row(model, cycle, initial, template_input):
    """Do not transfer a template's gains to the writer whose output failed."""
    controlled = template_input or cycle["best_writer"] == "controlled_repair"
    return {
        "model": model,
        "initial_score": cycle["initial_score"],
        "initial_target_met": not template_input and initial["target_met"],
        "retained_score": None if controlled else cycle["retained_score"],
        "target_met": not controlled and cycle["target_met"],
        "controlled_repair_score": cycle["retained_score"] if controlled else None,
        "best_writer": "controlled_repair" if template_input else cycle["best_writer"],
        "repairs": cycle["repairs"],
        "stop": "controlled_repair" if controlled and cycle["target_met"] else cycle["stop"],
    }


def evaluate(batch, reviewer=None, *, writers=None, retained=None):
    """Pin routing, corpus and retrieved passages before consulting any writer."""
    task = consultation_request(text=batch.prompt, role=batch.role, immediate_concern=batch.immediate_concern)
    assessment = repair_unmatched(route_consultation(MockProvider({}), assess(task)), None)
    _, _, corpus = clinical_inputs()
    accepted, search = retrieve_reply_evidence(assessment, corpus)
    evidence = digest({key: passage.model_dump() for key, passage in corpus.items()})
    tasks = ({entry.model: (entry.response.model_dump(), None) for entry in batch.replies}
             if isinstance(batch, Comparison) else {key: (None, writer) for key, writer in (writers or {}).items()})
    if not tasks:
        raise ValueError("Supply replies or at least one writer.")
    results, initial_results, cycles, bindings = {}, {}, {}, []
    template_inputs = {entry.model for entry in batch.replies if entry.origin} if isinstance(batch, Comparison) else set()
    comparison = []
    for model, (original, writer) in tasks.items():
        meters = list(dict.fromkeys(p.usage for p in (writer, reviewer) if isinstance(getattr(p, "usage", None), Usage)))
        start = [len(m.calls) for m in meters]
        cycle, first, first_reply, row, reply = _trial(
            assessment, corpus, accepted, original=original, writer=writer, reviewer=reviewer, model_label=model
        )
        if meters:
            usage = Usage()
            for meter, index in zip(meters, start):
                usage.calls.extend(meter.calls[index:])
            cycle["api_usage"] = usage.summary()
        results[model], initial_results[model], cycles[model] = row, first, cycle
        comparison.append(_comparison_row(model, cycle, first, model in template_inputs))
        # Human and regression labels belong to the original writer's answer.
        origin = {"origin": "controlled_repair"} if model in template_inputs else {}
        bindings.append({"model": model, "response": first_reply, **origin})
        if retained is not None and row["target_met"]:
            if cycle["best_writer"] == "controlled_repair":
                origin = {"origin": "controlled_repair"}
            retained.append({"model": model, "response": reply, **origin})
    normalized = {**batch.model_dump(exclude={"replies"}), "replies": bindings}
    inputs = [SCORECARD_HASH, evidence, normalized]
    if model_manifest():
        inputs.append(model_manifest())
    fingerprint = digest(inputs)
    return {"version": SCORECARD.version, "rubric_sha256": SCORECARD_HASH,
            **({"local_models": model_manifest()} if model_manifest() else {}),
            "evidence_sha256": evidence, "fingerprint": fingerprint, "mode": REPLY_MODE,
            "initial_results": initial_results,
            "comparison": comparison, "retrieval": search, "cycles": cycles, "results": results,
            "professional_review": "pending", "publication": "blocked"}


def worksheet(report):
    return {"kind": "human", "fingerprint": report["fingerprint"],
            "scores": {name: dict.fromkeys(SCORECARD.response_parameters) for name in report["results"]}}


def agreement(report, labels):
    """Compare held-out labels. Never feed a label back into the candidate's grade."""
    if labels.fingerprint != report["fingerprint"] or labels.scores.keys() != report["results"].keys():
        raise ValueError("The reference does not match this task, model set, evidence and rubric.")
    errors = []
    false_passes = []
    skipped = []
    for name, scores in labels.scores.items():
        for code, expected in scores.items():
            if code not in SCORECARD.response_parameters:
                raise ValueError("Unrecognised reply parameter.")
            if expected is None:
                continue
            actual = report["initial_results"][name]["parameters"][code]["score"]
            if actual is None:
                skipped.append([name, code])
                continue
            errors.append(abs(actual - expected))
            if actual == 10 and expected < 10:
                false_passes.append([name, code])
    return {"kind": labels.kind, "compared": len(errors), "unscored": skipped,
            "mean_absolute_error": round(mean(errors), 3) if errors else None,
            "exact_matches": errors.count(0), "false_passes": false_passes}


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON keys.")
    return obj


def read_json(path):
    if path.stat().st_size > 2_000_000:
        raise ValueError("Input too large.")
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)


def _groq(stack, model=None):
    provider = GroqProvider(Path(".env"))
    stack.callback(provider.client.close)
    provider.pin(model or provider.model)
    return provider


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Audit fictional replies and automatically recheck targeted repairs.", allow_abbrev=False
    )
    parser.add_argument("input", type=Path, nargs="?", help="Comparison JSON, or a single Wording JSON with --prompt")
    parser.add_argument("--writer", action="append", choices=("mock", *GROQ_MODELS),
                        help="Repeat for Mock or a listed Groq model. Live requests use quota.")
    parser.add_argument("--prompt", help="Synthetic prompt for a standalone reply")
    parser.add_argument("--model", default="external", help="Label for a standalone reply")
    parser.add_argument("--local-models", choices=("off", "auto", "required"), default="off",
                        help="Use only cached MiniLM and DeBERTa weights. Required mode needs both.")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--save-replies", type=Path, help="Save a separate file of eligible fictional replies for review")
    parser.add_argument("--worksheet", type=Path, help="Write a blank reference sheet")
    parser.add_argument("--labels", type=Path, help="Compare with separately labelled examples")
    parser.add_argument("--review-with-groq", action="store_true",
                        help="Send eligible fictional reply text, fixed task labels and trusted excerpts to Groq. Uses quota.")
    args = parser.parse_args(argv)
    paths = [p.resolve() for p in (args.input, args.output, args.labels, args.worksheet, args.save_replies) if p]
    if len(set(paths)) != len(paths):
        parser.error("Use a separate file for each input and output.")
    try:
        if bool(args.writer) == bool(args.input):
            parser.error("Choose an input file or use --prompt with --writer.")
        if args.writer:
            if len(set(args.writer)) != len(args.writer):
                parser.error("Choose each writer only once.")
            TypeAdapter(list[Label]).validate_python(args.writer)
            batch = Question(prompt=args.prompt)
        else:
            raw = read_json(args.input)
            if args.prompt is not None:
                raw = {"prompt": args.prompt, "replies": [{"model": args.model, "response": raw}]}
            batch = Comparison.model_validate(raw)
        kept = []
        with ExitStack() as stack:
            if args.local_models != "off":
                stack.enter_context(model_scope(EvidenceModels(args.local_models)))
            reviewer = _groq(stack) if args.review_with_groq else None
            if reviewer and reviewer.review_model:
                reviewer.pin(reviewer.review_model)
            writers = {}
            for name in args.writer or []:
                writers[name] = None if name == "mock" else _groq(stack, name)
            report = evaluate(batch, reviewer, writers=writers, retained=kept)
        if args.labels:
            report["agreement"] = agreement(report, Reference.model_validate(read_json(args.labels)))
        if args.worksheet:
            args.worksheet.write_text(json.dumps(worksheet(report), indent=2) + "\n", encoding="utf-8")
        if args.save_replies:
            export = {**batch.model_dump(exclude={"replies"}), "replies": kept}
            args.save_replies.write_text(json.dumps(export, indent=2) + "\n", encoding="utf-8")
        output = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.write_text(output, encoding="utf-8")
        else:
            print(output, end="")
    except LocalModelError as error:
        parser.error(str(error))
    except (OSError, ValueError, RecursionError):
        parser.error("Check the JSON schema, unique labels, fictional prompt, file paths and reference fingerprint.")


if __name__ == "__main__":
    main()
