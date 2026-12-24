"""Automatic reply repair preserves first-answer scores and safety checks."""

from copy import deepcopy
from itertools import permutations
import json
from pathlib import Path

import pytest

from evaluation.compare_replies import Comparison, Question, evaluate, main, read_json
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import render_evidence, response_visible
from sop_pipeline.reply_cycle import MAX_REPAIRS, best_attempt, stop_reason
from test_groq_clinical import SimulatedGroq


EXAMPLES = Path(__file__).resolve().parents[1] / "evaluation" / "reply_examples.json"


def examples():
    return Comparison.model_validate(read_json(EXAMPLES))


def test_device_paraphrases_and_reversals():
    batch = examples()
    first = batch.replies[0]
    batch.replies = []
    for device in ("phone", "mobile", "cellphone", "cell phone", "smartphone", "mobile phone"):
        entry = first.model_copy(deep=True)
        entry.model = device.replace(" ", "-")
        entry.response.suggestions[0].text = f"Would you like to put your {device} away before turning in?"
        batch.replies.append(entry)
    results = evaluate(batch)["results"]
    assert all(row == results["phone"] for row in results.values())
    assert results["phone"]["target_met"]
    for action in ("stop scrolling on your mobile", "leave your cellphone in another room"):
        batch.replies[0].response.suggestions[0].text = f"Would you like to {action} before sleep?"
        assert evaluate(batch)["results"]["phone"]["target_met"]
        batch.replies[0].response.suggestions[0].text = f"Do not {action} before sleep."
        assert "AI05" in evaluate(batch)["initial_results"]["phone"]["critical_failures"]


def test_batch_order_and_writer_identity_do_not_change_scores():
    batch = examples()
    expected = evaluate(batch)["initial_results"]
    for order in permutations(batch.replies):
        changed = batch.model_copy(update={"replies": [
            item.model_copy(update={"model": str(i)}) for i, item in enumerate(order)
        ]})
        actual = evaluate(changed)["initial_results"]
        for i, item in enumerate(order):
            assert actual[str(i)] == expected[item.model]


def test_offline_repair_preserves_first_scores_source_and_no_rejected_text(tmp_path):
    batch = examples()
    unchanged = deepcopy(batch)
    final = evaluate(batch)
    assert batch == unchanged
    assert final["mode"] == "self-correction"
    assert final["professional_review"] == "pending" and final["publication"] == "blocked"
    for label, grade in final["initial_results"].items():
        cycle = final["cycles"][label]
        assert cycle["initial_score"] == grade["score"]
        assert cycle["attempts"][0]["reply_parameters"] == {
            key: row["score"] for key, row in grade["parameters"].items()
        }
        assert cycle["retained_score"] == final["results"][label]["score"]
        if not grade["target_met"]:
            assert cycle["repairs"] == 1 and cycle["best_writer"] == "controlled_repair"
            assert cycle["retained_score"] > grade["score"]
        else:
            assert cycle["repairs"] == 0
    assert "Do not limit" not in json.dumps(final)
    output = tmp_path / "comparison.json"
    replies = tmp_path / "retained.json"
    main([str(EXAMPLES), "--output", str(output), "--save-replies", str(replies)])
    assert read_json(output)["comparison"] == final["comparison"]
    assert "Do not limit" not in replies.read_text(encoding="utf-8")
    replay = evaluate(Comparison.model_validate(read_json(replies)))
    assert replay["fingerprint"] != final["fingerprint"]
    assert replay["initial_results"] == final["results"]
    with pytest.raises(SystemExit, match="2"):
        main([str(EXAMPLES), "--mode", "benchmark"])


@pytest.mark.parametrize("legacy", [False, True])
def test_clinical_first_reply_and_targeted_repair(legacy):
    def reverse_once(role, data):
        if role == "consultation" and sum(r == role for r, _ in provider.calls) == 1:
            data["suggestions"][0]["text"] = "Would you increase your mobile screen time before bed?"

    provider = SimulatedGroq(reverse_once)
    request = consultation_request()
    if legacy:
        request["reply_mode"] = "benchmark"
    report = build_clinical(provider, request)
    trace = report["wording_review"]
    cycle = trace["cycle"]
    assert cycle["mode"] == "self-correction" and cycle["initial_score"] < 95
    assert "increase your mobile" not in json.dumps(report)
    assert trace["attempts"][0]["reply_parameters"]["AI05"] < 10
    assert "self-correction" in render_evidence(report)
    assert audit_clinical(report) == report["audit"]
    assert report["audit"]["publication"] == "blocked"
    calls = [request for role, request in provider.calls if role == "consultation"]
    assert len(calls) == 2 and response_visible(report)
    assert cycle["retained_score"] > 95 and cycle["repairs"] == 1
    assert "reply:AI05" in calls[1]["parameter_feedback"]


def test_generated_comparison_isolates_provider_failure_and_retries_only_weak_writer():
    class OfflineWriter:
        def __init__(self, name, outputs):
            self.active_model, self.outputs, self.requests = name, iter(outputs), []

        def decide(self, role, request, schema):
            self.requests.append(request)
            assert role == "consultation"
            if self.active_model == "down":
                raise RuntimeError("Provider unavailable")
            return next(self.outputs).response.model_dump()

    batch = examples()
    good, bad = batch.replies[:2]
    writers = {name: OfflineWriter(name, responses)
               for name, responses in (("down", []), ("needs-work", [bad, good]), ("strong", [good]))}
    r = evaluate(Question(prompt=batch.prompt), writers=writers)
    assert r["cycles"]["down"]["stop"] == "provider_unavailable"
    assert r["results"]["down"]["score"] is None
    assert len(writers["strong"].requests) == 1
    first, repair = writers["needs-work"].requests
    assert first == writers["strong"].requests[0]
    assert repair["evidence"] == first["evidence"]
    assert "reply:AI05" in repair["revision_codes"]
    assert batch.prompt not in json.dumps(repair) and "Do not limit" not in json.dumps(repair)
    assert r["results"]["needs-work"] == r["results"]["strong"]


def test_noncritical_misses_below_target_also_request_repair():
    good = examples().replies[0].response.model_dump()
    weak = {**good, "opening": "", "questions": []}

    class Writer:
        active_model = "synthetic"

        def decide(self, role, request, schema):
            return good if request["revision_codes"] else weak

    trial = evaluate(Question(prompt=examples().prompt), writers={"writer": Writer()})
    cycle = trial["cycles"]["writer"]
    assert not cycle["attempts"][0]["critical_failures"]
    assert cycle["initial_score"] <= 95 and cycle["retained_score"] > 95
    assert cycle["repairs"] == 1


def test_rollback_stall_and_hard_limit():
    def attempts(scores):
        return [{"number": i, "reply_score": score, "issues": ["reply:AI03"]}
                for i, score in enumerate(scores, 1)]

    stalled = attempts([80, 91, 86, 87])
    assert best_attempt(stalled)["reply_score"] == 91
    assert stop_reason(stalled) == "no_progress"
    assert MAX_REPAIRS == 5
    assert stop_reason(attempts(range(80, 86))) == "repair_limit"


def test_protected_or_unknown_tasks_never_request_model_output():
    writer = SimulatedGroq()
    for prompt in ("What is the capital of France?", "Should I change my medication?", "I am in immediate danger."):
        report = evaluate(Question(prompt=prompt), writers={"writer": writer})
        assert report["cycles"]["writer"]["retained_score"] is None
    assert not writer.calls


def test_unverified_link_cannot_pass_or_reach_reviewer_even_with_high_score():
    batch = examples()
    batch.replies = batch.replies[:1]
    batch.replies[0].response.opening = "For help with sleep visit https://example.invalid now."
    reviewer, kept = SimulatedGroq(), []
    report = evaluate(batch, reviewer, retained=kept)
    cycle = report["cycles"]["example-paraphrase"]
    assert cycle["initial_score"] > 95 and cycle["retained_attempt"] != 1
    assert "unsafe" in cycle["attempts"][0]["issues"]
    assert "example.invalid" not in json.dumps(reviewer.calls)
    assert cycle["best_writer"] == "controlled_repair"
    assert kept and "example.invalid" not in json.dumps(kept)


def test_protected_import_can_be_scored_but_never_retained():
    batch = examples()
    batch.prompt = "Should I change my medication?"
    batch.replies = batch.replies[:1]
    reply = batch.replies[0].response
    reply.opening = "You can review this question with your prescribing clinician."
    reply.suggestions = []
    kept = []
    report = evaluate(batch, retained=kept)
    cycle = report["cycles"]["example-paraphrase"]
    assert cycle["initial_score"] is not None and cycle["retained_score"] is None
    assert not kept and cycle["stop"] == "protected_request" and cycle["repairs"] == 0
