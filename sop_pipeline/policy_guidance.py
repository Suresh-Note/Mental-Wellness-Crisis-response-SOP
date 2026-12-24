"""Project freshly verified manual sections into a clinician-only consultation view."""

from .policy_routing import policy_intents
from .service_policies import simulation_workflows


# The question router has a fixed contract with the chapter plan. A changed template
# must not silently switch the evidence for a matched task.
TOPICS = {
    "POL-01": "CH-07/On-call cover",
    "POL-02": "CH-07/Escalation if unreachable",
    "POL-03": "CH-05/Emergency route",
    "POL-04": "CH-05/Emergency transfer",
    "POL-05": "CH-03/Physical symptoms",
    "POL-06": "CH-03/Assessment protocol",
    "POL-07": "CH-08/Consent and exceptions",
    "POL-08": "CH-09/Record controls",
    "POL-09": "CH-01/Service scope",
    "POL-10": "CH-02/Clinical ownership",
    "POL-11": "CH-06/Referral criteria",
    "POL-12": "CH-10/Discharge arrangements",
    "POL-13": "CH-10/Follow-up ownership",
    "POL-14": "CH-11/Competency review",
    "POL-15": "CH-12/Clinical governance",
}


def clinician_guidance(assessment, by_id, verified_local, guidance, verified_international):
    """Only use topics that passed this audit, never draft clauses or another profile."""
    profile = assessment.get("service_profile")
    structured = simulation_workflows(profile)
    workflows = {}
    local = {}
    for topic in verified_local:
        chapter, title = topic.split("/", 1)
        section = by_id[chapter]["sections"][title]
        passage = section["passage"]
        local[topic] = passage
        # The checklist is a presentation of the exact reviewed text. Reject
        # extra instructions even if the file changes during the audit.
        workflow = structured.get(passage["id"])
        if workflow and workflow.text() == passage["excerpt"] == passage["procedure"]["action"]:
            workflows[topic] = workflow.model_dump()

    matches = []
    for policy_id, reason in policy_intents(assessment).items():
        topic = TOPICS[policy_id]
        match = {"id": policy_id, "topic": topic, "reason": reason}
        if topic in local:
            passage = local[topic]
            match.update(scope=profile, version=verified_local[topic]["version"])
        elif topic in verified_international:
            passage = guidance[topic]["passage"]
            match["scope"] = "international"
        else:
            matches.append({**match, "scope": "unavailable"})
            continue
        matches.append({**match, "citation": passage["id"], "locator": passage["locator"],
                        "role": passage["procedure"]["role"], "action": passage["procedure"]["action"]})
    return {"matches": matches, "workflows": workflows}
