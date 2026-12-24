"""Render a completed run and publish all four reports together."""

import json
import hashlib
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from urllib.parse import quote
from uuid import uuid4

from .run_store import archive_bundle, database, database_path, read_bundle, verify_bundle
from .response_audit import format_target
from .chapter_responses import PARAGRAPHS, local_points
from .context_audit import format_context


def chapter_summary(audit, chapter_id):
    outcomes = audit["by_chapter"][chapter_id]
    return " · ".join(
        f"{check['name']} {item['passed']}/{item['total']}"
        for check in audit["checks"]
        if (item := outcomes[check["id"]])["total"]
    )


def verified_guidance(result):
    """Only export reference steps independently checked against this run's register."""
    scope = result.get("audit", {}).get("international", {})
    return {key: result["international_guidance"][key] for key in scope.get("verified_topics", [])}


def reading_guide(guide):
    if guide["status"] != "ready":
        return ["Plain-language guide withheld. Verify this chapter and its evidence first."]
    lines = [f"### Plain-language guide · {guide['word_count']} words"]
    groups = guide.get("points") or local_points(guide["paragraphs"])
    if guide.get("origin") == "llm":
        lines.append(f"AI draft · {guide['writer']} · Automated review by {guide['reviewer']}. Professional review required.")
    else:
        lines.append("Local guide · " + guide.get("fallback_reason", "prepared offline").replace("_", " "))
    for name in ("case", "purpose", "example", "review"):
        heading = "For this question" if name == "case" else PARAGRAPHS[name]
        lines.append(f"**{heading}**")
        if name == "case" and guide.get("case_lead"):
            lines.append(guide["case_lead"])
        lines.append("\n".join(f"- {item}" for item in groups[name]))
    links = [f"[{pid}](references.md#passage-{pid})" for pid in guide["citations"]]
    return lines + ["Related procedures · " + " · ".join(links)]


def _manual_section(section):
    """Copy only the displayed decision and its evidence, never the attempt history."""
    return {field: section[field] for field in ("question", "status", "staff_response", "passage", "source")
            if field in section}


def manual_json(result):
    """Collect all chapters of the reviewed web view, independent of the selected tab or filter."""
    audit = result.get("audit", {})
    international = audit.get("international", {})
    current = result["current"]
    guidance = verified_guidance(result) if current else {}
    workflows = audit.get("policy_guidance", {}).get("workflows", {}) if current else {}
    chapters = []
    for chapter in result["chapters"]:
        key = chapter["chapter_id"]
        guide = international.get("chapter_responses", {}).get(key) if current else None
        sections = []
        for title, row in chapter["sections"].items():
            topic = f"{key}/{title}"
            section = {"title": title, **_manual_section(row)}
            if topic in guidance:
                section["international_guidance"] = _manual_section(guidance[topic])
            if not row.get("passage"):
                if topic in guidance:
                    section["status"] = "pending"
                section["follow_up"] = row.get("follow_up") or [
                    "A reviewer needs to confirm this item against an approved source."
                ]
            elif topic in workflows:
                section["workflow"] = workflows[topic]
            if topic in audit.get("policy_drafts", {}):
                section["policy_draft"] = audit["policy_drafts"][topic]
            sections.append(section)
        chapters.append({
            "chapter_id": key,
            "title": chapter["chapter"]["title"],
            "description": chapter["scenario"]["description"],
            "scores": {
                "international": international.get("chapter_scores", {}).get(key),
                "service": audit.get("chapter_scores", {}).get(key),
            },
            "reading_guide": guide if guide and guide.get("status") == "ready" else {"status": "withheld"},
            "review_prompt": chapter.get("review_prompt"),
            "linked_step": audit.get("verified_steps", {}).get(key),
            "sections": sections,
        })
    return {
        "schema_version": 1,
        "run_id": result["run_id"],
        "created_at": result["created_at"],
        "title": result["title"],
        "document_state": result.get("document_state", "draft"),
        "service_profile": result["consultation"].get("service_profile", "international"),
        "scope_description": result.get("scope_description"),
        "safety_notice": result.get("safety_notice"),
        "current": current,
        "professional_review": audit.get("approval", "pending"),
        "publication": audit.get("publication", "blocked") if current else "blocked",
        "chapter_count": len(chapters),
        "chapters": chapters,
    }


def policy_match_lines(result):
    matches = result.get("audit", {}).get("policy_guidance", {}).get("matches", [])
    if not matches:
        return []
    lines = ["### Procedures for the clinician",
             "These matches are for professional review. See the named sections below for the full procedure."]
    for item in matches:
        label = f"**{item['reason']}** · {item['topic']}"
        if item["scope"] == "unavailable":
            lines.append(f"- {label} · No verified procedure. Refer to the policy owner.")
            continue
        scope = {"sample": "Fictional organisation", "training": "Fictional training clinic",
                 "organisation": "Verified local clause",
                 "international": "International guidance only. Confirm the local procedure"}[item["scope"]]
        pid = item["citation"]
        lines.append(f"- {label} · {scope} · {item['role']} · "
                     f"[{pid}](references.md#passage-{pid}) · {item['locator']}")
    return lines


def render_manual(result):
    complete = "chapters" in result
    chapters = result["chapters"] if complete else [result]
    title = result["title"] if complete else result["chapter"]["title"]
    guidance = verified_guidance(result)
    guides = result.get("audit", {}).get("international", {}).get("chapter_responses", {})
    lines = [
        f"# {title}",
        "Draft for human review",
        f"Evidence status: {result['status']}",
        "Scope: " + result.get("scope_description", "synthetic scenarios for care handoffs at mental health establishments in India."),
        "Refer unresolved sections to the service owner for an authoritative source and review.",
    ]
    if result.get("case") == "clinical-manual":
        if parent := result.get("replayed_from"):
            lines.append(f"Offline re-audit of saved decisions from `{parent}`. No new model request.")
        if scope := result.get("audit", {}).get("international"):
            profile = result["audit"].get("profile_score", {})
            label = "Simulated service audit" if profile.get("simulated") else "Official service audit"
            lines.extend([
                f"International SOP {scope['score']}/100. {label} {result['audit']['score']}/100.",
                "International procedures are adaptations checked against the source register. "
                "Review any local policy gaps with the service owner.",
            ])
            if profile:
                if profile.get("issuer"):
                    lines.append(f"Fictional issuer · {profile['issuer']}")
                lines.append(f"{profile['label']} · {profile['score']}/100. "
                             f"Target above {profile['goal_above']} · {'met' if profile['target_met'] else 'held'}. "
                             f"Evidence matched {profile['matched']}/{profile['total']}.")
        consultation = result["consultation"]
        if consultation["urgent"]:
            from .agents.consultation import EMERGENCY
            lines.append(f"**Immediate safety** — {EMERGENCY}")
        lines.extend(["## Consultation draft", f"Reviewing role · {consultation['role']}",
                      "Synthetic account. Professional review required before sharing.",
                      "Reported topics · " + (", ".join(consultation["concerns"]) or "Clarify with the person")])
        if target := result.get("audit", {}).get("response_target"):
            lines.append(format_target(target))
        if context := consultation.get("request_context"):
            lines.append(f"Request · {context['intent'].capitalize()} · Audience · {context['audience']} · "
                         f"Support for · {context['recipient']} ({context['scope']})")
        if (route := consultation.get("routing")) and route["chapter"]:
            lines.append(f"Start with {route['chapter']} · {route['topic']} · {route['method']} routing")
        if not consultation["urgent"]:
            lines.append(consultation["focus"])
            questions = result["response"].get("questions") if response_visible(result) else None
            lines.extend(f"- {q}" for q in (questions or consultation["questions"]))
        if response_visible(result):
            lines.extend(["### Suggested wording for review", result["response"]["opening"]])
            lines.extend(f"- {item['text']} [{item['citation']}](references.md#passage-{item['citation']})"
                         for item in result["response"]["suggestions"])
        else:
            lines.append("Suggested wording withheld pending response checks.")
        lines.extend(policy_match_lines(result))
        if case := result.get("audit", {}).get("context"):
            lines.extend(["### Case SOP · for professional review", format_context(case)])
            if response_visible(result):
                for step in case["steps"]:
                    pid = step["citation"]
                    lines.append(f"- **{step['chapter']} · {step['label']}** {step['action']} "
                                 f"[{pid}](references.md#passage-{pid})")
                    if step["question"]:
                        lines.append(f"  Discussion prompt · {step['question']}")
            lines.append("Only the complete service audit controls publication.")
    for chapter in chapters:
        if complete:
            prefix = chapter["chapter_id"] + " · " if result["case"] == "clinical-manual" else ""
            lines.append(f"## {prefix}{chapter['chapter']['title']}")
        lines.append(chapter["scenario"]["description"])
        if guide := guides.get(chapter.get("chapter_id")):
            lines.extend(reading_guide(guide))
        if prompt := chapter.get("review_prompt"):
            lines.append(f"**Review question · {prompt['owner']}**  \n{prompt['question']}")
        if step := result.get("audit", {}).get("verified_steps", {}).get(chapter.get("chapter_id")):
            citation = step["citation"]
            lines.extend([f"### {step['label']} · see {step['origin']} / {step['section']}",
                          f"**{step['role']}.** {step['action']} [{citation}](references.md#passage-{citation})"])
        for section_number, (section_title, section) in enumerate(chapter["sections"].items(), 1):
            level = "###" if complete else "##"
            lines.append(f"{level} {section_title}")
            if step := guidance.get(f"{chapter.get('chapter_id')}/{section_title}"):
                p = step["passage"]
                action = p["procedure"]
                lines.extend([
                    f"**International guidance** · {step['question']}",
                    f"**{action['role']}.** {action['action']} [{p['id']}](references.md#passage-{p['id']})",
                    f"> {p['excerpt']}",
                    "**Local policy**" if section.get("passage") else "**Local policy required**",
                ])
            lines.append(section["question"])
            passage = section["passage"]
            if section.get("staff_response"):
                lines.append(f"**Staff response:** “{section['staff_response']}”")
            if not passage:
                lines.append("Unresolved. Supporting evidence is required.")
                if section.get("follow_up"):
                    lines.append("**Reviewer follow-up**")
                    lines.append("\n".join(f"{n}. {step}" for n, step in enumerate(section["follow_up"], 1)))
                topic = f"{chapter.get('chapter_id')}/{section_title}"
                if draft := result.get("audit", {}).get("policy_drafts", {}).get(topic):
                    lines.extend([
                        f"**{draft['id']} · {draft['title']} · Draft only, no local approval**",
                        draft["proposal"],
                        f"**Proposed owner** · {draft['owner']}",
                        f"**Required evidence** · {draft['evidence']}",
                        f"**Verification exercise** · {draft['test']}",
                    ])
                continue
            procedure = passage["procedure"]
            passage_id = passage["id"]
            anchor = quote(f"passage-{passage_id}", safe="")
            reference = f"[{passage_id}](references.md#{anchor})"
            topic = f"{chapter.get('chapter_id')}/{section_title}"
            workflows = result.get("audit", {}).get("policy_guidance", {}).get("workflows", {})
            if flow := workflows.get(topic):
                lines.extend([f"**Fictional exercise** · {procedure['role']} · {reference}", flow["when"],
                              "\n".join(f"{n}. {step}" for n, step in enumerate(flow["steps"], 1)),
                              f"**If the plan changes** · {flow['exception']}",
                              f"**Record** · {flow['record']}",
                              f"**Completion check** · {flow['complete_when']}"])
            else:
                lines.append(f"{section_number}. **{procedure['role']}.** {procedure['action']} {reference}")
            if procedure["action"] != passage["excerpt"]:
                lines.append(f"> {passage['excerpt']}")
    if result.get("audit"):
        lines.append(f"Audit {result['audit']['score']}/100. Publication {result['audit']['publication']}.")
    if result.get("scope_description"):
        lines.append("## Review result")
        lines.append("Needs human review before use.")
        lines.extend(f"- Open item: {question}" for question in result["unresolved_claims"])
    return "\n\n".join(lines) + "\n"


def render_references(result):
    references = {}
    chapters = result.get("chapters", [result])
    sections = [section for chapter in chapters for section in chapter["sections"].values()]
    for section in [*sections, *verified_guidance(result).values()]:
        passage = section["passage"]
        if not passage:
            continue
        source = section["source"]
        passage_id = passage["id"]
        anchor = escape(f"passage-{passage_id}", quote=True)
        source_link = (f"Bundled fictional policy: `{source['url']}`\n\n> {passage['excerpt']}"
                       if source["id"].startswith("SIM-") else f"[Source]({source['url']})")
        references[passage_id] = (
            f'<a name="{anchor}"></a>\n\n'
            f"## {passage_id}\n\n"
            f"{source['authority']}. {source['title']}. "
            f"{source['date']}. {source['jurisdiction']}. {passage['locator']}. "
            f"{source_link}"
        )
    reference = "\n\n".join(references.values()) or "No passage was accepted."
    return f"# References\n\n{reference}\n"


def response_visible(result):
    checks = result.get("audit", {}).get("response_checks", [])
    target = result.get("audit", {}).get("response_target")
    return (len(checks) == 20 and (not target or target["target_met"])
            and result["audit"]["approval"] in {"pending", "attested"}
            and not result["audit"].get("verification", {}).get("integrity_failures")
            and not any(c["critical"] and c["status"] == "fail" for c in checks))


def render_evidence(result):
    lines = ["# Evidence report", "", f"Status: {result['status']}"]
    lines.extend(policy_match_lines(result))
    if case := result.get("audit", {}).get("context"):
        lines.extend(["", "## Case SOP audit", "", format_context(case)])
        if case["score"] is not None:
            lines.append(f"Selected chapters {case['chapter_score']}/100 × {case['covered']}/{case['required']} verified steps.")
        for change in case["rounds"]:
            lines.append(f"- {change['before']} → {change['after']} · Linked " + ", ".join(change["added"]))
        for step in case["steps"]:
            lines.append(f"- {step['chapter']} / {step['section']} · {step['citation']} · {step['origin']}")
        lines.extend(f"- Missing evidence · {pid}" for pid in case["missing"])
        lines.extend(f"- Remaining finding · {name}" for name in case["limitations"])
    if route := result.get("consultation", {}).get("routing"):
        lines.extend(["", "## Consultation routing", "",
                      f"Method · {route['method']} · {route['topic'] or 'Clarification needed'}",
                      f"Starting chapter · {route['chapter'] or 'Unassigned'}"])
    if context := result.get("consultation", {}).get("request_context"):
        lines.extend(["", "## Response evidence", "",
                      f"Task · {context['intent']} · Audience · {context['audience']} · "
                      f"Recipient · {context['recipient']} · Setting · {context['setting']}"])
        for search in result.get("audit", {}).get("response_search", []):
            found = "Matched" if search["found"] else "Missing"
            lines.append(f"- {found} · {search['required']} · Query `{search['query']}` · "
                         f"Ranked matches · {', '.join(search['matches']) or 'None'}")
    if trace := result.get("wording_review"):
        for batch in result.get("evidence_batches", []):
            if batch.get("cache_hits"):
                lines.append(f"Reused {batch['cache_hits']} positive evidence decisions. Local checks repeated.")
                continue
            lines.append(f"Evidence batch · {batch['validated']} of {batch['requested']} decisions validated")
        lines.extend(["", "## Consultation wording", "", f"Outcome: {trace['status']}"])
        if cycle := trace.get("cycle"):
            def grade_label(key):
                value = cycle.get(key)
                return "unscored" if value is None else f"{value:g}/100"

            lines.extend([
                f"Mode · {cycle['mode']} · {cycle['repairs']} repairs · {cycle['stop']}",
                f"First reply · {grade_label('initial_score')} · Best attempt · {grade_label('best_score')}",
                f"Retained reply · {grade_label('retained_score')} · Target above {cycle['goal_above']}",
                "Attempt grades are provisional. Only retained wording can be reviewed for use.",
            ])
        if trace.get("retry_after") is not None:
            lines.append(f"Provider retry delay: {trace['retry_after']} seconds.")
        for attempt in trace["attempts"]:
            issues = ", ".join(attempt["issues"]) or "passed automated checks"
            score = f" · Guard {attempt['score']}/100" if attempt.get("score") is not None else ""
            if attempt.get("reply_score") is not None:
                score += f" · Reply {attempt['reply_score']}/100"
            lines.append(f"- Attempt {attempt['number']}{score} · {issues}")
            if attempt.get("repaired_suggestion"):
                lines.append(f"  - Targeted suggestion {attempt['repaired_suggestion']}. Full reply screened again.")
            if attempt.get("skipped_review"):
                lines.append(f"  - Model review skipped · {attempt['skipped_review']}")
            for code, finding in {**attempt.get("reply_feedback", {}), **attempt.get("feedback", {})}.items():
                lines.append(f"  - {code} · {finding['reason']} {finding['corrective_action']}")
        if response_visible(result):
            lines.extend(f"- {s['citation']} · {s['text']}" for s in result["response"]["suggestions"])
    if usage := result.get("api_usage"):
        lines.extend(["", "## Model usage", "",
                      f"{usage['requests']} HTTP calls including {usage['retries']} retries. "
                      f"{usage['unmetered']} calls without reported token counts.",
                      "Costs are estimates. Missing counts are excluded. Times exclude quota waits.", "",
                      "| Step | Model | Result | Input | Output | Total | Est. USD | ms |",
                      "|---|---|---|---:|---:|---:|---:|---:|"])
        for call in usage["calls"]:
            columns = ("role", "model", "status", "input_tokens", "output_tokens", "total_tokens",
                       "estimated_usd", "elapsed_ms")
            lines.append("| " + " | ".join(str(call[k]) if call.get(k) is not None else "—" for k in columns) + " |")
    if audit := result.get("audit"):
        service = audit.get("service", {})
        if service:
            lines.extend(["", "## Service policy register", "", result["scope_description"]])
            for topic, policy in service["verified"].items():
                lines.append(f"- {topic} · v{policy['version']} · {policy['approval']} · {policy['approved_on']}")
        if repair := audit.get("topic_repair"):
            final_score = audit["response_target"]["score"]
            final_checks = "Final checks unscored." if final_score is None else f"Final checks {final_score}/100."
            lines.extend(["", "## Topic repair", "",
                          f"Initial checks {repair['initial']['score']}/100. {final_checks}",
                          "Matched topics · " + (", ".join(repair["topics"]) or "Clarification required")])
        if scope := audit.get("international"):
            lines.extend(["", f"## International SOP · {scope['score']}/100", "",
                          "The same 84 parameters apply to the international procedures. "
                          "Only the separate service audit controls publication.",
                          f"Local policy questions still open · {service.get('open', scope['local_questions'])}"])
            for group in scope["checks"]:
                lines.append(f"- {group['name']} · {group['earned']}/{group['weight']}")
            for item in scope["details"]:
                if item["points"] is not None and item["points"] < 4:
                    lines.append(f"- {item['chapter']}/{item['id']} · {item['name']} · {item['reason']}")
            for key, step in verified_guidance(result).items():
                lines.extend(["", f"### {key} · deterministic reference check", "", step["question"]])
                lines.extend(render_attempt(1, step["attempts"][0], "####"))
            lines.extend(["", "## Local policy checklist", "",
                          "Unapproved proposals earn no points. For each policy collect its issuer, exact clause, "
                          "version, effective and review dates, approval record and controlled document link."])
            for key, draft in audit["policy_drafts"].items():
                lines.extend(["", f"### {draft['id']} · {key}", "", f"- Proposed owner · {draft['owner']}",
                              f"- Unapproved draft · {draft['proposal']}",
                              f"- Evidence · {draft['evidence']}", f"- Test · {draft['test']}",
                              f"- Related checks · {', '.join(draft['checks'])}"])
        lines.extend(["", f"## Publication audit · {audit['score']}/100", "",
                      f"Publication {audit['publication']}. Threshold {audit['threshold']}/100."])
        if parameters := result.get("audit_parameters_sha256"):
            if file_hash := result.get("audit_parameters_file_sha256"):
                lines.append(f"Audit parameters · {audit['version']} · Validated rules excluding scorecard · SHA-256 {parameters}")
                lines.append(f"Original config/audit_parameters.json file · SHA-256 {file_hash}")
            else:
                lines.append(f"Audit parameters · {audit['version']} · SHA-256 {parameters}")
        if diagnostic := audit.get("extended"):
            status = audit["verification"]["status"].replace("_", " ")
            lines.extend(["", f"## Independent verification · {status}", "",
                          f"{len(audit['mandatory_failures'])} mandatory findings remain. "
                          f"The repair target requires an official score above {audit['verification']['goal_above']} "
                          "and all mandatory checks.",
                          "", f"### 150 diagnostic parameters · {diagnostic['score']}/100", "",
                          f"{diagnostic['applicable']} of {diagnostic['maximum']} chapter checks apply. "
                          "This score is separate from the official rubric."])
            for group in diagnostic["groups"]:
                lines.append(f"- {group['name']} · {group['earned']}/{group['weight']} · "
                             f"{group['failed']} below full points · {group['pending']} pending")
            lines.extend(["", "### Additional diagnostic findings", ""])
            official_ids = {row["id"] for row in audit["details"]}
            for row in diagnostic["details"]:
                if row["id"] not in official_ids and row["points"] != 4:
                    rule = diagnostic["catalog"][row["id"]]
                    lines.append(f"- {row['chapter']}/{row['id']} · {rule['name']} · {row['reason']} "
                                 f"{rule['owner']} — {rule['action']}")
        if review := result.get("action_review"):
            lines.extend(["", "## Automatic repairs", "",
                          f"Goal above {review['goal_above']}/100. Started at {review['initial_score']:g}. "
                          f"Finished at {audit['score']:g}. {review['stop']}."])
            for i, batch in enumerate(review["rounds"], 1):
                decision = "Kept" if batch["retained"] else "Discarded"
                lines.extend(["", f"### Round {i} · {batch['before']:g} → {batch['after']:g} · {decision}"])
                for task in batch["actions"]:
                    lines.append(f"- {task['chapter']} / {task['section']} · {task['outcome']} · {task['action']}")
                    for code, reason in task.get("causes", {}).items():
                        lines.append(f"  - {code} · {reason}")
                    if task.get("after_text"):
                        lines.append(f"  - Before · {task['before_text']}")
                        lines.append(f"  - After · {task['after_text']}")
                    if ref := task.get("evidence"):
                        lines.append(f"  - Evidence {ref['kind']} · {ref['source']} · {ref['id']} · {ref['locator']}")
                for issue in batch.get("new_critical", []):
                    lines.append(f"- New critical finding · {issue}")
                if lost := batch.get("regressed"):
                    lines.append(f"- Previous draft kept. Checks that lost points · {', '.join(lost)}")
            lines.extend(["", f"### Open actions ({len(review['remaining'])})"])
            for task in review["remaining"]:
                lines.append(f"- {task['chapter']} / {task['section']} · {task['reason']} · {task['action']}")
            lines.extend(["", "## Category scores", ""])
        for check in audit["checks"]:
            lines.append(f"- {check['name']}: {check['earned']}/{check['weight']}")
            lines.extend(f"  - Review: {reason}" for reason in check["failures"])
        if "response_checks" in audit:
            from .response_audit import RESPONSE_POINTS, format_response_score, response_result, response_score
            score = response_score(audit["response_checks"])
            lines.extend(["", "## Publication blockers", *(f"- {r}" for r in audit["critical_failures"])])
            lines.extend(["", f"Professional review · {audit['approval']}", "## Response checks"])
            if target := audit.get("response_target"):
                lines.append(format_target(target))
            lines.append(f"Average {format_response_score(score)} · {score['scored']} checks scored · {score['pending']} pending")
            for row in audit["response_checks"]:
                task = "" if row["status"] == "not_evaluated" or RESPONSE_POINTS[row["status"]] == 10 else f" — {row['action']}"
                lines.append(f"- {row['id']} · {row['name']} · {response_result(row['status'], row['points'])}{task}")
            lines.extend(["", "## Chapter findings", "Only applicable checks are listed. Pending checks are unscored."])
            for row in audit["details"]:
                mark = "pending" if row["points"] is None else f"{row['points']}/4"
                lines.append(f"- {row['chapter']}/{row['id']} · {row['name']} · {mark} · {row['reason']} "
                             f"{row['owner']} — {row['action']}")
    if result.get("review_decision"):
        lines.extend(["", f"Review decision: {result['review_decision']}"])
    complete = "chapters" in result
    for chapter in result.get("chapters", [result]):
        if complete:
            lines.extend(["", f"## {chapter['chapter']['title']}"])
            if audit and "by_chapter" in audit:
                lines.extend(["", chapter_summary(audit, chapter["chapter_id"])])
        section_level = "###" if complete else "##"
        attempt_level = "####" if complete else "###"
        for title, section in chapter["sections"].items():
            lines.extend([
                "",
                f"{section_level} {title}",
                "",
                section["question"],
                "",
                f"- Status: {section['status']}",
                f"- Retries: {section['retry_count']}",
            ])
            for number, attempt in enumerate(section["attempts"], 1):
                lines.extend(render_attempt(number, attempt, attempt_level))
            if section.get("failure_code"):
                lines.append(f"- Processing failure: {section['failure_code']}")
    return "\n".join(lines) + "\n"


def render_attempt(number, attempt, level):
    lines = ["", f"{level} Attempt {number}", "", f"Query: {attempt['query']}", ""]
    if attempt["matches"]:
        lines.append("Retrieved passages")
        lines.append("")
        for passage in attempt["matches"]:
            lines.append(
                f"- {passage['id']} | {passage['source_id']} | "
                f"{passage['locator']} | {passage['excerpt']}"
            )
    elif attempt.get("withheld_passages"):
        lines.append("No eligible passages were retrieved.")
    else:
        lines.append("No passages retrieved.")
    if attempt.get("withheld_passages"):
        lines.extend([
            "", "Withheld passages", "",
            *(f"- {passage_id}: {reason}" for passage_id, reason in attempt["withheld_passages"].items()),
        ])
    decision = "Accepted" if attempt["accepted"] else "Rejected"
    procedure = attempt["procedure"]
    lines.extend([
        "",
        f"- Source excerpt: {attempt['claim'] or 'None'}",
        f"- Proposed action: {procedure['action'] if procedure else 'None'}",
        f"- Proposed citation: {attempt['citation'] or 'None'}",
        f"- Workflow decision: {decision}",
        f"- Reason: {attempt['reason']}",
    ])
    if attempt.get("reviewed_by") == "agent" and attempt["review"]["reason"] != attempt["reason"]:
        lines.append(f"- Reviewer feedback: {attempt['review']['reason']}")
    return lines


def verify_reports(directory: Path) -> None:
    """Check the three exported documents against a retained review summary."""
    verify_bundle(read_bundle(directory))


def export(result, output: Path, *, run_id=None) -> Path:
    if result.get("generation_only") and result.get("publication_requested"):
        raise ValueError("Generation-only drafts require an audit before publication")
    if result.get("case") == "clinical-manual":
        from .clinical_audit import audit_clinical
        result = dict(result)
        result.pop("audit", None)
        if not result.get("generation_only"):
            result["audit"] = audit_clinical(result)
    checkpoint_id = run_id
    run_id = run_id or f"{result['case']}-{uuid4().hex}"
    target = output / run_id
    if target.exists():
        bundle = read_bundle(target)
        summary = verify_bundle(bundle)
        if summary.get("run_id") != run_id or any(summary.get(k) != v for k, v in result.items()):
            raise ValueError("Existing report does not match checkpoint")
        with database(output) as connection:
            archive_bundle(connection, run_id, bundle)
        return target
    created_at = datetime.now(timezone.utc).isoformat()
    if checkpoint_id and database_path(output).is_file():
        with database(output) as connection:
            row = connection.execute("SELECT created_at FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row:
                created_at = row["created_at"]
    result = {
        **result,
        "report_schema_version": 1,
        "run_id": run_id,
        "created_at": created_at,
        "document_state": "draft",
    }
    files = {
        "sop_manual.md": render_manual(result),
        "references.md": render_references(result),
        "evidence_report.md": render_evidence(result),
    }
    result["report_sha256"] = {
        name: hashlib.sha256(content.encode("utf-8")).hexdigest()
        for name, content in files.items()
    }
    files["review_summary.json"] = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    output.mkdir(parents=True, exist_ok=True)
    stage = Path(mkdtemp(prefix=run_id + "-", suffix=".partial", dir=output))
    try:
        for name, content in files.items():
            (stage / name).write_bytes(content.encode("utf-8"))
        with database(output) as connection:
            archive_bundle(connection, run_id, read_bundle(stage))
            stage.rename(target)
    finally:
        if stage.exists():
            rmtree(stage)
    return target
