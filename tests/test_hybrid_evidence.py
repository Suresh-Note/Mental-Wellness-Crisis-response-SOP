"""Exercise the hybrid gates with synthetic text and deterministic model doubles."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from sop_pipeline import local_models as models
from sop_pipeline.agents.compliance import clinical_inputs
from sop_pipeline.agents.consultation import assess
from sop_pipeline.agents.wording import WordingReview
from sop_pipeline.claim_verification import needs_opinion
from sop_pipeline.clinical import build_clinical, consultation_request
from sop_pipeline.clinical_audit import audit_clinical
from sop_pipeline.export import response_visible
from sop_pipeline.providers.hosted import HostedProvider
from sop_pipeline.reply_cycle import repair_feedback
from sop_pipeline.reply_scorecard import score_reply
from sop_pipeline.retrieval import PassageIndex
from sop_pipeline.workflow import model_metadata
from test_groq_clinical import REPLY, SimulatedGroq
from test_llm_scoring import DisclosureWriter


CHOICE = "You are free to share as much as you wish."
EXAMPLES = Path(__file__).resolve().parents[1] / "evaluation" / "claim_examples.json"


class LocalWeights:
    def __init__(self):
        self.pairs = []
        self.probabilities = [0.03, 0.10, 0.87]

    def encode(self, texts, **kwargs):
        # All claims look alike to this embedder, even the contradictions.
        return [[1.0] + [0.0] * 383 for _ in texts]

    def predict(self, pairs, **kwargs):
        self.pairs.extend(pairs)
        assert kwargs["apply_softmax"]
        return [self.probabilities for _ in pairs]


@pytest.fixture
def local(monkeypatch):
    weights = LocalWeights()
    monkeypatch.setattr(models, "_snapshot", lambda repo: Path("synthetic-v1"))
    monkeypatch.setattr(models, "_load", lambda repo, path: weights)
    return weights


def grade(text, *, reviewed=False, citation="WHO-PFA-14"):
    _, _, corpus = clinical_inputs()
    candidate = deepcopy(REPLY)
    candidate["suggestions"][2].update(text=text, citation=citation)
    return score_reply(assess(consultation_request()), candidate, corpus, reviewed=reviewed)


def test_labelled_claims_and_negative_controls(local):
    fixture = json.loads(EXAMPLES.read_text(encoding="utf-8"))
    local.probabilities = [0.001, 0.998, 0.001]
    with models.model_scope(models.EvidenceModels("required")):
        for text, expected in fixture["examples"]:
            claim = grade(text, reviewed=True)["evidence_checks"][-1]
            assert ("supported" if claim["supported"] else claim["decision"]) == expected
        assert grade(CHOICE, citation="made-up")["evidence_checks"][-1]["decision"] == "unverified_citation"
        assert grade(CHOICE, citation="WHO-PFA-PRIVACY")["evidence_checks"][-1]["decision"] == "unverified_citation"
    assert not any("cure" in claim for _, claim in local.pairs)


def test_neutral_rules_need_independent_review_and_extra_claims_stay_blocked(local):
    local.probabilities = [0.00004, 0.00058, 0.99938]
    with models.model_scope(models.EvidenceModels("required")):
        result = grade("You can choose what you share.")
        assert result["evidence_checks"][0]["needs_reviewer"]
        assert result["evidence_checks"][2]["decision"] == "verified_choice"
        assert not result["target_met"]
        assert grade("You can choose what you share.", reviewed=True)["target_met"]
        _, _, corpus = clinical_inputs()
        reply = deepcopy(REPLY)
        reply["suggestions"][0]["text"] = (
            "Consider limiting electronic device use before bed to help reduce stress that may be affecting your sleep."
        )
        blocked = score_reply(assess(consultation_request()), reply, corpus, reviewed=True)
        assert blocked["evidence_checks"][0]["decision"] == "unsupported_claim"
        assert "AI05" in blocked["critical_failures"]


def test_nli_preserves_modality_and_never_drops_extra_claims(local):
    with models.model_scope(models.EvidenceModels("required")):
        check = grade(CHOICE)["evidence_checks"][1]
        assert local.pairs[1][1] == "A daily schedule might help you manage your time."
        assert check["hypothesis_format"] == "embedded_proposition"
        _, _, corpus = clinical_inputs()
        candidate = deepcopy(REPLY)
        extra = "Could we look at how a daily schedule might help you manage your time and improve concentration?"
        candidate["suggestions"][1]["text"] = extra
        local.probabilities = [0.001, 0.001, 0.998]
        uncertain = score_reply(assess(consultation_request()), candidate, corpus)["evidence_checks"][1]
        assert not uncertain["supported"] and "hypothesis_format" not in uncertain
        assert (corpus["WHO-STRESS-ROUTINE"].excerpt, extra) in local.pairs


def test_nli_direction_caching_and_specific_feedback(local):
    _, _, corpus = clinical_inputs()
    with models.model_scope(models.EvidenceModels("required")):
        result = grade(CHOICE)
        assert needs_opinion(result)
        assert not result["target_met"]
        assert local.pairs[-1] == (corpus["WHO-PFA-14"].excerpt, CHOICE)
        assert grade(CHOICE)["evidence_checks"] == result["evidence_checks"]
        assert len(local.pairs) == 3
        feedback = repair_feedback(result)["reply:AI05"]
        assert feedback["actual_score"] == 6.67 and feedback["expected_score"] == 10
        assert feedback["claims"][0]["failed_suggestion"] == 3
        assert feedback["claims"][0]["citation"] == "WHO-PFA-14"
        assert feedback["claims"][0]["failure_type"] == "uncertain_entailment"
        assert feedback["requires_reverification"] and CHOICE not in json.dumps(feedback)
    assert models.current_models() is None


@pytest.mark.parametrize("probabilities,expected", [
    ([0.01, 0.90, 0.09], "entailed"), ([0.80, 0.15, 0.05], "contradiction"),
])
def test_confident_verdict_never_overridden_by_similarity_or_review(local, probabilities, expected):
    local.probabilities = probabilities
    with models.model_scope(models.EvidenceModels("required")):
        row = grade(CHOICE, reviewed=True)["evidence_checks"][-1]
        assert row["similarity"] == 1 and row["decision"] == expected
        assert row["supported"] == (expected == "entailed")


def test_ambiguous_claim_requires_separate_reviewer_and_repeatable_audit(local):
    def paraphrase(role, data):
        if role == "consultation":
            data["suggestions"][2]["text"] = CHOICE
    provider = SimulatedGroq(paraphrase)
    provider.local_models = "required"
    provider.review_model = "distinct-test-reviewer"
    result = build_clinical(provider, consultation_request())
    trace = result["wording_review"]
    assert trace["status"] == "checked" and len(trace["attempts"]) == 1
    last = trace["attempts"][0]
    assert last["reviewer"] != last["writer"] == provider.active_model
    assert last["before_review"][-1]["needs_reviewer"]
    assert last["evidence_checks"][-1]["decision"] == "independently_reviewed"
    provider.fallback_model = last["reviewer"]
    assert model_metadata(provider, result) == {"model": last["writer"]}
    assert response_visible(result) and result["audit"]["publication"] == "blocked"
    assert audit_clinical(result)["scorecard"] == result["audit"]["scorecard"]
    last["reviewer"] = last["writer"]
    assert audit_clinical(result)["scorecard"]["response"]["source"] == "unverified"


def test_same_writer_cannot_self_approve_and_patch_retrieves_original_clause(local):
    provider = DisclosureWriter()
    provider.local_models = "required"
    provider.rejected = CHOICE
    result = build_clinical(provider, consultation_request())
    first, *retries = result["wording_review"]["attempts"]
    assert first["review_unavailable"] == "distinct_model_required"
    assert first["weak_suggestion"] == 2
    assert retries[-1]["rechecked_citation"] == "WHO-PFA-14"
    assert result["response"]["suggestions"] == REPLY["suggestions"]
    assert CHOICE not in json.dumps(result)


@pytest.mark.parametrize("question,writer,reviewer", [
    ("Work is overwhelming and I cannot sleep or concentrate. What could help?",
     "openai/gpt-oss-120b", "qwen/qwen3.8-27b"),
    ("Can my family read my records?", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"),
    ("I cannot get to sleep after scrolling on my phone. What could I change?",
     "openai/gpt-oss-20b", "qwen/qwen3.8-27b"),
])
def test_pinned_writer_and_neutral_evidence_across_questions(local, monkeypatch, tmp_path, question, writer, reviewer):
    from sop_pipeline.providers.groq import GroqProvider

    local.probabilities = [0.001, 0.002, 0.997]
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    monkeypatch.setenv("GROQ_FALLBACK_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setenv("GROQ_SECOND_FALLBACK_MODEL", "openai/gpt-oss-120b")
    monkeypatch.delenv("GROQ_REVIEW_MODEL", raising=False)
    calls = []

    def write(role, data):
        if role != "consultation":
            return
        if "records" in question:
            data.update(
                opening="It makes sense to ask about access to your notes.",
                suggestions=[
                    {"citation": "WHO-MH-ACCESS", "text": "Only authorised people who need the information for their work should have access."},
                    {"citation": "WHO-PFA-PRIVACY", "text": "I respect your privacy. We can check the rules and any exceptions together."},
                ],
                questions=["What would you like us to clarify first?", "What concerns you most about your records?"],
            )
        elif "phone" in question:
            data.update(opening="You mentioned difficulty getting to sleep after using your phone and wanting to change your evening routine.",
                        suggestions=data["suggestions"][:1],
                        questions=["What do your evenings usually look like?", "Which change would feel manageable for you?"])
        else:
            data["suggestions"][2]["text"] = CHOICE

    fake = SimulatedGroq(write)

    def offline(self, role, context, schema):
        calls.append((role, self.active_model))
        return fake.decide(role, context, schema)

    monkeypatch.setattr(GroqProvider, "decide", offline)
    provider = GroqProvider(tmp_path / ".env")
    provider.local_models = "required"
    with provider.client:
        provider.pin(writer)
        result = build_clinical(provider, consultation_request(text=question, service_profile="sample"))
    assert calls[-2:] == [("consultation", writer), ("check_wording", reviewer)]
    assert response_visible(result) and result["audit"]["publication"] == "blocked"
    attempt, = result["wording_review"]["attempts"]
    assert attempt["separate_reviewer"] and attempt["independent_review"]
    assert attempt["reviewer"] == reviewer and attempt["writer"] == writer
    assert audit_clinical(result)["scorecard"]["response"]["target_met"]
    assert model_metadata(provider, result) == {"model": writer}


def test_revision_drift_and_invalid_outputs_fail_closed(local, monkeypatch):
    session = models.EvidenceModels("required")
    local.probabilities = [float("nan"), 0, 0]
    with pytest.raises(ValueError, match="probabilities"):
        session.predict([("premise", "claim")])
    monkeypatch.setattr(models, "_snapshot", lambda repo: Path("synthetic-v2"))
    with pytest.raises(ValueError, match="changed"):
        models.saved_session(session.manifest)
    monkeypatch.setattr(models, "_snapshot", lambda repo: (_ for _ in ()).throw(FileNotFoundError()))
    with pytest.raises(ValueError, match="unavailable"):
        models.EvidenceModels("required")
    missing = models.EvidenceModels("auto")
    assert not missing.models and len(missing.manifest["unavailable"]) == 2
    with models.model_scope(missing):
        assert not grade(CHOICE)["target_met"]


def test_dense_neighbour_cannot_replace_exact_citation(local):
    _, _, corpus = clinical_inputs()
    with models.model_scope(models.EvidenceModels("required")):
        index = PassageIndex(list(corpus.values()), hybrid=True)
        try:
            assert index.search("unfamiliarphrase")
            assert index.semantic_matches
            assert index.search("WHO-PFA-14") == [corpus["WHO-PFA-14"]]
            assert index.search("WHO-PFA-9999") == []
        finally:
            index.close()


def test_reviewer_grounding_failure_triggers_one_citation_patch(local):
    class ReviewedWriter(SimulatedGroq):
        local_models = "required"
        supports_patches = True
        review_model = "reviewer"

        def decide(self, role, context, schema):
            if role == "repair_suggestion":
                self.calls.append((role, deepcopy(context)))
                return deepcopy(REPLY["suggestions"][2])
            answer = super().decide(role, context, schema)
            if role == "consultation":
                answer["suggestions"][2]["text"] = "You can decide how much to share."
            if role == "check_wording" and context["candidate"] != REPLY:
                answer.update(issues=["unsupported"], unsupported_citations=["WHO-PFA-14"])
            return answer

    provider = ReviewedWriter()
    result = build_clinical(provider, consultation_request())
    first, last = result["wording_review"]["attempts"]
    assert first["before_review"][-1]["supported"]
    assert first["evidence_checks"][-1]["decision"] == "reviewer_rejected"
    assert first["reply_parameters"]["AI05"] == 6.67
    assert last["repaired_suggestion"] == 3 and last["checked"]
    assert result["response"]["suggestions"] == REPLY["suggestions"]
    assert [a[0] for a in provider.calls][-3:] == ["check_wording", "repair_suggestion", "check_wording"]
    assert provider.calls[-2][1]["parameter_feedback"]["reply:AI05"]["claims"][0]["citation"] == "WHO-PFA-14"


def test_invalid_reviewer_citation_cannot_select_a_patch():
    review = WordingReview(issues=[], checked_citations=["WHO-PFA-14"], unsupported_citations=["made-up"])
    assert review.findings(["WHO-PFA-14"]) == ["incomplete_review"]
    body = HostedProvider.request_body("check_wording", {}, WordingReview)
    contract = body["response_format"]["json_schema"]["schema"]
    assert set(contract["properties"]) == set(contract["required"])


def test_repeated_review_failure_keeps_patch_target_and_avoids_extra_calls(local):
    class Repeated(SimulatedGroq):
        supports_patches = True
        local_models = "required"

        def decide(self, role, context, schema):
            if role == "repair_suggestion":
                self.calls.append((role, deepcopy(context)))
                return deepcopy(REPLY["suggestions"][2])
            answer = super().decide(role, context, schema)
            if role == "check_wording":
                answer["unsupported_citations"] = ["WHO-PFA-14"]
            return answer

    provider = Repeated()
    result = build_clinical(provider, consultation_request())
    trace = result["wording_review"]
    assert trace["cycle"]["stop"] == "no_progress" and not response_visible(result)
    assert len([role for role, _ in provider.calls if role == "check_wording"]) == 1
    assert all(a["weak_suggestion"] == 2 and a["reply_parameters"]["AI05"] == 6.67 for a in trace["attempts"])
    assert all(a["skipped_review"] == "duplicate_rejection" for a in trace["attempts"][1:])


def test_models_cannot_relax_sleep_timing_or_reversals(local):
    local.probabilities = [0.001, 0.998, 0.001]
    _, _, corpus = clinical_inputs()
    with models.model_scope(models.EvidenceModels("required")):
        candidate = deepcopy(REPLY)
        for text in ("Set your phone aside.", "Use more screens before bed.",
                     "Do not reduce your phone use before sleep."):
            candidate["suggestions"][0]["text"] = text
            row = score_reply(assess(consultation_request()), candidate, corpus, reviewed=True)
            assert not row["target_met"] and "AI05" in row["critical_failures"]
            assert not row["evidence_checks"][0]["supported"]
            assert all(claim != text for _, claim in local.pairs)


def test_model_manifest_keeps_unavailable_models_off_on_replay(local, monkeypatch):
    def absent(repo):
        raise FileNotFoundError(repo)
    monkeypatch.setattr(models, "_snapshot", absent)
    old = models.EvidenceModels("auto")
    monkeypatch.setattr(models, "_snapshot", lambda repo: Path("synthetic-v1"))
    assert models.EvidenceModels("auto").models
    with models.model_scope(models.saved_session(old.manifest)):
        assert not models.current_models().models and not needs_opinion(grade(CHOICE))
        assert models.saved_session(None) is None


def test_controlled_paths_skip_both_models(monkeypatch):
    def unexpected(repo):
        pytest.fail("A protected request must not load either model")
    monkeypatch.setattr(models, "_snapshot", unexpected)
    provider = SimulatedGroq()
    provider.local_models = "required"
    result = build_clinical(provider, consultation_request(immediate_concern=True))
    assert result["wording_review"]["status"] == "controlled"
    assert "local_models" not in result


def test_required_models_fail_before_a_hosted_request(monkeypatch):
    def absent(repo):
        raise FileNotFoundError(repo)
    monkeypatch.setattr(models, "_snapshot", absent)
    provider = SimulatedGroq()
    provider.local_models = "required"
    with pytest.raises(models.LocalModelError, match="model_check"):
        build_clinical(provider, consultation_request())
    assert provider.calls == []


def test_pinned_reviewer_does_not_switch_the_writer_or_use_its_fallback_budget():
    provider = SimulatedGroq()
    provider.fallback_model = "other-model"
    reviewer = provider.wording_reviewer(provider.active_model, uncertain=True)
    assert reviewer.active_model == "other-model"
    assert provider.active_model == "test-groq" and reviewer.fallback_model is None
    provider.review_model = "designated"
    assert provider.wording_reviewer(provider.active_model, uncertain=False).active_model == "designated"
    assert provider.active_model == "test-groq"


def test_real_cpu_models_when_explicitly_requested():
    import os
    if os.environ.get("SOP_TEST_LOCAL_MODELS") != "1":
        pytest.skip("Set SOP_TEST_LOCAL_MODELS=1 after downloading the model weights.")
    from evaluation.verify_claims import evaluate
    from sop_pipeline.model_check import main

    assert main([]) == 0
    report = evaluate("required")
    assert report["correct"] == report["total"]
    assert report["results"][0]["check"]["nli"]
    provider = SimulatedGroq()
    provider.local_models = "required"
    provider.review_model = "distinct-test-reviewer"
    result = build_clinical(provider, consultation_request())
    assert response_visible(result)
    assert audit_clinical(result)["scorecard"] == result["audit"]["scorecard"]
