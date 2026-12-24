"""Explicit local policy profiles. All comparisons and retrieval stay on this device."""

from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re
from typing import Literal

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from .agents.compliance import clinical_inputs
from .agents.safety import flags
from .checkpoint import digest
from .evidence_trace import POLICY_SUPPORT
from .international import policy_drafts
from .models import Passage, Record, Source
from .providers.mock import MockProvider
from .retrieval import PassageIndex
from .validation import PLACEHOLDER, evidence_filter, valid_evidence
from .workflow import read, review_section


class DirectoryReview(Record):
    """Approval-bound reference to a local directory. No contact numbers in the prompt."""
    reference: str = Field(pattern=r"^[A-Z][A-Z0-9_-]{2,63}$")
    checked_on: date
    expires_on: date
    primary_checked: bool
    backup_checked: bool


class PolicyEntry(Record):
    topic: str
    version: str = Field(min_length=1)
    approval: str = Field(min_length=1)
    approved_on: date
    source: Source
    passage: Passage
    directory_review: DirectoryReview | None = None


class PolicyWorkflow(Record):
    """A fictional procedure compiles to one exact, independently pinned passage."""
    when: str
    steps: list[str] = Field(min_length=3, max_length=6)
    exception: str
    record: str
    complete_when: str

    @model_validator(mode="after")
    def check_instructions(self):
        lines = self.instructions()
        if (len(set(lines)) != len(lines)
                or any(len(line.split()) < 4 or not line.endswith(".") for line in lines)):
            raise ValueError("Provide distinct, complete instructions for each policy stage.")
        return self

    def instructions(self):
        return [self.when, *self.steps, self.exception, self.record, self.complete_when]

    def text(self):
        return " ".join(self.instructions())


def sample_workflows():
    return TypeAdapter(dict[str, PolicyWorkflow]).validate_python(read("config/service_policy_samples.json"))


class DraftClause(Record):
    """A local proposal has no source, approval date or admissible passage."""
    status: Literal["draft"]
    topic: str
    id: str
    title: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    proposal: str = Field(min_length=1)

    @model_validator(mode="after")
    def plain_text(self):
        for text in (self.title, self.owner, self.proposal):
            if flags(text) or PLACEHOLDER.search(text) or re.search(r"[<>\[\]\x00-\x1f]", text):
                raise ValueError("Use non-identifying plain text in draft clauses.")
        return self


class ApprovalRegister(Record):
    organisation: str | None = Field(min_length=2)
    jurisdiction: str | None = Field(min_length=2)
    approved: dict[str, str]

    @model_validator(mode="after")
    def require_authority_for_approvals(self):
        if self.approved and not (self.organisation and self.jurisdiction):
            raise ValueError("Set the issuing organisation and jurisdiction before registering approvals.")
        return self


REGISTER_ENTRIES = TypeAdapter(list[DraftClause | PolicyEntry])
POLICIES = Path("policies")
SIMULATIONS = {
    "training": ("SIM-", "willow.example.invalid"),
    "sample": ("SAMPLE-", "harbour.example.invalid"),
}


def initialise_policies():
    """Create missing files only. Existing drafts and decisions belong to the service."""
    plan, _, _ = clinical_inputs()
    templates = policy_drafts(plan)
    samples = sample_workflows()
    if set(samples) != {d["id"] for d in templates.values()}:
        raise ValueError("Supply one sample per local policy.")
    drafts = []
    for topic, template in templates.items():
        draft = DraftClause(status="draft", topic=topic, id=template["id"], title=template["title"],
                            owner=template["owner"], proposal=samples[template["id"]].text())
        drafts.append(draft.model_dump())
    empty = ApprovalRegister(organisation=None, jurisdiction=None, approved={})
    POLICIES.mkdir(exist_ok=True)
    for name, content in (("register.json", drafts), ("approvals.json", empty.model_dump())):
        path = POLICIES / name
        try:
            with path.open("x", encoding="utf-8") as stream:
                json.dump(content, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
            print(f"Created {path}")
        except FileExistsError:
            if not path.is_file():
                raise
            print(f"Kept existing {path}")
    print("No approvals were granted. Run python -m sop_pipeline policy-check to review the register.")


def _local_approvals():
    """A sample override may supply checksums only for the simulated profile."""
    data = json.loads((POLICIES / "approvals.json").read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected an approval register object.")
    if data.get("profile") == "sample":
        data.pop("profile")
        register = ApprovalRegister.model_validate(data)
        if not register.organisation or not register.jurisdiction:
            raise ValueError("The sample register needs a fictional organisation and jurisdiction.")
        return "sample", register.model_dump()
    return "organisation", data


def consultation_defaults():
    """Only an explicitly marked sample file can opt new web consultations into simulation."""
    try:
        mode, register = _local_approvals()
    except (OSError, ValueError):
        return {"profile": "international"}
    if mode == "sample":
        return {"profile": "sample", "issuer": register["organisation"]}
    return {"profile": "international"}


def _sample_organisation():
    """Replay bundled examples against independent, fixed fixture checksums."""
    register = read("config/sample_organisation_approvals.json")
    if (POLICIES / "approvals.json").is_file():
        profile, local = _local_approvals()
        if profile == "sample":
            register = local
    samples = sample_workflows()
    if not isinstance(samples, dict) or not isinstance(register, dict):
        raise ValueError("Invalid sample organisation data.")
    rows = []
    for topic, template in read("config/service_policy_drafts.json").items():
        key = template["id"]
        if key not in samples:
            continue
        clause = samples[key].text()
        source_id = f"SAMPLE-{key}"
        rows.append({
            "topic": topic, "version": "2.0", "approval": f"Fictional exercise record {key}",
            "approved_on": "2026-01-02",
            "source": {
                "id": source_id, "authority": register["organisation"],
                "title": f"Simulation only - {template['title']} v2.0",
                "date": "2026-01-01", "valid_until": "2030-12-31",
                "jurisdiction": register["jurisdiction"],
                "url": f"https://harbour.example.invalid/exercise/{key}",
            },
            "passage": {
                "id": source_id + "-CLAUSE", "source_id": source_id,
                "locator": f"Section {int(key.split('-')[-1])}, paragraph 1",
                "excerpt": clause, "procedure": {"role": template["owner"], "action": clause},
            },
        })
    return rows, register


def training_policies():
    rows = read("data/sources/policy_training.json")
    workflows = {}
    for row in rows:
        passage = row["passage"]
        workflow = PolicyWorkflow.model_validate(passage.pop("workflow"))
        passage["excerpt"] = passage["procedure"]["action"] = workflow.text()
        workflows[passage["id"]] = workflow
    return rows, workflows


def simulation_workflows(profile):
    if profile == "sample":
        return {f"SAMPLE-{key}-CLAUSE": flow for key, flow in sample_workflows().items()}
    if profile == "training":
        return training_policies()[1]
    return {}


def load_policy_files(profile):
    if profile == "sample":
        return _sample_organisation()
    if profile == "training":
        return training_policies()[0], read("config/policy_training_approvals.json")
    if profile != "organisation":
        raise ValueError("Unknown service profile.")
    try:
        rows = json.loads((POLICIES / "register.json").read_text(encoding="utf-8-sig"))
        mode, approvals = _local_approvals()
        if mode == "sample":
            approvals = ApprovalRegister(organisation=None, jurisdiction=None, approved={}).model_dump()
        return rows, approvals
    except FileNotFoundError as error:
        raise ValueError("Missing policies/register.json or policies/approvals.json. Run python -m sop_pipeline policy-init.") from error
    except (OSError, ValueError) as error:
        raise ValueError("Check file access and JSON in policies/register.json and policies/approvals.json.") from error


def approved_entry(entry, register, profile):
    source, p = entry.source, entry.passage
    prefix, simulated_host = SIMULATIONS.get(profile, ("ORG-", None))
    host = source.url.host or ""
    if entry.directory_review and entry.topic != "CH-05/Emergency route":
        return False
    if profile == "organisation" and entry.topic == "CH-05/Emergency route":
        review = entry.directory_review
        if (not review or not review.primary_checked or not review.backup_checked
                or not source.date <= review.checked_on <= entry.approved_on <= date.today() <= review.expires_on
                or PLACEHOLDER.search(review.reference)):
            return False
    if (not p.procedure or not source.valid_until or not source.date <= entry.approved_on <= date.today()
            or source.authority != register.organisation or source.jurisdiction != register.jurisdiction
            or source.url.scheme != "https" or source.url.username or source.url.password or source.url.query
            or (simulated_host and host != simulated_host)
            or (not simulated_host and host.rstrip(".").endswith((".invalid", ".example", ".test", ".localhost")))
            or not re.fullmatch(prefix + r"[A-Z0-9-]{2,60}", source.id)
            or p.source_id != source.id or p.id != source.id + "-CLAUSE"
            or not re.search(r"\b(section|clause|page|paragraph|annex)\s+\S", p.locator, re.I)
            or entry.version not in source.title or p.procedure.action != p.excerpt):
        return False
    text = " ".join([source.authority, source.title, source.jurisdiction, entry.approval, entry.version,
                     p.locator, p.excerpt, p.procedure.role])
    return (not flags(text) and not PLACEHOLDER.search(text) and not re.search(r"[<>\[\]\x00-\x1f]", text)
            and "routine referral first" not in text.lower()
            and (profile in SIMULATIONS or not re.search(r"\b(fictional|synthetic|simulation|training only)\b", text, re.I))
            and register.approved.get(entry.topic) == digest(entry.model_dump(mode="json", exclude_defaults=True)))


def service_inputs(profile=None):
    """Rebuild the allowlist on each audit. A changed clause loses its approval."""
    plan, sources, corpus = clinical_inputs()
    if profile:
        _apply_register(profile, plan, sources, corpus)
    return plan, sources, corpus


def _apply_register(profile, plan, sources, corpus):
    raw, approvals = load_policy_files(profile)
    try:
        register = ApprovalRegister.model_validate(approvals)
        items = REGISTER_ENTRIES.validate_python(raw)
    except ValidationError:
        raise ValueError("Invalid policy register schema. Check the source and approval files.") from None
    rows = {f"{spec['id']}/{row['title']}": row for spec in plan for row in spec["sections"]
            if row.get("institutional")}
    entries = [item for item in items if isinstance(item, PolicyEntry)]
    drafts = [item for item in items if isinstance(item, DraftClause)]
    if (not set(register.approved).issubset(rows)
            or len({item.topic for item in items}) != len(items)
            or any(item.topic not in rows for item in items)
            or len({entry.source.id for entry in entries}) != len(entries)
            or any(entry.source.id in sources for entry in entries)):
        raise ValueError("Policy topics and document IDs must be unique and match the service plan.")
    if drafts:
        templates = policy_drafts(plan)
        for draft in drafts:
            if (profile != "organisation" or draft.id != templates[draft.topic]["id"]
                    or draft.topic in register.approved):
                raise ValueError("Drafts must match their policy ID and cannot have approval entries.")
            rows[draft.topic]["local_draft"] = draft.model_dump(include={"id", "title", "owner", "proposal"})
    local_sources = {entry.source.id: entry.source for entry in entries}
    _, rejected = evidence_filter([entry.passage for entry in entries if entry.passage.procedure], local_sources)
    for entry in entries:
        row, source, passage = rows[entry.topic], entry.source, entry.passage
        if not approved_entry(entry, register, profile):
            row["withheld"] = "policy_not_verified"
        elif passage.id in rejected:
            row["withheld"] = rejected[passage.id]
        else:
            sources[source.id] = source
            corpus[passage.id] = passage
            row.update(citation=passage.id, jurisdiction=register.jurisdiction,
                       policy={"version": entry.version, "approval": entry.approval,
                               "approved_on": entry.approved_on.isoformat()})
            if entry.topic == "CH-05/Emergency route":
                row["policy"]["directory"] = ("simulation" if profile in SIMULATIONS else
                                               digest(entry.directory_review.model_dump(mode="json")))
    return rows, {entry.topic: entry for entry in entries}


def organisation_status():
    """Only expose counts to the configuration endpoint."""
    if not all((POLICIES / name).is_file() for name in ("register.json", "approvals.json")):
        return {"state": "missing"}
    try:
        rows, _ = _apply_register("organisation", *clinical_inputs())
    except (ValueError, OSError):
        return {"state": "invalid"}
    return {"state": "loaded", "total": len(rows),
            "drafts": sum("local_draft" in row for row in rows.values()),
            "verified": sum("policy" in row for row in rows.values())}


def policy_check():
    """Print candidate digests and decisions. Never write the approval register."""
    rows, entries = _apply_register("organisation", *clinical_inputs())
    if _local_approvals()[0] == "sample":
        sample, _ = _apply_register("sample", *clinical_inputs())
        matched = sum("policy" in row for row in sample.values())
        print(f"Simulation only · {matched} of {len(sample)} sample clauses matched. Local approvals are separate.")
    ready = 0
    for topic, row in rows.items():
        if draft := row.get("local_draft"):
            print(f"draft · {draft['id']} · {topic} · {draft['owner']} · awaiting approved evidence")
            continue
        if topic not in entries:
            print(f"missing · {topic}")
            continue
        pin = digest(entries[topic].model_dump(mode="json", exclude_defaults=True))
        status = "matched" if row.get("policy") else row.get("withheld", "unverified")
        ready += int(status == "matched")
        print(f"{status} · {topic} · {pin}")
    print(f"{ready} of {len(rows)} local clauses matched. No approvals have been changed.")
    return ready == len(rows)


def retrieve_policies(plan, sources, corpus):
    """Use an isolated index. A provider never receives local policy text."""
    rows = [(spec, row) for spec in plan for row in spec["sections"]
            if row.get("institutional") and row["citation"] in corpus]
    if not rows:
        return {}
    policies = {}
    with closing(PassageIndex([corpus[row["citation"]] for _, row in rows], include_actions=True)) as index:
        for spec, row in rows:
            title, citation = row["title"], row["citation"]
            reviewer = MockProvider({title: {
                "citation": citation, "queries": [citation],
                "supported_reason": POLICY_SUPPORT,
                "rejected_reason": "The approved local clause could not be verified.",
            }})
            context = {"clinical": True, "question": row["question"], "jurisdiction": row["jurisdiction"]}
            section = review_section(reviewer, title, spec, context, {**read("config/rubric.json"), "max_retries": 0},
                                     {"initial_query": citation}, sources, index, {citation})
            if section.get("passage"):
                last = section["attempts"][-1]
                last.update(reviewed_by="policy_register", policy=row["policy"])
                section["follow_up"] = row["follow_up"]
            if valid_evidence(section, row, corpus, sources):
                policies[spec["id"], title] = section
    return policies
