"""Verify that the reports represent independent section outcomes."""

from sop_pipeline.export import render_evidence, render_manual, render_references
from sop_pipeline.providers.mock import MockProvider
from sop_pipeline.workflow import read, run


def test_checkpoint_restores_original_archive_and_rejects_conflicting_contents(tmp_path):
    import pytest
    from sop_pipeline.export import export
    from sop_pipeline.run_store import load_saved_run, read_bundle

    result = run(MockProvider(read("config/mock_responses.json")), "supported")
    result["provider"] = "mock"
    output = tmp_path / "outputs"
    directory = export(result, output, run_id="supported-checkpoint")
    original = read_bundle(directory)
    directory.rename(tmp_path / "first")
    assert read_bundle(export(result, output, run_id=directory.name)) == original
    directory.rename(tmp_path / "restored")
    with pytest.raises(ValueError, match="different archived report"):
        export({**result, "provider": "different"}, output, run_id=directory.name)
    assert not directory.exists()
    assert load_saved_run(directory)[1] == original


def test_database_reopens_archived_reports_without_an_export_folder(tmp_path):
    from sop_pipeline.cli import run_and_export
    from sop_pipeline.run_store import load_saved_run, read_bundle, saved_runs

    output = tmp_path / "outputs"
    _, directory = run_and_export("mock", output, case="supported")
    original = read_bundle(directory)
    directory.rename(tmp_path / "moved")
    output.rmdir()
    assert (tmp_path / "runs.sqlite3").is_file()
    assert [row["run_id"] for row in saved_runs(output)] == [directory.name]
    result, files = load_saved_run(directory)
    assert files == original and result["run_id"] == directory.name


def test_database_imports_verified_legacy_folders_once(tmp_path):
    from sop_pipeline.cli import run_and_export
    from sop_pipeline.run_store import load_saved_run, read_bundle, saved_runs

    output = tmp_path / "legacy"
    output.mkdir()
    _, valid = run_and_export("mock", tmp_path / "source", case="supported")
    _, invalid = run_and_export("mock", tmp_path / "source", case="missing_evidence")
    valid = valid.rename(output / valid.name)
    invalid = invalid.rename(output / invalid.name)
    (invalid / "evidence_report.md").write_text("changed", encoding="utf-8")
    for _ in range(2):
        assert [row["run_id"] for row in saved_runs(output)] == [valid.name]
    assert load_saved_run(valid)[1] == read_bundle(valid)


def test_each_manual_citation_links_to_its_reference():
    provider = MockProvider(read("config/mock_responses.json"))
    result = run(provider, "full_handoff")
    manual = render_manual(result)
    references = render_references(result)

    for passage_id in ("MHCA-98-3", "MHCA-98-2"):
        anchor = f"passage-{passage_id}"
        assert f"[{passage_id}](references.md#{anchor})" in manual
        assert f'<a name="{anchor}"></a>\n\n## {passage_id}' in references


def test_evidence_lists_attempts_under_their_section():
    provider = MockProvider(read("config/mock_responses.json"))
    result = run(provider, "missing_plan_contents")
    applicability, plan_contents = render_evidence(result).split("## Plan contents")

    assert "## Applicability" in applicability
    assert "Workflow decision: Accepted" in applicability
    assert "### Attempt 2" not in applicability
    assert "What should the discharge plan describe?" in plan_contents
    assert "### Attempt 1" in plan_contents and "### Attempt 2" in plan_contents
    assert plan_contents.count("Workflow decision: Rejected") == 2
    assert "MHCA-98-2" not in render_references(result)


def test_pipeline_override_is_audited_without_publishing_the_wrong_citation():
    class ApprovesDistractor(MockProvider):
        def decide(self, role, context, schema):
            if role == "review" and context["citation"] == "MHCA-98-2":
                return {"supported": True, "reason": "The proposed passage appears relevant."}
            return super().decide(role, context, schema)

    provider = ApprovesDistractor(read("config/mock_responses.json"))
    result = run(provider, "retry_recovery")
    first, retry = render_evidence(result).split("### Attempt 2", 1)

    assert "Proposed citation: MHCA-98-2" in first
    assert "Workflow decision: Rejected" in first
    assert "MHCA-98-2 is outside the approved evidence for this section." in first
    assert "Reviewer feedback: The proposed passage appears relevant." in first
    assert "Proposed citation: MHCA-98-3" in retry
    assert "Workflow decision: Accepted" in retry

    manual = render_manual(result)
    references = render_references(result)
    assert "[MHCA-98-3](references.md#passage-MHCA-98-3)" in manual
    assert "MHCA-98-3" in references
    assert "MHCA-98-2" not in manual
    assert "MHCA-98-2" not in references


def test_missing_exact_citation_can_recover_without_publishing_neighboring_passages():
    fixtures = read("config/mock_responses.json")
    fixtures["Applicability"]["queries"] = ["Section 98(9)", "Section 98(3)"]
    result = run(MockProvider(fixtures), "supported")

    first, retry = result["attempts"]
    assert first["matches"] == []
    assert first["rejection_code"] == "no_search_results"
    assert first["reviewed_by"] == "pipeline"
    assert retry["accepted"]
    assert result["passage"]["id"] == retry["citation"] == "MHCA-98-3"

    evidence = render_evidence(result)
    assert "Section 98(9)" in evidence
    manual, references = render_manual(result), render_references(result)
    for document in (manual, references):
        assert "MHCA-98-3" in document
        assert "Section 98(9)" not in document
        assert "MHCA-98-2" not in document
