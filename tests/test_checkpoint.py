"""Exercise the resume and repair commands with interrupted synthetic runs."""

import json

import pytest

from sop_pipeline import cli, clinical
from sop_pipeline.checkpoint import Checkpoint
from sop_pipeline.export import verify_reports
from sop_pipeline.providers.mock import MockProvider


def test_retired_checkpoint_cannot_start_a_consultation(tmp_path, capsys):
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
    calls = []
    interrupt = True

    class TrackedMock(MockProvider):
        def decide(self, role, context, schema):
            calls.append(context["section"])
            if interrupt and context["section"] == "Shift responsibility":
                raise KeyboardInterrupt
            return super().decide(role, context, schema)

    # Only track checkpointed consultations. The international register is revalidated on every run.
    monkeypatch.setattr(cli, "MockProvider", TrackedMock)
    monkeypatch.setattr(clinical, "MockProvider", TrackedMock)
    checkpoint = tmp_path / "job"
    output = tmp_path / "outputs"
    with pytest.raises(KeyboardInterrupt):
        cli.main(["--checkpoint", str(checkpoint), "--output", str(output)])

    state_file = checkpoint / "state.json"
    state = json.loads(state_file.read_bytes())["state"]
    assert state["sections"]["CH-01/Role boundaries"]["state"] == "reviewed"
    assert state["sections"]["CH-02/Shift responsibility"]["state"] == "in_progress"
    interrupt = False
    calls.clear()
    cli.main(["resume", str(checkpoint)])
    assert "Shift responsibility" in calls and "Role boundaries" not in calls
    original, = output.iterdir()
    verify_reports(original)
    calls.clear()
    cli.main(["resume", str(checkpoint)])
    assert not calls
    assert "Reviewed 0 sections" in capsys.readouterr().out
    assert list(output.iterdir()) == [original]

    key = "CH-02/Shift responsibility"
    cli.main(["repair", str(checkpoint), "--section", key])
    assert set(calls) == {"Shift responsibility"}
    fresh, = set(output.iterdir()) - {original}
    verify_reports(fresh)
    verify_reports(original)
    revisions = json.loads((fresh / "review_summary.json").read_bytes())["section_revisions"]
    assert revisions["CH-01/Role boundaries"] == 1 and revisions[key] == 3

    # A changed question must invalidate just its own cached evidence decision.
    from sop_pipeline.agents import compliance

    read = compliance.read

    def changed_plan(path):
        plan = read(path)
        if path == "config/clinical_manual.json":
            plan[0]["sections"][0]["question"] += " What are the limits?"
        return plan

    monkeypatch.setattr(compliance, "read", changed_plan)
    calls.clear()
    cli.main(["resume", str(checkpoint)])
    assert set(calls) == {"Role boundaries"}
    revised, = set(output.iterdir()) - {original, fresh}
    verify_reports(revised)

    state = json.loads(state_file.read_bytes())
    state["state"]["request"]["consultation"]["case_id"] = "changed"
    state_file.write_text(json.dumps(state), encoding="utf-8")
    with pytest.raises(SystemExit) as failure:
        cli.main(["resume", str(checkpoint)])
    assert failure.value.code == 1
    assert "damaged checkpoint" in capsys.readouterr().err
