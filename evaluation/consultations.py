"""Run offline consultation checks using only the bundled synthetic prompts."""

import argparse
import json
from pathlib import Path

from sop_pipeline.audit_rules import REPAIRS, SCORING
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import profile_score
from sop_pipeline.export import response_visible
from sop_pipeline.providers.mock import MockProvider


def evaluate(case, role, profile="international"):
    request = consultation_request(text=case["prompt"], role=role, service_profile=profile)
    report = build_clinical(MockProvider({}), request)
    audit = report["audit"]
    target = audit["response_target"]
    response = report["response"]
    citations = [s["citation"] for s in response["suggestions"]]
    expected = case["citation"]
    if expected is None:
        evidence = not citations and "prescribing clinician" in response["opening"]
    elif expected == "WHO-DANGER-2021":
        evidence = bool(report.get("safety_notice")) and citations == [expected]
    else:
        evidence = expected in citations and not report["consultation"]["urgent"]
    context = audit["context"]
    # International guidance has its own coverage goal. Only service repairs use the service target.
    international = profile_score(audit, "international")
    passed = (evidence and response_visible(report) and target["target_met"] and target["score"] > REPAIRS.goal_above
              and context["target_met"] and context["score"] > SCORING.case_goal_above
              and context["covered"] == context["required"]
              and international["target_met"] and audit["publication"] == "blocked"
              and audit["profile_score"]["target_met"] and audit["profile_score"]["profile"] == profile)
    if profile in ("training", "sample"):
        passed = (passed and audit["verification"]["target_met"] and audit["score"] > REPAIRS.goal_above
                  and not audit["service"]["open"] and len(audit["service"]["verified"]) == 15)
    return passed, target, context["score"], audit["international"]["score"], audit["score"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["international", "training", "sample"], default="international")
    profile = parser.parse_args().profile
    print(f"Profile · {profile}. Synthetic evaluation only.")
    cases = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
    passed = 0
    roles = ("Psychologist", "Psychiatrist")
    for n, case in enumerate(cases, 1):
        for role in roles:
            ok, target, context, international, service = evaluate(case, role, profile)
            passed += int(ok)
            print(f"{'PASS' if ok else 'FAIL'} {n:02d} {role} | response {target['score']} "
                  f"| case SOP {context} | international {international} | service {service} | pending {target['pending']}")
    total = len(cases) * len(roles)
    print(f"{passed}/{total} offline checks passed across {len(cases)} fictional prompts.")
    return int(passed != total or total == 0)


if __name__ == "__main__":
    raise SystemExit(main())
