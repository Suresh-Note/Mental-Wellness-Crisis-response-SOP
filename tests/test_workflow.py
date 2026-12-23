from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.workflow import read, run

def test_both_demo_paths():
    provider = MockProvider(read("config/mock_responses.json"))
    supported = run(provider, "supported")
    missing = run(provider, "missing_evidence")
    assert supported["scenario"] == missing["scenario"]
    assert supported["passage"]["id"] == "MHCA-98-3"
    assert supported["status"] == "supported" and supported["retry_count"] == 0
    assert missing["status"] == "unresolved" and missing["passage"] is None
    assert missing["retry_count"] == 1 and len(missing["unresolved_claims"]) == 1
    for attempt in missing["attempts"]:
        assert [p["id"] for p in attempt["matches"]] == ["MHCA-98-2"]
        assert attempt["citation"] == "MHCA-98-2"
        assert not attempt["review"]["supported"] and not attempt["accepted"]
    assert missing == run(provider, "missing_evidence")


def test_reviewer_cannot_publish_a_passage_without_a_procedure(monkeypatch):
    from sop_pipeline import workflow

    load_corpus = workflow.load_corpus

    def passages_without_procedures(*args):
        sources, passages = load_corpus(*args)
        return sources, [passage.model_copy(update={"procedure": None}) for passage in passages]

    monkeypatch.setattr(workflow, "load_corpus", passages_without_procedures)
    provider = MockProvider(read("config/mock_responses.json"))
    result = run(provider, "supported")

    assert result["status"] == "unresolved"
    assert result["attempts"][0]["reason"] == "The cited passage has no curated procedure."

def test_retry_recovers_support_after_a_narrow_first_search():
    provider = MockProvider(read("config/mock_responses.json"))
    result = run(provider, "retry_recovery")
    first, retry = result["attempts"]

    assert [p["id"] for p in first["matches"]] == ["MHCA-98-2"]
    assert first["citation"] == "MHCA-98-2" and not first["accepted"]
    assert retry["query"] != first["query"]
    assert retry["accepted"] and retry["citation"] == result["passage"]["id"] == "MHCA-98-3"
    assert result["retry_count"] == 1 and not result["unresolved_claims"]


def test_reviewer_cannot_approve_invented_citation():
    class FaultyMock(MockProvider):
        def decide(self, role, context, schema):
            if role == "draft":
                return {"citation": "invented"}
            if role == "review":
                return {"supported": True, "reason": "Accepted"}
            return super().decide(role, context, schema)
    assert run(FaultyMock(read("config/mock_responses.json")), "supported")["status"] == "unresolved"


def test_pipeline_rejects_a_real_passage_for_the_wrong_section():
    class OverconfidentMock(MockProvider):
        def decide(self, role, context, schema):
            if role == "draft":
                assert "section_citations" not in context["chapter"]
                return {"citation": "MHCA-98-2"}
            if role == "review":
                assert [passage["id"] for passage in context["matches"]] == ["MHCA-98-2"]
                return {"supported": True, "reason": "Model approved the related passage."}
            return super().decide(role, context, schema)

    result = run(OverconfidentMock(read("config/mock_responses.json")), "supported")

    assert result["passage"] is None
    assert result["status"] == "unresolved"
    assert all(attempt["rejection_code"] == "citation_out_of_scope" for attempt in result["attempts"])


def test_retry_can_recover_when_evidence_agent_repeats_query_words():
    class RepeatingMock(MockProvider):
        def decide(self, role, context, schema):
            if role == "evidence":
                return {"query": "provided treatment services"}
            return super().decide(role, context, schema)

    result = run(RepeatingMock(read("config/mock_responses.json")), "retry_recovery")

    assert result["status"] == "supported"
    assert result["retry_count"] == 1
    assert result["scenario"]["question"] in result["attempts"][1]["query"]


def test_empty_search_avoids_drafting_and_model_review():
    class EvidenceOnlyMock(MockProvider):
        def decide(self, role, context, schema):
            assert role == "evidence"
            return super().decide(role, context, schema)

    result = run(EvidenceOnlyMock(read("config/mock_responses.json")), "confidentiality_missing_evidence")
    assert result["status"] == "unresolved"
    assert all(attempt["rejection_code"] == "no_search_results" for attempt in result["attempts"])
    assert all(attempt["reviewed_by"] == "pipeline" for attempt in result["attempts"])


def test_missing_plan_contents_keeps_applicability_supported():
    provider = MockProvider(read("config/mock_responses.json"))
    result = run(provider, "missing_plan_contents")

    applicability = result["sections"]["Applicability"]
    plan_contents = result["sections"]["Plan contents"]

    assert applicability["status"] == "supported"
    assert applicability["passage"]["id"] == "MHCA-98-3"
    assert plan_contents["status"] == "unresolved"
    assert plan_contents["passage"] is None
