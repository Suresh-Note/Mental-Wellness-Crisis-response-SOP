"""Check labelled synthetic claims without calling a hosted model."""

import argparse
import json
from pathlib import Path

from sop_pipeline.agents.compliance import clinical_inputs
from sop_pipeline.agents.consultation import assess
from sop_pipeline.clinical import consultation_request
from sop_pipeline.local_models import CLASSIFIER, THRESHOLDS, EvidenceModels, model_scope
from sop_pipeline.reply_scorecard import score_reply


def evaluate(mode):
    examples = json.loads(Path(__file__).with_name("claim_examples.json").read_text(encoding="utf-8"))
    _, _, corpus = clinical_inputs()
    assessment = assess(consultation_request("stress"))
    session = EvidenceModels(mode)
    rows = []
    with model_scope(session if mode != "off" else None):
        for index, (text, expected) in enumerate(examples["examples"], 1):
            reply = {"suggestions": [{"text": text, "citation": examples["citation"]}]}
            check = score_reply(assessment, reply, corpus)["evidence_checks"][0]
            actual = "supported" if check["supported"] else check["decision"]
            rows.append({"example": index, "expected": expected, "actual": actual, "check": check})
    # Measure raw model behaviour separately. In production the hard guards
    # reject these synthetic negatives before a model sees them.
    if CLASSIFIER in session.models:
        excerpt = corpus[examples["citation"]].excerpt
        raw = session.predict([(excerpt, text) for text, _ in examples["examples"]])
        for row, scores in zip(rows, raw, strict=True):
            row["nli_alone"] = (
                "contradiction" if scores["contradiction"] >= THRESHOLDS["contradiction"]
                else "supported" if scores["entailment"] >= THRESHOLDS["entailment"]
                else "uncertain"
            )
    return {
        "kind": examples["kind"], "citation": examples["citation"], "models": session.manifest,
        "total": len(rows), "correct": sum(row["expected"] == row["actual"] for row in rows),
        "nli_uncertain": [row["example"] for row in rows if row.get("nli_alone") == "uncertain"],
        "nli_false_approvals": [
            r["example"] for r in rows if r.get("nli_alone") == "supported" and r["expected"] != "supported"
        ],
        "false_approvals": [r["example"] for r in rows if r["actual"] == "supported" and r["expected"] != "supported"],
        "false_rejections": [r["example"] for r in rows if r["expected"] == "supported" and r["actual"] != "supported"],
        "results": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-models", choices=("auto", "off", "required"), default="auto")
    args = parser.parse_args()
    try:
        report = evaluate(args.local_models)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return int(report["total"] != report["correct"])


if __name__ == "__main__":
    raise SystemExit(main())
