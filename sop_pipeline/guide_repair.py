"""Rebuild only the fallback guides of an intact draft into a separate run."""

from copy import deepcopy

from .agents.chapter_guides import generate_guides
from .chapter_responses import GUIDE_FORMAT
from .clinical_audit import audit_clinical
from .local_models import model_scope, saved_session


def retry_guides(result, provider):
    if (result.get("case") != "clinical-manual" or result.get("guide_format") not in {3, GUIDE_FORMAT}
            or result.get("provider") != provider.name or result.get("professional_review")
            or result.get("wording_review", {}).get("status") != "checked"
            or result.get("document_state") != "draft"):
        raise ValueError("Select a current, unreviewed hosted draft with a checked reply.")
    with model_scope(saved_session(result.get("local_models"))):
        current = audit_clinical(result)
        if (current["fingerprint"] != result["audit"]["fingerprint"]
                or current["verification"]["integrity_failures"]
                or not current["scorecard"]["response"]["target_met"]):
            raise ValueError("The input, evidence or verification changed. Start a new consultation.")
        guides = current["international"]["chapter_responses"]
        targets = [key for key, guide in guides.items() if guide.get("origin") == "fallback"]
        if not targets:
            raise ValueError("No fallback chapters need a rewrite.")
        preserved = {k: result["guide_drafts"][k] for k, g in guides.items() if g.get("origin") == "llm"}
        revised = deepcopy(result)
        for key in ("report_sha256", "run_id", "created_at", "checkpoint_job", "guide_drafts"):
            revised.pop(key, None)
        revised["guide_repair"] = {"parent_run": result["run_id"], "targets": targets}
        revised["publication_requested"] = False
        revised["audit"] = audit_clinical(revised)
        revised["guide_drafts"] = generate_guides(provider, revised, preserved=preserved)
        history = deepcopy(result.get("guide_history", {}))
        for key, entries in revised["guide_history"].items():
            previous = history.setdefault(key, [])
            for entry in entries:
                previous.append({**entry, "attempt": len(previous) + 1})
        revised["guide_history"] = history
        revised["audit"] = audit_clinical(revised)
        final = revised["audit"]["international"]["chapter_responses"]
        if (any(final[key] != guides[key] for key in preserved)
                or revised["audit"]["scorecard"]["response"] != current["scorecard"]["response"]
                or revised["audit"]["verification"]["integrity_failures"]):
            raise ValueError("The retained guides or reply failed the final comparison.")
        return revised
