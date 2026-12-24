"""Re-audit a fixed draft with bundled policies, isolated from the real service register."""

from .clinical import unresolved
from .clinical_audit import PROFILE_LABELS, audit_clinical, profile_score
from .service_policies import SIMULATIONS, retrieve_policies, service_inputs


def _replay(result, profile):
    """Replace only the institutional sections. Never transfer a review or a policy."""
    plan, sources, corpus = service_inputs(profile)
    policies = retrieve_policies(plan, sources, corpus)
    specs = {spec["id"]: spec for spec in plan}
    chapters = []
    for chapter in result["chapters"]:
        key = chapter["chapter_id"]
        sections = chapter["sections"].copy()
        for row in specs[key]["sections"]:
            if row.get("institutional"):
                title = row["title"]
                sections[title] = policies.get((key, title)) or unresolved(
                    row, row.get("withheld", "policy_not_retrieved"))
        chapters.append({**chapter, "sections": sections})
    candidate = {key: result[key] for key in (
        "international_guidance", "response", "safety_notice", "wording_review", "audit_parameters_sha256",
        "scorecard_sha256", "local_models"
    ) if key in result}
    candidate["consultation"] = {**result["consultation"], "service_profile": profile}
    candidate["chapters"] = chapters
    return audit_clinical(candidate)["profile_score"]


def compare_profiles(result, audit):
    """Use current verified evidence only. Comparison never updates a saved report."""
    if ("international" not in audit or audit["verification"]["integrity_failures"]
            or audit["approval"] not in {"pending", "attested"}):
        return []
    rows = [profile_score(audit, "international")]
    for profile in SIMULATIONS:
        if audit.get("service", {}).get("profile") == profile:
            rows.append(audit["profile_score"])
            continue
        try:
            rows.append(_replay(result, profile))
        except (ValueError, OSError, KeyError, TypeError, IndexError):
            # An invalid fixture must not invalidate another profile or borrow its grade.
            rows.append({"profile": profile, "label": PROFILE_LABELS[profile], "simulated": True,
                         "score": None, "target_met": False})
    return rows


def format_profile(row):
    if row["score"] is None:
        return f"{row['label']} · unavailable. Check the bundled policies."
    status = "met" if row["target_met"] else "held"
    return (f"{row['label']} · {row['score']}/100 · {row['matched']}/{row['total']} matched · "
            f"target above {row['goal_above']} {status}")
