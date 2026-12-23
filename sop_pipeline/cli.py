"""Command-line entry point for generating a full manual or running a demo."""

import argparse
import json
import sys
from pathlib import Path

from .clinical import build_clinical, consultation_request
from .clinical_audit import audit_clinical
from .profile_comparison import compare_profiles, format_profile
from .context_audit import format_context
from .professional_review import review_file
from .agents.consultation import assess, EMERGENCY
from .checks import preflight
from .checkpoint import Checkpoint
from .export import export
from .parameter_scores import score_report
from .run_store import read_bundle, verify_bundle
from .providers.groq import GroqProvider
from .providers.mock import MockProvider
from .response_audit import format_target
from .progress import notify
from .workflow import DEMO_CASES, ROOT, model_metadata, read, run, run_manual


def run_and_export(provider_name, output, *, case=None, chapter_id=None, checkpoint=None,
                   publish=False, generate_only=False, consultation=None):
    if provider_name == "groq":
        local_env = Path.cwd() / ".env"
        provider = GroqProvider(local_env if local_env.exists() else ROOT / ".env")
    elif provider_name == "mock":
        provider = MockProvider({} if consultation else read("config/mock_responses.json"))
    else:
        raise ValueError(f"Unknown provider: {provider_name!r}")

    if consultation:
        result = build_clinical(provider, consultation, checkpoint=checkpoint, generate_only=generate_only)
        result["publication_requested"] = publish
    elif case is None:
        result = run_manual(provider, checkpoint=checkpoint)
    else:
        result = run(provider, case, chapter_id, checkpoint=checkpoint)
    result.update(provider=provider_name, **model_metadata(provider, result))
    notify("export")
    directory = checkpoint.finish(result, output) if checkpoint else export(result, output)
    return result, directory


def continue_job(argv):
    command = argv[0]
    parser = argparse.ArgumentParser(prog=f"sop-pipeline {command}")
    parser.add_argument("directory", type=Path)
    if command == "repair":
        parser.add_argument("--section", required=True, help="Chapter ID/section title")
    args = parser.parse_args(argv[1:])
    try:
        with Checkpoint.open(args.directory, repair=getattr(args, "section", None)) as job:
            request = job.state["request"]
            output = Path(request["output"])
            if "college_scenario" in request:
                from sop_pipeline.college_crisis import CollegeScenario, review_scenario
                scenario = CollegeScenario.model_validate(request["college_scenario"])
                directory = review_scenario(scenario, output, request["provider"], checkpoint=job)
            elif request.get("college_manual") and not request.get("consultation"):
                # Older clinical checkpoints also set the full-manual flag.
                raise ValueError("This checkpoint belongs to the retired college SOP workflow.")
            else:
                result, directory = run_and_export(request["provider"], output, case=request["case"],
                                              chapter_id=request["chapter"], checkpoint=job,
                                              consultation=request.get("consultation"),
                                              publish=request.get("publish", False),
                                              generate_only=request.get("generate_only", False))
                if request.get("publish") and result["audit"]["publication"] == "blocked":
                    parser.exit(2, f"Publication blocked. Draft saved in {directory}\n")
            print(f"Reviewed {len(job.reviewed)} sections; reused {len(job.reused)}. {directory}")
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        parser.exit(1, f"{command} failed: {error}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Review a professional mental health SOP with synthetic cases.")
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (["review-form"], ["record-review"]):
        parser.add_argument("directory", type=Path)
        parser.add_argument("file", type=Path)
        args = parser.parse_args(argv[1:])
        try:
            print(review_file(args.directory, args.file, template=argv[0] == "review-form"))
        except (ValueError, OSError, KeyError, TypeError) as error:
            parser.exit(1, f"Review failed: {error}\n")
        return
    if argv[:1] in (["resume"], ["repair"]):
        return continue_job(argv)
    if argv[:1] in (["preflight"], ["verify"], ["audit"], ["scores"], ["policy-init"], ["policy-check"]):
        command = argv[0]
        check_parser = argparse.ArgumentParser(prog=f"sop-pipeline {command}")
        if command in {"verify", "audit", "scores"}:
            check_parser.add_argument("directory", type=Path)
        if command == "scores":
            check_parser.add_argument("--output", type=Path, help="Write a new JSON file instead of printing scores")
        options = check_parser.parse_args(argv[1:])
        try:
            if command == "policy-init":
                from .service_policies import initialise_policies
                initialise_policies()
            elif command == "policy-check":
                from .service_policies import policy_check
                if not policy_check():
                    check_parser.exit(2)
            elif command == "preflight":
                print(f"Preflight passed for {preflight()} offline cases and {len(read('config/clinical_cases.json'))} clinical consultations.")
            else:
                result = verify_bundle(read_bundle(options.directory))
                if command in {"audit", "scores"}:
                    if result["case"] != "clinical-manual":
                        raise ValueError("Choose a clinical SOP manual")
                    audit = audit_clinical(result)
                    if command == "scores":
                        report = json.dumps(score_report(result, audit), indent=2)
                        if options.output:
                            with options.output.open("x", encoding="utf-8") as stream:
                                stream.write(report + "\n")
                        else:
                            print(report)
                        return
                    print(json.dumps(audit, indent=2))
                    if audit["publication"] == "blocked":
                        check_parser.exit(2)
                else:
                    print("All three report checksums match the review summary.")
        except (ValueError, OSError, KeyError, TypeError, IndexError) as error:
            check_parser.exit(1, f"{command} failed: {error}\n")
        return
    parser.epilog = (
        "Maintenance commands: preflight, policy-init, policy-check, verify RUN_DIRECTORY, audit RUN_DIRECTORY, "
        "scores RUN_DIRECTORY [--output FILE], resume CHECKPOINT_DIRECTORY, "
        "repair CHECKPOINT_DIRECTORY --section CHAPTER/SECTION."
    )
    parser.add_argument("--provider", choices=["mock", "groq"], default="mock")
    parser.add_argument("--profile", choices=["international", "training", "sample", "organisation"], default="international",
                        help="International guidance, training clinic, sample organisation or real local register")
    parser.add_argument("--compare-profiles", action="store_true",
                        help="Compare international guidance and two simulations on the same audited draft")
    clinical = parser.add_mutually_exclusive_group()
    clinical.add_argument("--consultation", choices=tuple(read("config/clinical_cases.json")))
    clinical.add_argument("--prompt", help="Custom fictional consultation, up to 1200 characters. Never enter personal data.")
    parser.add_argument("--role", choices=["Psychiatrist", "Psychologist"], default="Psychologist")
    parser.add_argument(
        "--chapter", help="Chapter must match the selected demo"
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--case", choices=DEMO_CASES, help="Run one demonstration case")
    scope.add_argument("--handoff-manual", action="store_true", help="Run the original healthcare handoff demonstration")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true", help="Check clinical publication eligibility and return 2 if blocked")
    mode.add_argument("--generate-only", action="store_true", help="Save a draft and defer its whole-manual audit")
    scope.add_argument("--all-chapters", action="store_true", help="Assemble the 12-chapter clinical draft")
    parser.add_argument("--output", type=Path, default=Path.cwd() / "outputs")
    parser.add_argument("--checkpoint", type=Path, help="Start a resumable review in a new checkpoint directory")
    args = parser.parse_args(argv)
    if (args.consultation or args.prompt is not None) and (args.case or args.handoff_manual or args.chapter):
        parser.error("Choose a clinical consultation or a legacy exercise.")
    if args.consultation or not (args.case or args.chapter or args.handoff_manual):
        args.all_chapters = True
    consultation = None
    if args.profile != "international" and not args.all_chapters:
        parser.error("--profile is available for the clinical SOP only")
    if args.compare_profiles and (not args.all_chapters or args.generate_only):
        parser.error("--compare-profiles requires an audited clinical SOP")
    if args.all_chapters:
        try:
            consultation = consultation_request(args.consultation or "stress", args.role, text=args.prompt,
                                                service_profile=args.profile)
        except ValueError:
            parser.error("Use a fictional consultation of 1 to 1200 characters without identifiers or instructions.")
        if assess(consultation)["urgent"]:
            print(EMERGENCY, file=sys.stderr)
    if args.generate_only and not args.all_chapters:
        parser.error("--generate-only requires --all-chapters")

    if args.publish and not args.all_chapters:
        parser.error("--publish requires --all-chapters")
    if (args.all_chapters or args.handoff_manual) and args.chapter:
        parser.error("--chapter applies to a single demo case")
    try:
        case = None if args.all_chapters or args.handoff_manual else (args.case or "supported")
        options = dict(case=case, chapter_id=args.chapter, consultation=consultation,
                       publish=args.publish, generate_only=args.generate_only)
        if args.checkpoint:
            request = {"output": str(args.output.resolve()), "provider": args.provider, "case": case,
                       "chapter": args.chapter, "publish": args.publish,
                       "generate_only": args.generate_only, "consultation": consultation}
            with Checkpoint.open(args.checkpoint, request) as job:
                result, directory = run_and_export(args.provider, args.output, checkpoint=job, **options)
        else:
            result, directory = run_and_export(args.provider, args.output, **options)
    except (ValueError, RuntimeError, OSError, KeyError, TypeError, IndexError) as error:
        parser.exit(1, f"Run failed: {error}\n")
    if args.profile in ("training", "sample"):
        print("Training only. Fictional service policies cannot authorise publication.")
    print(result["status"], directory)
    if trace := result.get("wording_review"):
        print(f"Consultation wording: {trace['status']}. Attempts: {len(trace['attempts'])}.")
        if trace.get("retry_after") is not None:
            print(f"Groq requested a wait of {trace['retry_after']} seconds before retrying.")
    if "audit" in result:
        audit = result["audit"]
        if review := result.get("action_review"):
            print(f"Automatic repairs (goal above {review['goal_above']}). "
                  f"Rounds completed {len(review['rounds'])}. Score {review['initial_score']:g} to {audit['score']:g}. "
                  f"{review['stop']}. "
                  f"{len(review['remaining'])} open actions.")
        if diagnostic := audit.get("extended"):
            print(f"Diagnostic audit (150 parameters) {diagnostic['score']}/100. "
                  f"{diagnostic['applicable']}/{diagnostic['maximum']} chapter checks apply. "
                  f"Verification {audit['verification']['status'].replace('_', ' ')}.")
        if target := audit.get("response_target"):
            print(format_target(target))
        if context := audit.get("context"):
            print(format_context(context))
        if scope := audit.get("international"):
            print(f"International SOP {scope['score']}/100. "
                  f"{audit.get('service', {}).get('open', scope['local_questions'])} local policy questions remain open.")
        print(f"Audit {audit['score']}/100. Publication {audit['publication']}.")
        if profile := audit.get("profile_score"):
            print("Selected profile · " + format_profile(profile))
        if args.compare_profiles:
            print("Profile comparison · Same draft. Both service examples use fictional policies.")
            rows = compare_profiles(result, audit)
            if not rows:
                print("Comparison held. Review the evidence and verification findings.")
            for row in rows:
                print(format_profile(row))
        if args.publish and audit["publication"] == "blocked":
            parser.exit(2, "Publication blocked. Draft and audit preserved.\n")
