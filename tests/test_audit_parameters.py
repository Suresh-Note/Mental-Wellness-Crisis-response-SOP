"""Configuration contracts and fault injection for the clinical audit and repair loop."""

from copy import deepcopy
from hashlib import sha256
import json

import pytest

from sop_pipeline import cli
from sop_pipeline.agents.actions import improve, plan_actions
from sop_pipeline.audit_rules import CONFIG_PATH, PARAMETER_HASH, PARAMETERS, load_parameters
from sop_pipeline.clinical import assemble_clinical, build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import export, response_visible
from sop_pipeline.providers.mock import MockProvider


@pytest.fixture(scope="module")
def config():
    return json.loads(CONFIG_PATH.read_bytes())


def test_version_and_counts(config):
    assert config["version"] == "clinical-1.4"
    sizes = [len(config[f"{name}_parameters"]) for name in ("core", "extended", "response")]
    assert sizes == [84, 66, 20]


@pytest.mark.parametrize("check_id", ["E03", "E06", "E08", "E09", "E10", "E11"])
def test_source_integrity_checks_are_critical(config, check_id):
    assert config["core_parameters"][check_id]["critical"] is True
    assert PARAMETERS.core_parameters[check_id].critical


@pytest.mark.parametrize(("section", "key", "expected"), [
    ("scoring", "publication_minimum", 95),
    ("scoring", "profile_goal_above", 91),
    ("scoring", "case_goal_above", 91),
    ("self_correction", "goal_above", 95),
])
def test_targets(config, section, key, expected):
    assert config[section][key] == expected


def test_loop_is_bounded(config):
    loop = config["self_correction"]
    assert 0 < loop["max_stalls"] <= loop["max_rounds"] <= 5


def test_category_and_diagnostic_weights_total_100(config):
    for key in ("categories", "diagnostic_groups"):
        assert sum(row["weight"] for row in config["scoring"][key].values()) == 100


@pytest.mark.parametrize(("path", "value", "message"), [
    ("scoring.categories.safety.weight", 24, "total 100"),
    ("scoring.response_points.pending", 10, "unscored"),
    ("core_parameters.S01.score.max", 10, "score scale for S01"),
    ("core_parameters.S02.score.max", 4, "score scale for S02"),
    ("extended_parameters.E18.score.method", "proportional", "score scale for E18"),
    ("response_parameters.AI05.score.max", 4, "score scale for AI05"),
    ("response_parameters.AI05.score.expected", 11, "expected score for AI05"),
    ("response_parameters.AI07.score.expected", 8, "requires full points"),
    ("core_parameters.S02.score.expected", 4, "professional decision"),
    ("core_parameters.S02.human", False, "professional checks"),
    ("core_parameters.S01.chapters", [4, 4], "chapter twice"),
    ("core_parameters.S01.pass_condition", " ", "pass_condition"),
    ("extended_parameters.E18.blocks_wording", False, "must block wording"),
    ("extended_parameters.I09.chapters", "related", "all chapters"),
    ("response_parameters.AI02.human", False, "human review"),
    ("response_parameters.AI11.repair_hint", "Confirm automatically", "human review"),
    ("self_correction.repair_checks.citation", ["E99"], "repair check"),
    ("self_correction.repair_checks.review_only", ["E18"], "manual investigation"),
    ("self_correction.retryable_failures", {"local_policy_required": "Retry"}, "correctable"),
    ("self_correction.limits.wording_max_words", 10, "wording length"),
    ("self_correction.max_rounds", 0, "max_rounds"),
])
def test_reject_invalid_configuration(tmp_path, path, value, message):
    data = json.loads(CONFIG_PATH.read_bytes())
    keys = path.split(".")
    target = data
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = value
    file = tmp_path / CONFIG_PATH.name
    file.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_parameters(file)


def test_missing_and_duplicate_ids_are_detected_before_audit(tmp_path):
    file = tmp_path / CONFIG_PATH.name
    data = json.loads(CONFIG_PATH.read_bytes())
    del data["core_parameters"]["E01"]
    file.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="84 core"):
        load_parameters(file)
    file.write_text('{"core_parameters":{"S01":{},"S01":{}}}', encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate.*S01"):
        load_parameters(file)


@pytest.fixture(scope="module")
def sample():
    return build_clinical(MockProvider({}), consultation_request("stress", service_profile="sample"))


@pytest.mark.parametrize(("field","rule"), [
    ("query", "E12"), ("reason", "E20"), ("both_reasons", "E20"), ("follow_up", "H11"),
])
def test_reject_unrelated_trace_even_with_unchanged_passage(sample, field, rule):
    result = deepcopy(sample)
    title = "Service scope" if field == "follow_up" else "Role boundaries"
    section = result["chapters"][0]["sections"][title]
    last = section["attempts"][-1]
    unrelated = "Check the stationery catalogue."
    if field == "follow_up":
        section[field] = [unrelated]
    elif field == "both_reasons":
        last["reason"] = last["review"]["reason"] = unrelated
    else:
        last[field] = unrelated
    result["audit"] = audit_clinical(result)
    audit = result["audit"]
    assert audit["score"] < sample["audit"]["score"]
    assert audit["mandatory_failures"] and audit["publication"] == "blocked"
    failed = {r["id"] for r in audit["extended"]["details"]
              if r["chapter"] == "CH-01" and r["points"] is not None and r["points"] < 4}
    assert {"E08", rule} <= failed
    tasks = [t for t in plan_actions(result) if t["chapter"] == "CH-01" and t["section"] == title]
    assert tasks and all(not t["retry"] for t in tasks)


def test_explainable_checks_and_registered_reviewers(sample):
    audit = sample["audit"]
    catalog = audit["extended"]["catalog"]
    assert sample["audit_parameters_sha256"] == PARAMETER_HASH
    assert sample["audit_parameters_file_sha256"] == sha256(CONFIG_PATH.read_bytes()).hexdigest()
    assert sample["audit_parameters_file_sha256"] != PARAMETER_HASH
    assert set(catalog) == PARAMETERS.core_parameters.keys() | PARAMETERS.extended_parameters.keys()
    assert len(catalog) == 150 and len(audit["response_checks"]) == 20
    for rule in [*catalog.values(), *audit["response_checks"]]:
        assert rule["pass_condition"] and rule["action"] and rule["owner"]
    assert len(audit["service"]["verified"]) == 15
    reviews = [row for row in audit["extended"]["details"] if row["id"] == "E18"]
    assert len(reviews) == 12 and all(row["points"] == 4 for row in reviews)
    assert audit["publication"] == "blocked"


def test_pending_response_checks_are_unscored(sample):
    pending = [row for row in sample["audit"]["response_checks"] if row["status"] == "pending"]
    assert pending and all(row["points"] is None for row in pending)


def test_parameter_scores_cover_register_without_counting_pending_or_inapplicable(sample, config):
    scores = sample["audit"]["parameter_scores"]
    assert scores["audit_parameters_sha256"] == PARAMETER_HASH
    assert scores["response_source"] == "controlled"
    assert scores["llm_score_out_of_10"] is None
    for group in ("core_parameters", "extended_parameters", "response_parameters"):
        assert scores[group].keys() == config[group].keys()
        for code, row in scores[group].items():
            assert row["max_score"] == config[group][code]["score"]["max"]
            assert row["expected_score"] == config[group][code]["score"]["expected"]
            assert row["actual_score"] == row["score"]
            if row["status"] in {"pending", "not_applicable"}:
                assert row["score"] is None
                assert row["gap"] is None
            else:
                assert 0 <= row["score"] <= row["max_score"]
                assert row["gap"] == round(max(row["expected_score"] - row["score"], 0), 2)
    assert scores["extended_parameters"]["U06"]["status"] == "not_applicable"
    assert scores["core_parameters"]["S02"]["status"] == "pending"
    assert scores["response_parameters"]["AI02"]["score"] is None


def test_sop_changes_explain_improvement_and_use_only_retained_scores(sample):
    first = sample["action_review"]["rounds"][0]
    assert first["retained"] and first["parameter_changes"]
    for change in first["parameter_changes"]:
        assert change["reason"] and change["corrective_action"]
        assert change["gap_before"] == change["expected_score"] - change["before"]
        assert change["gap_after"] == change["expected_score"] - change["after"]
    scores = sample["audit"]["parameter_scores"]["core_parameters"]
    assert scores["A10"]["initial_score"] < scores["A10"]["re_evaluated_score"] == 4
    assert scores["A10"]["gap"] == 0
    assert sample["audit"]["publication"] == "blocked"


def test_scores_command_recomputes_from_verified_files_and_preserves_original(sample, tmp_path, capsys):
    directory = export(dict(sample, provider="mock"), tmp_path)
    path = directory / "review_summary.json"
    summary = json.loads(path.read_bytes())
    assert summary["audit"]["parameter_scores"] == sample["audit"]["parameter_scores"]
    summary["audit"]["parameter_scores"]["response_parameters"]["AI05"]["score"] = 99
    path.write_text(json.dumps(summary), encoding="utf-8")
    original = path.read_bytes()
    target = tmp_path / "scores.json"
    args = ["scores", str(directory), "--output", str(target)]
    cli.main(args)
    report = json.loads(target.read_bytes())
    assert report["response_parameters"]["AI05"]["score"] == 10
    assert report["publication"] == "blocked"
    assert summary["consultation"]["text"] not in target.read_text(encoding="utf-8")
    assert path.read_bytes() == original
    with pytest.raises(SystemExit):
        cli.main(args)
    assert json.loads(target.read_bytes()) == report
    (directory / "sop_manual.md").write_text("changed", encoding="utf-8")
    with pytest.raises(SystemExit):
        cli.main(["scores", str(directory)])
    assert "Checksum mismatch" in capsys.readouterr().err


@pytest.mark.parametrize(("field", "invalid"), [
    ("reviewed_by", "agent"), ("section", "Other section"), ("policy", "Other decision"),
])
def test_attribution_requires_exact_policy_record(sample, field, invalid):
    draft = deepcopy(sample)
    attempt = draft["chapters"][6]["sections"]["On-call cover"]["attempts"][-1]
    attempt[field] = invalid
    draft["audit"] = audit_clinical(draft)
    assert "CH-07/E18" in draft["audit"]["verification"]["integrity_failures"]
    grade = draft["audit"]["parameter_scores"]["extended_parameters"]["E18"]
    assert grade["by_chapter"]["CH-07"] == 0
    assert grade["score"] == 3.67 and grade["status"] == "partial"
    assert grade["gap"] == 0.33 and grade["chapter_gaps"] == {"CH-07": 4}
    assert not response_visible(draft)
    task, = [t for t in plan_actions(draft) if t["section"] == "On-call cover"]
    assert task["checks"] == ["E18"] and not task["retry"]
    assert task["owner"] == PARAMETERS.extended_parameters["E18"].owner


def test_search_leak_in_unrelated_chapter_holds_response(sample):
    draft = deepcopy(sample)
    assert "CH-01" not in draft["consultation"]["related"]
    attempt = draft["chapters"][0]["sections"]["Role boundaries"]["attempts"][-1]
    attempt["query"] = "Search " + " ,  ".join(draft["consultation"]["text"].upper().split())
    draft["audit"] = audit_clinical(draft)
    assert "CH-01/I09" in draft["audit"]["verification"]["integrity_failures"]
    assert not draft["audit"]["response_target"]["target_met"]
    assert not response_visible(draft)
    task, = [t for t in plan_actions(draft) if t["checks"] == ["I09"]]
    assert task["section"] == "Role boundaries" and not task["retry"]
    assert draft["consultation"]["text"] not in json.dumps(task)


def test_changed_register_requires_new_review(sample, monkeypatch):
    monkeypatch.setattr("sop_pipeline.clinical_audit.PARAMETER_HASH", "a" * 64)
    review = {"fingerprint": sample["audit"]["fingerprint"]}
    updated = audit_clinical(dict(sample, professional_review=review))
    assert updated["approval"] == "stale"
    assert any("Audit parameters have changed" in message for message in updated["mandatory_failures"])


def test_gain_in_total_cannot_mask_lost_checks():
    result = build_clinical(MockProvider({}), consultation_request())
    steps = result["audit"]["verified_steps"]
    for chapter in result["chapters"]:
        chapter.pop("linked_step", None)
    result["audit"] = audit_clinical(result)

    def weaker(chapters):
        candidate = assemble_clinical(result["consultation"], chapters)
        audit = candidate["audit"]
        check = next(row for row in audit["extended"]["details"]
                     if row["chapter"] == "CH-03" and row["id"] == "E18")
        check["points"] = 0
        reply = next(row for row in audit["response_checks"] if row["id"] == "AI05")
        reply.update(status="fail", points=1)
        return candidate

    retained = improve(result, None, weaker, available_links=lambda _: steps)
    attempt, = retained["action_review"]["rounds"]
    assert attempt["after"] > attempt["before"] and attempt["verified"]
    assert attempt["regressed"] == ["CH-03/E18", "response/AI05"]
    assert not attempt["retained"] and not attempt["resolved"]
    assert not retained["audit"]["verified_steps"]
