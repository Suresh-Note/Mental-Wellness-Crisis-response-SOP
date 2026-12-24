"""Select consultation tasks locally. Only fixed topic labels can enter the writer's brief."""

import re


def policy_intents(assessment):
    """Order specific tasks before broad concerns, without counting repeated keywords."""
    text = re.sub(r"[\s‐‑–—-]+", " ", assessment["text"].casefold())
    concerns = set(assessment["concerns"])

    def mentions(pattern):
        return bool(re.search(r"\b(?:" + pattern + r")\b", text))

    handover = mentions(r"handover|hand over|handoff|hand off|receiving team|transfer of care|"
                        r"transfer (?:the |a )?(?:person|patient|client)|transfer responsibility")
    emergency = assessment["urgent"] or mentions(
        r"emergency (?:route|number|response|contact|transfer|services|handover)|ambulance|urgent transfer"
    )
    if emergency:
        # Never bury urgent procedures under routine follow-up or administrative tasks.
        tasks = {"POL-03": "Emergency assistance"}
        if handover or mentions(r"transfers?|transferr\w+"):
            tasks["POL-04"] = "Emergency transfer and acceptance"
        return tasks

    tasks = {}
    if mentions(r"miss(?:ed|ing|es) (?:\w+ ){0,3}(?:appointment|check in|follow up|call)|"
                r"(?:patient|person|client) (?:\w+ ){0,3}(?:unreachable|not responding|not answering)|"
                r"(?:cannot|can't|unable to) reach (?:the |my )?(?:patient|person|client)"):
        tasks["POL-02"] = "Missed contact"
    if mentions(r"on call|after hours|out of hours|night shift|duty rota|shift cover|backup clinician"):
        tasks["POL-01"] = "After-hours cover"
    if mentions(r"physical (?:symptoms?|concerns?|complaints?)|chest pain|dizz\w+|faint\w*|"
                r"breathless\w*|difficulty breathing|medical assessment|palpitations?|headaches?"):
        tasks["POL-05"] = "Physical symptoms and medical assessment"

    records = mentions(r"(?:clinical|medical|patient|consultation|session|therapy|health|counsell?ing) "
                       r"(?:files?|records?|notes?)|(?:my|their|these|the) (?:records?|notes?)|"
                       r"record (?:retention|access|correction)|(?:retain|access|correct|delete|store|amend)"
                       r" (?:\w+ ){0,3}(?:records?|notes?)")
    sharing = mentions(r"consent|disclos\w*|confidential\w*|permission|release information|"
                       r"(?:share|sharing|releasing) (?:\w+ ){0,3}(?:records?|notes?|details|information|data)")
    if sharing or ("Privacy" in concerns and not records) or (
        records and mentions(r"family|parents?|employer|partner|relative|spouse|who can|who may")
    ):
        tasks["POL-07"] = "Consent and limits on sharing"
    if records or "Incident reporting" in concerns:
        tasks["POL-08"] = "Record access and handling"
    if mentions(r"(?:sop|policy|procedure|protocol|document) (?:version|review|approval|update|change)\w*|"
                r"(?:approv\w*|revis\w*|review\w*|updat\w*|publish\w*) (?:\w+ ){0,3}(?:sop|policy|protocol)|"
                r"clinical governance|superseded (?:copy|version)"):
        tasks["POL-15"] = "Procedure review and approval"
    if "Training" in concerns or mentions(r"competenc\w*|staff training|training (?:exercise|supervision)|"
                                           r"train (?:new )?(?:staff|clinicians)|refresher training"):
        tasks["POL-14"] = "Staff competence and supervision"
    if concerns & {"Medication", "Professional boundaries"} or mentions(
        r"scope of (?:service|practice)|clinical scope|who (?:may|can) prescribe|professional boundaries"
    ):
        tasks["POL-09"] = "Professional scope"
    if mentions(r"discharg\w*|leaving care|end of care"):
        tasks["POL-12"] = "Discharge arrangements"
    if "Referral" in concerns or mentions(r"refer(?:ral|red|ring|rals)?|specialist appointment"):
        tasks["POL-11"] = "Referral options and acceptance"
    if handover or ("Handover" in concerns and "POL-01" not in tasks) or mentions(
        r"clinical ownership|responsible clinician|who (?:takes over|is responsible for care)"
    ):
        tasks["POL-10"] = "Handover of responsibility"
    if mentions(r"initial assessment|clinical assessment|assessment protocol|intake interview"):
        tasks["POL-06"] = "Assessment and goals"
    if "Follow-up" in concerns or "POL-12" in tasks or mentions(r"follow up|check in|next appointment"):
        tasks["POL-13"] = "Follow-up arrangements"
    if concerns & {"Sleep", "Stress", "Concentration", "Mood", "Anxiety", "Grief", "Social connection",
                   "Difficult emotions", "Distressing memories", "Clinical questions", "Supporting someone"}:
        tasks.setdefault("POL-06", "Daily impact and priorities")
        tasks.setdefault("POL-13", "Progress and follow-up")
    return dict(list(tasks.items())[:3])
