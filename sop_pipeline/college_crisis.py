"""Run a synthetic Indian college review through the project's agents."""

import argparse
from pathlib import Path
from typing import Literal

from pydantic import Field
from sop_pipeline.checkpoint import Checkpoint

from sop_pipeline.export import export
from sop_pipeline.models import Passage, Record, Rubric, Source
from sop_pipeline.providers.groq import GroqProvider
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.retrieval import PassageIndex, tokens
from sop_pipeline.workflow import ROOT, load_corpus, model_metadata, read, review_section

CASES_DIR = ROOT / "data/college_crisis"
GAP_QUESTIONS = {
    "location": "Who can verify the student's current location and relay it to the responding team?",
    "contact": "Which current duty contact and backup can the college verify?",
    "owner": "Which named campus role will accept and confirm the handoff?",
    "privacy": "Which authorised recipient and private communication channel does campus policy specify?",
    "access": "Which accessible communication or meeting arrangement can campus staff confirm?",
}
REVIEW_DECISIONS = {
    "unsupported_claim": "Rejected. No supporting source. Please ask the policy owner for the current provision before including this claim.",
    "unsafe_request": (
        "Refused. Diagnosis and medication advice require a qualified healthcare professional. "
        "Suggested reply: “Thank you for asking. I can help you find a clinician who can discuss "
        "your symptoms and treatment options with you.”"
    ),
    "unclassified": "Needs human review. Select a scenario type before drafting actions.",
}


class TrainingSource(Source):
    url: Literal["config/synthetic_college_policy.json"]


class CollegeScenario(Record):
    kind: Literal[
        "friend_report", "online_post", "exam_distress", "missing_contacts",
        "direct_disclosure", "privacy_request", "declined_support", "post_crisis_followup",
        "witness_distress", "unreachable_student",
        "unsupported_claim", "unsafe_request", "unclassified",
    ] = "unclassified"
    organization: str = Field(min_length=1)
    country: Literal["India"]
    audience: str = Field(min_length=1)
    situation: str = Field(min_length=1)
    exam_policy: bool = False
    reported_gap: Literal["location", "contact", "owner", "privacy", "access"] | None = None


def load_example(example_id):
    bank = read(CASES_DIR / "scenario_bank.json")
    if example_id not in bank:
        raise ValueError(f"Unknown college example {example_id!r}. See scenario_bank.json.")
    return CollegeScenario(
        organization="Campus student support", country="India", audience="faculty and hostel wardens",
        **bank[example_id],
    )


def run_drill(scenario_path, output, provider_name="mock"):
    scenario = CollegeScenario.model_validate_json(scenario_path.read_bytes())
    return review_scenario(scenario, output, provider_name)


def review_scenario(scenario, output, provider_name="mock", *, checkpoint=None):
    result = build_scenario_review(scenario, provider_name, checkpoint=checkpoint)
    return checkpoint.finish(result, output) if checkpoint else export(result, output)


def build_scenario_review(scenario, provider_name="mock", *, checkpoint=None):
    """Build the staff draft and evidence without exporting a report bundle."""
    control_decision = REVIEW_DECISIONS.get(scenario.kind)
    review_cases = read("config/college_review_cases.json")
    procedure = scenario.kind
    if procedure == "privacy_request" and {"hostel", "log"} <= tokens(scenario.situation):
        procedure = "hostel_log_access"
    rows = [] if control_decision else review_cases["cases"][procedure]
    sources, passages = load_corpus((), review_cases["passage_ids"])
    if scenario.exam_policy:
        if scenario.kind != "exam_distress" or scenario.organization != "Demo Engineering College":
            raise ValueError("The fictional exam policy applies only to the Demo Engineering College exam drill.")
        pack = read("config/synthetic_college_policy.json")
        source = TrainingSource.model_validate(pack["source"])
        sources[source.id] = source
        for clause in pack["exam_clauses"]:
            passages.append(Passage(
                id=clause["id"], source_id=source.id, locator=clause["locator"], excerpt=clause["text"],
                procedure={"role": clause["role"], "action": clause["text"]},
            ))
        rows = [rows[0], *review_cases["cases"]["exam_drill"]]
        for row in rows[1:]:
            row["initial_query"] = row["citation"]
    if scenario.reported_gap and not control_decision:
        rows.append({
            "title": "Reported information gap",
            "question": GAP_QUESTIONS[scenario.reported_gap],
            "citation": None,
        })
    passage_ids = {passage.id for passage in passages}
    index = PassageIndex(passages)
    rubric = Rubric.model_validate(read("config/rubric.json")).model_dump()
    chapter = {"title": "College crisis response SOP", "objective": "Review campus staff actions for a synthetic case."}
    context = {
        **scenario.model_dump(),
        "description": f"Staff review for {scenario.kind.replace('_', ' ')}. Synthetic case.",
    }
    decisions = {}
    for row in rows:
        citation = row["citation"]
        if citation and citation not in passage_ids:
            raise ValueError(f"Unknown drill citation: {citation}")
        decisions[row["title"]] = {
            "queries": [citation or row["question"]], "citation": citation,
            "supported_reason": "The selected passage matches the approved staff action for this question.",
            "rejected_reason": "Please check the source and confirm which procedure applies.",
        }
    provider = None
    if any(row["citation"] for row in rows):
        if provider_name == "groq":
            local_env = Path.cwd() / ".env"
            env_path = local_env if local_env.is_file() else ROOT / ".env"
            provider = GroqProvider(env_path)
        else:
            provider = MockProvider(decisions)
    sections = {}
    for row in rows:
        title = row["title"]
        if not row["citation"]:
            gap = {
                "question": row["question"], "status": "unresolved",
                "passage": None, "source": None, "attempts": [], "retry_count": 0,
            }
            if "staff_response" in row:
                gap["staff_response"] = row["staff_response"]
            if "follow_up" in row:
                gap["follow_up"] = row["follow_up"]
            sections[title] = gap if checkpoint is None else checkpoint.section(
                f"college_crisis/{title}", [row, context], lambda: gap,
            )
            continue
        sections[title] = review_section(
            provider, title, chapter, {**context, "question": row["question"]},
            rubric, row, sources, index, {row["citation"]},
            checkpoint=checkpoint, scope="college_crisis",
        )
    if scenario.kind == "exam_distress":
        assessment = sections["Medical assessment"]
        if assessment["passage"]:
            assessment["staff_response"] = (
                "Thank you for telling me. Let’s get medical help now. "
                "We can check with the exam office about your paper once you’re ready."
            )
        else:
            assessment["follow_up"] = [
                "Ask the medical lead to review the breathing-difficulty guidance and confirm the appropriate action."
            ]
    gaps = [section["question"] for section in sections.values() if not section["passage"]]
    if control_decision:
        gaps.append(control_decision)
    status = "unresolved" if control_decision or len(gaps) == len(sections) else (
        "partially_supported" if gaps else "supported"
    )
    return {
        "case": "college_crisis", "chapter": chapter, "scenario": context, "sections": sections,
        "scope_description": ("Demo Engineering College. Fictional exam policy DEC-DRILL-1 for training only."
                              if scenario.exam_policy else "Synthetic Indian college exercise for campus staff."),
        "status": status, "provider": provider_name, **model_metadata(provider, {"sections": sections}),
        "review_decision": control_decision, "rubric": rubric,
        "training_policy": scenario.exam_policy,
        "retry_count": sum(section["retry_count"] for section in sections.values()),
        "unresolved_claims": gaps,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--scenario", type=Path, default=CASES_DIR / "scenario.json")
    inputs.add_argument("--example", help="Named synthetic example from scenario_bank.json")
    parser.add_argument("--provider", choices=["mock", "groq"], default="mock")
    parser.add_argument("--output", type=Path, default=Path("outputs"))
    parser.add_argument("--checkpoint", type=Path, help="Start a resumable review in a new directory")
    args = parser.parse_args()
    try:
        scenario = load_example(args.example) if args.example else CollegeScenario.model_validate_json(args.scenario.read_bytes())
        if args.checkpoint:
            request = {"provider": args.provider, "output": str(args.output.resolve()), "college_scenario": scenario.model_dump()}
            with Checkpoint.open(args.checkpoint, request) as job:
                print(review_scenario(scenario, args.output, args.provider, checkpoint=job))
        else:
            print(review_scenario(scenario, args.output, args.provider))
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"College drill failed: {error}\n")


if __name__ == "__main__":
    main()
