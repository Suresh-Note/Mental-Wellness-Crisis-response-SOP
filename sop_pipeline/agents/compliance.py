"""Admit international guidance only. A service policy is always a local review item."""

from ..checkpoint import digest
from ..models import Procedure
from ..validation import evidence_filter, validate_corpus
from ..workflow import load_corpus, read
from .safety import flags


def clinical_inputs():
    plan = read("config/clinical_manual.json")
    if [c["id"] for c in plan] != [f"CH-{i:02}" for i in range(1, 13)]:
        raise ValueError("The clinical manual must contain CH-01 through CH-12 in order.")
    service = read("config/clinical_service.json")
    if service["jurisdiction"] != "International guidance" or service["approved_source_ids"]:
        raise ValueError("This profile accepts international guidance only.")
    guidance = service["guidance"]
    sources, passages = load_corpus(())
    available = {}
    for item in passages:
        if item.id not in guidance:
            continue
        entry = guidance[item.id]
        role, action = entry["role"], entry["action"]
        source = sources[item.source_id]
        identity = [source.model_dump(mode="json", exclude_defaults=True), item.id, item.locator,
                    item.excerpt, role, action]
        if (source.id != entry["source_id"] or source.jurisdiction != service["jurisdiction"]
                or not source.authority.startswith("World Health Organization")
                or digest(identity) != entry["sha256"]
                or flags(action) or flags(role)):
            continue
        available[item.id] = item.model_copy(update={"procedure": Procedure(role=role, action=action)})
    validate_corpus(list(available.values()), sources)
    eligible, withheld = evidence_filter(available.values(), sources)
    corpus = {p.id: p for p in eligible}
    for spec in plan:
        for row in spec["sections"]:
            if row.get("institutional"):
                if row["citation"] is not None:
                    raise ValueError("Local rules cannot be approved in international mode.")
            elif row["citation"] not in corpus:
                row["withheld"] = withheld.get(row["citation"], "missing_or_out_of_scope")
    return plan, sources, corpus
