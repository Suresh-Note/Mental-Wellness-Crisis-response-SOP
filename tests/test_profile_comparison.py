"""Profile grades must follow the chosen evidence, including after a failed replay."""

from copy import deepcopy
import json

import pytest

from sop_pipeline import cli, service_policies
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical, profile_score
from sop_pipeline.export import render_manual, render_references
from sop_pipeline.profile_comparison import compare_profiles
from sop_pipeline.providers.mock import MockProvider
from test_groq_clinical import SimulatedGroq


def run(profile="international", provider=None):
    return build_clinical(provider or MockProvider({}), consultation_request(service_profile=profile))


@pytest.mark.parametrize("live_contract", [False, True])
def test_comparison_matches_independent_runs_without_more_provider_calls(live_contract, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    provider = SimulatedGroq() if live_contract else None
    base = run(provider=provider)
    original = deepcopy(base)
    before = deepcopy(provider.calls) if provider else None
    rows = compare_profiles(base, base["audit"])
    assert [r["profile"] for r in rows] == ["international", "training", "sample"]
    assert [r["simulated"] for r in rows] == [False, True, True]
    assert base == original and base["audit"]["score"] < 91
    if provider:
        assert before == provider.calls
    for row in rows:
        assert row["target_met"] and row["score"] > row["goal_above"] == 91
        assert row["matched"] == row["total"] == 15
        report = run(row["profile"], SimulatedGroq() if live_contract else None)
        assert row == report["audit"]["profile_score"]
        assert report["audit"]["publication"] == "blocked"
        if row["simulated"]:
            assert report["audit"]["verification"]["mandatory_passed"]
            assert report["action_review"]["initial_score"] < row["score"]
    assert "Harbour Practice" in render_manual(report)
    assert "SAMPLE-POL-01-CLAUSE" in render_references(report)


@pytest.mark.parametrize("fault", ["missing", "changed", "invalid"])
def test_sample_failure_cannot_borrow_training_score(monkeypatch, fault):
    result = run("training")
    load = service_policies.load_policy_files
    rows, pins = load("sample")
    if fault == "missing":
        rows.pop()
    elif fault == "changed":
        rows[0]["approval"] += " changed"
    else:
        pins["organisation"] = None
    monkeypatch.setattr(service_policies, "load_policy_files",
                        lambda key: (rows, pins) if key == "sample" else load(key))
    international, training, sample = compare_profiles(result, result["audit"])
    assert training["target_met"] and international["target_met"] and not sample["target_met"]
    if fault == "invalid":
        assert sample["score"] is None
    else:
        assert sample["matched"] == 14
        assert sample == run("sample")["audit"]["profile_score"]


def test_local_sample_checksums_apply_only_to_simulation(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    service_policies.initialise_policies()
    folder = tmp_path / "policies"
    before = (folder / "register.json").read_bytes()
    path = folder / "approvals.json"
    local = {"profile": "sample", "organisation": "MindCare Mental Wellness (Demo)",
             "jurisdiction": "India", "approved": {}}
    path.write_text(json.dumps(local))
    rows, _ = service_policies.load_policy_files("sample")
    local["approved"] = {r["topic"]: service_policies.digest(r) for r in rows}
    path.write_text(json.dumps(local))
    sample = run("sample")
    assert sample["audit"]["profile_score"]["matched"] == 15
    assert sample["audit"]["publication"] == "blocked"
    assert local["organisation"] in render_manual(sample)
    assert not service_policies.policy_check()
    assert "15 of 15 sample clauses matched" in capsys.readouterr().out
    assert service_policies.organisation_status() == {"state": "loaded", "total": 15, "drafts": 15, "verified": 0}
    assert run("organisation")["audit"]["service"]["open"] == 15
    local["approved"].pop(rows[0]["topic"])
    path.write_text(json.dumps(local))
    assert run("sample")["audit"]["profile_score"]["matched"] == 14
    assert (folder / "register.json").read_bytes() == before


def test_sample_cannot_be_promoted_or_modify_local_register(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rows, pins = service_policies.load_policy_files("sample")
    folder = tmp_path / "policies"
    folder.mkdir()
    (folder / "register.json").write_text(json.dumps(rows))
    (folder / "approvals.json").write_text(json.dumps(pins))
    original = {path: path.read_bytes() for path in folder.iterdir()}
    report = run("organisation")
    audit = report["audit"]
    assert audit["service"]["open"] == 15 and not audit["profile_score"]["target_met"]
    assert audit["publication"] == "blocked" and audit["profile_score"]["score"] < 91
    assert compare_profiles(report, audit)[2]["target_met"]
    assert {path: path.read_bytes() for path in folder.iterdir()} == original
    assert audit == audit_clinical(report)


def test_profile_threshold_does_not_override_failed_checks():
    result = run("sample")
    audit = result["audit"]
    audit["score"] = 91
    assert not profile_score(audit, "sample")["target_met"]
    audit["score"] = 100
    audit["mandatory_failures"].append("Missing evidence")
    assert not profile_score(audit, "sample")["target_met"]
    del result["international_guidance"]["CH-10/Follow-up ownership"]
    revised = audit_clinical(result)
    assert not revised["profile_score"]["target_met"]
    assert not profile_score(revised, "international")["target_met"]
    assert revised["publication"] == "blocked"


def test_cli_profile_comparison_preserves_publication_gate(tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        cli.main(["--profile", "sample", "--compare-profiles", "--publish", "--output", str(tmp_path)])
    assert error.value.code == 2
    output = capsys.readouterr().out
    assert "Sample organisation" in output and "Training clinic" in output and "International SOP" in output
    assert "Publication blocked" in output and "fictional policies" in output
