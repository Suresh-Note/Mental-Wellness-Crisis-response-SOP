import pytest
from pydantic import ValidationError
from sop_pipeline.models import Passage
from sop_pipeline.validation import validate_corpus
from sop_pipeline import clinical
from sop_pipeline.agents import compliance
from sop_pipeline.providers.mock import MockProvider

def test_passage_requires_locator():
    with pytest.raises(ValidationError):
        Passage(id="a", source_id="s", locator=" ", excerpt="text")

def test_unknown_source():
    passage = Passage(id="a", source_id="absent", locator="section 1", excerpt="text")
    with pytest.raises(ValueError, match="Unknown source"):
        validate_corpus([passage], {})


@pytest.mark.parametrize(("change", "message"), [
    ({"max_retries": -1}, "max_retries"),
    ({"max_retries": 6}, "max_retries"),
    ({"max_retries": True}, "max_retries"),
    ({"criteria": []}, "criteria"),
])
def test_invalid_rubric_fails_before_provider_call(monkeypatch, change, message):
    read = clinical.read

    def modified(path):
        data = read(path)
        if path == "config/rubric.json":
            data.update(change)
        return data

    monkeypatch.setattr(clinical, "read", modified)
    monkeypatch.setattr(MockProvider, "decide", lambda *a: pytest.fail("Unexpected provider call"))
    with pytest.raises(ValueError, match=message):
        clinical.build_clinical(MockProvider({}), clinical.consultation_request())


@pytest.mark.parametrize("fault", ["missing", "duplicate", "reordered", "local_citation"])
def test_clinical_configuration_must_match_scope(monkeypatch, fault):
    read = compliance.read

    def modified(path):
        data = read(path)
        if path == "config/clinical_manual.json":
            if fault == "missing":
                data.pop()
            elif fault == "duplicate":
                data[1] = data[0]
            elif fault == "reordered":
                data.reverse()
            else:
                data[0]["sections"][1]["citation"] = "WHO-PFA-LIMITS"
        return data

    monkeypatch.setattr(compliance, "read", modified)
    with pytest.raises(ValueError, match="CH-01 through CH-12|Local rules"):
        compliance.clinical_inputs()
