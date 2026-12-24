"""Command-line entry point for generating and reviewing the clinical manual."""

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
from .run_store import database_path, load_saved_run, read_bundle, verify_bundle
from .evidence_cache import EvidenceCache
from .providers.usage import Usage
from .providers.groq import GroqProvider
from .providers.hosted import GROQ_MODELS, LIVE_PROVIDERS, validate_selection
from .providers.mock import MockProvider
from .response_audit import format_target
from .progress import notify
from .workflow import ROOT, model_metadata, read


def run_and_export(provider_name, output, *, consultation, checkpoint=None, model=None,
                   publish=False, generate_only=False, llm_guides=False):
    validate_selection(provider_name, model)
    if provider_name in LIVE_PROVIDERS:
        local_env = Path.cwd() / ".env"
        provider = GroqProvider(local_env if local_env.exists() else ROOT / ".env")
        if model:
            provider.pin(model)
        provider.evidence_cache = EvidenceCache(database_path(output))
        provider.usage = Usage(checkpoint.state.get("api_usage") if checkpoint else None)
    else:
        provider = MockProvider({})

    try:
        result = build_clinical(provider, consultation, checkpoint=checkpoint, generate_only=generate_only,
                                llm_guides=llm_guides)
        result["publication_requested"] = publish
    finally:
        if hasattr(provider, "client"):
            provider.client.close()
        if checkpoint and provider_name in LIVE_PROVIDERS:
            checkpoint.state["api_usage"] = provider.usage.summary()
            checkpoint.save()
    result.update(provider=provider_name, **model_metadata(provider, result))
    if provider_name in LIVE_PROVIDERS:
        result["api_usage"] = provider.usage.summary()
        result["api_usage"]["cached_evidence"] = sum(b.get("cache_hits", 0) for b in result.get("evidence_batches", []))
    if model:
        result["selected_model"] = model
    notify("export")
    directory = checkpoint.finish(result, output) if checkpoint else export(result, output)
    return result, directory


def repair_reading_guides(directory):
    from .guide_repair import retry_guides
    result, _ = load_saved_run(directory)
    if result.get("provider") != "groq":
        raise ValueError("Select a Groq clinical draft.")
    validate_selection("groq", result.get("selected_model"))
    provider = GroqProvider(ROOT / ".env")
    try:
        if result.get("selected_model"):
            provider.pin(result["selected_model"])
        revised = retry_guides(result, provider)
        revised["guide_repair"]["usage"] = provider.usage.summary()
        usage = Usage(result.get("api_usage"))
        usage.calls.extend(provider.usage.calls)
        revised["api_usage"] = {**result.get("api_usage", {}), **usage.summary()}
    finally:
        provider.client.close()
    path = export(revised, directory.parent)
    quality = revised["audit"]["international"]["guide_quality"]
    print(f"Retained {quality['llm']} of {quality['total']} LLM guides. {quality['fallback']} fallbacks. {path}")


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
            if not request.get("consultation"):
                raise ValueError("This checkpoint belongs to a retired workflow. Start a new clinical consultation.")
            result, directory = run_and_export(
                request["provider"], output, checkpoint=job, model=request.get("model"),
                consultation=request["consultation"], llm_guides=request.get("llm_guides", False),
                publish=request.get("publish", False), generate_only=request.get("generate_only", False),
            )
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
    if argv[:1] == ["retry-guides"]:
        retry_parser = argparse.ArgumentParser(prog="sop-pipeline retry-guides")
        retry_parser.add_argument("directory", type=Path)
        try:
            return repair_reading_guides(retry_parser.parse_args(argv[1:]).directory.resolve())
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            retry_parser.exit(1, f"Guide repair failed. {error}\n")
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
                print(f"Preflight passed for {preflight()} offline clinical consultations.")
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
        "scores RUN_DIRECTORY [--output FILE], retry-guides RUN_DIRECTORY, resume CHECKPOINT_DIRECTORY, "
        "repair CHECKPOINT_DIRECTORY --section CHAPTER/SECTION."
    )
    parser.add_argument("--provider", choices=["mock", *LIVE_PROVIDERS], default="mock")
    parser.add_argument("--model", choices=GROQ_MODELS, help="Fix the Groq writer. Uncertain claims may use a different configured Groq reviewer.")
    parser.add_argument("--profile", choices=["international", "training", "sample", "organisation"], default="international",
                        help="International guidance, training clinic, sample organisation or real local register")
    parser.add_argument("--compare-profiles", action="store_true",
                        help="Compare international guidance and two simulations on the same audited draft")
    clinical = parser.add_mutually_exclusive_group()
    clinical.add_argument("--consultation", choices=tuple(read("config/clinical_cases.json")))
    clinical.add_argument("--prompt", help="Custom fictional consultation, up to 1200 characters. Never enter personal data.")
    parser.add_argument("--role", choices=["Psychiatrist", "Psychologist"], default="Psychologist")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true", help="Check clinical publication eligibility and return 2 if blocked")
    mode.add_argument("--generate-only", action="store_true", help="Save a draft and defer its whole-manual audit")
    parser.add_argument("--all-chapters", action="store_true", help="Assemble the 12-chapter clinical draft (default)")
    parser.add_argument("--output", type=Path, default=Path.cwd() / "outputs")
    parser.add_argument("--checkpoint", type=Path, help="Start a resumable review in a new checkpoint directory")
    args = parser.parse_args(argv)
    if args.compare_profiles and args.generate_only:
        parser.error("--compare-profiles requires an audited clinical SOP")
    try:
        consultation = consultation_request(args.consultation or "stress", args.role, text=args.prompt,
                                            service_profile=args.profile)
    except ValueError:
        parser.error("Use a fictional consultation of 1 to 1200 characters without identifiers or instructions.")
    if assess(consultation)["urgent"]:
        print(EMERGENCY, file=sys.stderr)
    try:
        options = dict(consultation=consultation, model=args.model,
                       publish=args.publish, generate_only=args.generate_only)
        if args.provider in LIVE_PROVIDERS and not args.generate_only:
            options["llm_guides"] = True
        if args.checkpoint:
            request = {"output": str(args.output.resolve()), "provider": args.provider,
                       "publish": args.publish, "generate_only": args.generate_only, "consultation": consultation}
            if args.model:
                request["model"] = args.model
            if options.get("llm_guides"):
                request["llm_guides"] = True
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
            print(f"The provider requested a wait of {trace['retry_after']} seconds before retrying.")
    if "audit" in result:
        audit = result["audit"]
        if "scorecard" in audit:
            quality = audit["scorecard"]["response"]
            score = quality["score"] if quality["score"] is not None else "unscored"
            print(f"Reply quality · {score} · {quality['disposition']} · {quality['pending']} pending.")
            if trace and trace.get("cycle"):
                cycle = trace["cycle"]
                print(f"First {cycle['initial_score']} · Best {cycle['best_score']} · "
                      f"{cycle['repairs']} repairs · {cycle['stop']}.")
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
