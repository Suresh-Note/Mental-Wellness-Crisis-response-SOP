"""Run the same three synthetic reviews with Mock and live Groq."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from time import perf_counter

from sop_pipeline.college_crisis import CASES_DIR, run_drill
from sop_pipeline.cli import run_and_export
from sop_pipeline.export import verify_reports


CASES = ("supported", "privacy_request", "retry_recovery")


def run_case(case, provider, output):
    if case == "privacy_request":
        return run_drill(CASES_DIR / "test_cases/privacy_request.json", output, provider)
    _, directory = run_and_export(provider, output, case=case)
    return directory


def compare(output, report):
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    lines = [
        "# Mock and Groq review comparison", "",
        f"Run started {started_at}. One observation per provider and case.",
        "Elapsed wall time includes provider setup, review, retries and export. "
        "The timer stops before checksum verification. Retries count workflow retries across sections.",
        "",
        "| Case | Provider / model | Outcome | Accepted citations | Open items | Retries | Seconds |",
        "| --- | --- | --- | --- | --- | ---: | ---: |",
    ]
    errors = []
    for case in CASES:
        for provider in ("mock", "groq"):
            start = perf_counter()
            try:
                directory = run_case(case, provider, output)
                elapsed = perf_counter() - start
                verify_reports(directory)
                summary = json.loads((directory / "review_summary.json").read_bytes())
            except (OSError, ValueError, RuntimeError) as error:
                elapsed = perf_counter() - start
                lines.append(f"| {case} | {provider} | Failed | — | — | — | {elapsed:.3f} |")
                errors.append(f"- {case}, {provider}: {error}")
                continue
            citations = [
                section["passage"]["id"] for section in summary["sections"].values()
                if section["status"] == "supported" and section["passage"]
            ]
            label = "Mock" if provider == "mock" else f"Groq / {summary['model']}"
            trace = Path(os.path.relpath(directory / "evidence_report.md", report.parent)).as_posix()
            lines.append(
                f"| [{case}](<{trace}>) | {label} | {summary['status']} | "
                f"{', '.join(citations) or 'None'} | {'<br>'.join(summary['unresolved_claims']) or 'None'} | "
                f"{summary['retry_count']} | {elapsed:.3f} |"
            )
    lines.extend([
        "", "The supported case asks whether discharge planning applies. The retry case asks the same "
        "question and supplies both providers with an initial search that retrieves a neighbouring provision.",
        "", "In the privacy case, the workflow keeps the hostel-log access decision open because "
        "the demo has no approved college policy passage. Only the general privacy section goes to the reviewer.",
    ])
    if errors:
        lines.extend(["", "## Incomplete runs", "", *errors])
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return not errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("outputs"))
    parser.add_argument("--report", type=Path, default=Path("evaluation/provider_comparison.md"))
    args = parser.parse_args()
    complete = compare(args.output, args.report)
    print(args.report)
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
