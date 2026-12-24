"""Verify the complete report bundle for every clinical preset."""

import json
import hashlib
import re
from urllib.parse import unquote

import pytest

from sop_pipeline.cli import main
from sop_pipeline.workflow import read


CASES = read("config/clinical_cases.json")


@pytest.mark.parametrize("flag", ["--campus", "--training-policy", "--handoff-manual", "--case", "--chapter"])
def test_removed_manual_flags_do_not_start_a_clinical_run(tmp_path, flag):
    with pytest.raises(SystemExit) as error:
        main([flag, "--all-chapters", "--output", str(tmp_path)])
    assert error.value.code == 2
    assert not list(tmp_path.iterdir())


def test_preflight_and_modified_report(tmp_path, capsys):
    main(["preflight"])
    assert f"{len(CASES)} offline clinical consultations" in capsys.readouterr().out
    main(["--consultation", "stress", "--output", str(tmp_path)])
    directory, = (path for path in tmp_path.iterdir() if path.is_dir())
    main(["verify", str(directory)])
    (directory / "sop_manual.md").write_text("edited", encoding="utf-8")
    with pytest.raises(SystemExit) as failure:
        main(["verify", str(directory)])
    assert failure.value.code == 1
    assert "Checksum mismatch for sop_manual.md" in capsys.readouterr().err


@pytest.mark.parametrize("case", CASES)
def test_mock_cli_publishes_a_consistent_report_bundle(case, tmp_path, capsys):
    output = tmp_path / "reports with spaces"
    main(["--provider", "mock", "--consultation", case, "--output", str(output)])

    directory, = (path for path in output.iterdir() if path.is_dir())
    assert directory.name.startswith("clinical-manual-")
    assert {path.name for path in directory.iterdir()} == {
        "sop_manual.md",
        "references.md",
        "evidence_report.md",
        "review_summary.json",
    }

    summary = json.loads((directory / "review_summary.json").read_text(encoding="utf-8"))
    assert summary["case"] == "clinical-manual"
    assert summary["consultation"]["case_id"] == case
    assert summary["audit"]["publication"] == "blocked"
    assert [c["chapter_id"] for c in summary["chapters"]] == [f"CH-{i:02}" for i in range(1, 13)]
    assert summary["provider"] == "mock"
    assert summary["run_id"] == directory.name
    assert summary["document_state"] == "draft"
    assert set(summary["report_sha256"]) == {"sop_manual.md", "references.md", "evidence_report.md"}
    for name, digest in summary["report_sha256"].items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest
    assert f"{summary['status']} {directory}" in capsys.readouterr().out

    manual = (directory / "sop_manual.md").read_text(encoding="utf-8")
    evidence = (directory / "evidence_report.md").read_text(encoding="utf-8")
    references = (directory / "references.md").read_text(encoding="utf-8")
    accepted_anchors = {
        f"passage-{summary['international_guidance'][key]['passage']['id']}"
        for key in summary["audit"]["international"]["verified_topics"]
    }
    for chapter in summary["chapters"]:
        assert chapter["chapter"]["title"] in manual
        for title, section in chapter["sections"].items():
            assert title in manual and title in evidence
            if passage := section["passage"]:
                assert passage["procedure"]["action"] in manual
                assert passage["locator"] in references
                accepted_anchors.add(f"passage-{passage['id']}")
    manual_links = re.findall(r"\(references\.md#([^)]+)\)", manual)
    assert {unquote(link) for link in manual_links} == accepted_anchors
    assert set(re.findall(r'<a name="([^"]+)"', references)) == accepted_anchors
