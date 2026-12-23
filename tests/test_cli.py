"""Verify the complete report bundle for every offline demo."""

import json
import hashlib
import re
from urllib.parse import unquote

import pytest

from sop_pipeline.checks import evaluate
from sop_pipeline.cli import main
from sop_pipeline.workflow import DEMO_CASES, read


CASES = read("evaluation/cases.json")


@pytest.mark.parametrize("flag", ["--campus", "--training-policy"])
def test_removed_manual_flags_do_not_start_a_clinical_run(tmp_path, flag):
    with pytest.raises(SystemExit) as error:
        main([flag, "--all-chapters", "--output", str(tmp_path)])
    assert error.value.code == 2
    assert not list(tmp_path.iterdir())


def test_preflight_and_modified_report(tmp_path, capsys):
    main(["preflight"])
    assert "7 offline cases" in capsys.readouterr().out
    main(["--case", "full_handoff", "--output", str(tmp_path)])
    directory, = (path for path in tmp_path.iterdir() if path.is_dir())
    main(["verify", str(directory)])
    (directory / "sop_manual.md").write_text("edited", encoding="utf-8")
    with pytest.raises(SystemExit) as failure:
        main(["verify", str(directory)])
    assert failure.value.code == 1
    assert "Checksum mismatch for sop_manual.md" in capsys.readouterr().err


def test_evaluation_covers_every_cli_demo():
    assert sorted(case["case"] for case in CASES) == sorted(DEMO_CASES)


@pytest.mark.parametrize("cases", [CASES[:-1], CASES[:-1] + [CASES[0]]], ids=["missing", "duplicate"])
def test_evaluator_rejects_incomplete_coverage(monkeypatch, capsys, cases):
    from evaluation.run import main as evaluate_demos
    from sop_pipeline import checks

    monkeypatch.setattr(checks, "read", lambda path: cases)
    assert evaluate_demos() == 1
    assert "every bundled demo exactly once" in capsys.readouterr().out


def test_full_manual_contains_reviewed_actions_and_associated_references(tmp_path):
    main(["--handoff-manual", "--output", str(tmp_path)])
    directory, = (path for path in tmp_path.iterdir() if path.is_dir())
    main(["verify", str(directory)])
    manual = (directory / "sop_manual.md").read_text(encoding="utf-8")
    references = (directory / "references.md").read_text(encoding="utf-8")
    summary = json.loads((directory / "review_summary.json").read_text(encoding="utf-8"))

    assert summary["status"] == "supported"
    assert [chapter["chapter_id"] for chapter in summary["chapters"]] == ["handoff", "confidentiality"]
    for chapter in summary["chapters"]:
        assert chapter["chapter"]["title"] in manual
        for section in chapter["sections"].values():
            passage = section["passage"]
            assert passage["procedure"]["role"] in manual
            assert passage["procedure"]["action"] in manual
            assert f"references.md#passage-{passage['id']}" in manual
            assert passage["locator"] in references


@pytest.mark.parametrize("case", CASES, ids=[case["case"] for case in CASES])
def test_mock_cli_publishes_a_consistent_report_bundle(case, tmp_path, capsys):
    output = tmp_path / "reports with spaces"
    main(["--provider", "mock", "--case", case["case"], "--output", str(output)])

    directory, = (path for path in output.iterdir() if path.is_dir())
    assert directory.name.startswith(case["case"] + "-")
    assert {path.name for path in directory.iterdir()} == {
        "sop_manual.md",
        "references.md",
        "evidence_report.md",
        "review_summary.json",
    }

    summary = json.loads((directory / "review_summary.json").read_text(encoding="utf-8"))
    assert summary["case"] == case["case"]
    assert summary["provider"] == "mock"
    assert summary["run_id"] == directory.name
    assert summary["document_state"] == "draft"
    assert set(summary["report_sha256"]) == {"sop_manual.md", "references.md", "evidence_report.md"}
    for name, digest in summary["report_sha256"].items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest
    assert evaluate(case, summary) == []
    assert capsys.readouterr().out.strip() == f"{case['expected_status']} {directory}"

    manual = (directory / "sop_manual.md").read_text(encoding="utf-8")
    evidence = (directory / "evidence_report.md").read_text(encoding="utf-8")
    references = (directory / "references.md").read_text(encoding="utf-8")
    accepted_anchors = set()
    for title, section in summary["sections"].items():
        assert f"## {title}\n\n{section['question']}" in manual
        assert f"## {title}\n\n{section['question']}" in evidence
        passage = section["passage"]
        if passage:
            assert passage["excerpt"] in manual
            assert passage["procedure"]["action"] in manual
            accepted_anchors.add(f"passage-{passage['id']}")

    manual_links = re.findall(r"\(references\.md#([^\)]+)\)", manual)
    assert {unquote(link) for link in manual_links} == accepted_anchors
    assert set(re.findall(r'<a name="([^"]+)"', references)) == accepted_anchors
    assert manual.count("Unresolved. Supporting evidence is required.") == len(summary["unresolved_claims"])
