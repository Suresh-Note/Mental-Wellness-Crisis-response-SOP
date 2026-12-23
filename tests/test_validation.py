import pytest
from pydantic import ValidationError
from sop_pipeline.models import Passage
from sop_pipeline.validation import resolve_approved_citations, validate_corpus
from sop_pipeline import workflow

def test_passage_requires_locator():
    with pytest.raises(ValidationError):
        Passage(id="a", source_id="s", locator=" ", excerpt="text")

def test_unknown_source():
    passage = Passage(id="a", source_id="absent", locator="section 1", excerpt="text")
    with pytest.raises(ValueError, match="Unknown source"):
        validate_corpus([passage], {})


def test_approved_passages_must_belong_to_chapter_corpus():
    chapter = {
        "required_sections": ["Scope"],
        "passage_ids": ["section-1"],
        "section_citations": {"Scope": ["section-2"]},
    }
    with pytest.raises(ValueError, match="outside its chapter"):
        resolve_approved_citations(chapter)


@pytest.mark.parametrize(("config_path", "change", "message"), [
    ("config/rubric.json", {"max_retries": -1}, "max_retries"),
    ("config/rubric.json", {"max_retries": 6}, "max_retries"),
    ("config/rubric.json", {"max_retries": True}, "max_retries"),
    ("config/rubric.json", {"criteria": []}, "criteria"),
    (workflow.DEMO_CASE_FILE, {"scenario": "unknown"}, "Unknown scenario"),
    ("config/chapters.json", {"handoff": {"required_sections": []}}, "chapter.required_sections"),
    (workflow.DEMO_CASE_FILE, {"sections": []}, "demo.sections"),
    (workflow.DEMO_CASE_FILE, {"sections": ["Applicability", "Typo"]}, "Unknown demo section 'Typo'"),
    (workflow.DEMO_CASE_FILE, {"sections": ["Plan contents"] * 2}, "duplicate section names"),
    ("data/scenarios.json", {"community-discharge": {"question": "Does it apply?"}},
     "Missing scenario question for section 'Plan contents'"),
])
def test_invalid_scope_fails_before_provider_call(monkeypatch, config_path, change, message):
    read = workflow.read

    def read_with_change(path):
        data = read(path)
        if path == config_path:
            target = data["full_handoff"] if path == workflow.DEMO_CASE_FILE else data
            target.update(change)
        return data

    class UnexpectedProvider:
        def decide(self, *args):
            pytest.fail("A provider was called before all section questions were validated")

    monkeypatch.setattr(workflow, "read", read_with_change)
    with pytest.raises(ValueError, match=message):
        workflow.run(UnexpectedProvider(), "full_handoff")
