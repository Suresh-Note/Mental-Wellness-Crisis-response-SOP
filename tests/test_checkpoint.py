"""Exercise the resume and repair commands with interrupted synthetic runs."""

import json

import pytest

from sop_pipeline import cli, workflow
from sop_pipeline.checkpoint import Checkpoint
from sop_pipeline.export import verify_reports
from sop_pipeline.providers.mock import MockProvider


def test_retired_manual_checkpoint_cannot_be_resumed_as_a_handoff(tmp_path, capsys):
    folder = tmp_path / "job"
    output = tmp_path / "reports"
    request = {"college_manual": True, "provider": "mock", "case": None, "chapter": None,
               "output": str(output), "consultation": None}
    with Checkpoint.open(folder, request):
        pass
    with pytest.raises(SystemExit) as error:
        cli.main(["resume", str(folder)])
    assert error.value.code == 1
    assert "retired" in capsys.readouterr().err
    assert not output.exists()


def test_resume_and_targeted_repair(tmp_path, monkeypatch, capsys):
    class InterruptibleMock(MockProvider):
        interrupt = True
        calls = []

        def decide(self, role, context, schema):
            self.calls.append(context["section"])
            if self.interrupt and context["section"] == "Plan contents":
                raise KeyboardInterrupt
            return super().decide(role, context, schema)

    monkeypatch.setattr(cli, "MockProvider", InterruptibleMock)
    checkpoint = tmp_path / "job"
    output = tmp_path / "outputs"
    with pytest.raises(KeyboardInterrupt):
        cli.main(["--handoff-manual", "--checkpoint", str(checkpoint), "--output", str(output)])

    state_file = checkpoint / "state.json"
    state = json.loads(state_file.read_bytes())["state"]
    assert state["sections"]["handoff/Applicability"]["state"] == "reviewed"
    assert state["sections"]["handoff/Plan contents"]["state"] == "in_progress"

    InterruptibleMock.interrupt = False
    InterruptibleMock.calls.clear()
    cli.main(["resume", str(checkpoint)])
    assert set(InterruptibleMock.calls) == {"Plan contents", "Sharing with receiving professionals"}
    assert "Reviewed 2 sections; reused 1" in capsys.readouterr().out
    original, = output.iterdir()
    verify_reports(original)

    InterruptibleMock.calls.clear()
    cli.main(["resume", str(checkpoint)])
    assert InterruptibleMock.calls == []
    assert list(output.iterdir()) == [original]

    InterruptibleMock.calls.clear()
    cli.main(["repair", str(checkpoint), "--section", "handoff/Plan contents"])
    assert set(InterruptibleMock.calls) == {"Plan contents"}
    fresh, = set(output.iterdir()) - {original}
    verify_reports(fresh)
    verify_reports(original)

    load_corpus = workflow.load_corpus

    def revised_corpus(*args):
        sources, passages = load_corpus(*args)
        return sources, [
            item.model_copy(update={"locator": item.locator + ", verified clause"})
            if item.id == "MHCA-23-2B" else item for item in passages
        ]

    monkeypatch.setattr(workflow, "load_corpus", revised_corpus)
    InterruptibleMock.calls.clear()
    cli.main(["resume", str(checkpoint)])
    assert set(InterruptibleMock.calls) == {"Sharing with receiving professionals"}
    revised, = set(output.iterdir()) - {original, fresh}
    verify_reports(revised)
    summary = json.loads((revised / "review_summary.json").read_bytes())
    assert summary["section_revisions"] == {
        "handoff/Applicability": 1, "handoff/Plan contents": 3,
        "confidentiality/Sharing with receiving professionals": 2,
    }

    state = json.loads(state_file.read_bytes())
    state["state"]["request"]["case"] = "supported"
    state_file.write_text(json.dumps(state), encoding="utf-8")
    with pytest.raises(SystemExit) as failure:
        cli.main(["resume", str(checkpoint)])
    assert failure.value.code == 1
    assert "damaged checkpoint" in capsys.readouterr().err


def test_campus_policy_gap_can_be_repaired_from_checkpoint(tmp_path, monkeypatch, capsys):
    from sop_pipeline.college_crisis import CASES_DIR, main as college_main

    checkpoint = tmp_path / "job"
    output = tmp_path / "outputs"
    monkeypatch.setattr("sys.argv", [
        "college", "--scenario", str(CASES_DIR / "test_cases/privacy_request.json"),
        "--checkpoint", str(checkpoint), "--output", str(output),
    ])
    college_main()
    first, = output.iterdir()

    cli.main(["repair", str(checkpoint), "--section", "college_crisis/Campus disclosure policy"])
    assert "Reviewed 1 sections; reused 1" in capsys.readouterr().out
    repaired, = set(output.iterdir()) - {first}
    verify_reports(repaired)
    summary = json.loads((repaired / "review_summary.json").read_bytes())
    assert summary["sections"]["Campus disclosure policy"]["status"] == "unresolved"
    assert summary["sections"]["Explain privacy"]["passage"]["id"] == "WHO-PFA-PRIVACY"
