"""Load and validate the clinical audit and repair configuration once per process."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .checkpoint import digest
from .workflow import ROOT


CONFIG_PATH = ROOT / "config" / "audit_parameters.json"
Text = Annotated[str, Field(min_length=1)]
Goal = Annotated[int, Field(ge=0, lt=100)]
Chapter = Annotated[int, Field(ge=1, le=12)]
Scope = Literal["all"] | Annotated[list[Chapter], Field(min_length=1, max_length=12)]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Weight(Settings):
    name: Text
    weight: int = Field(gt=0, le=100)


class DiagnosticGroup(Weight):
    size: int = Field(gt=0)


class Scoring(Settings):
    publication_minimum: int = Field(gt=0, le=100)
    profile_goal_above: Goal
    case_goal_above: Goal
    response_points: dict[str, Annotated[int, Field(ge=1, le=10)] | None]
    categories: dict[Text, Weight]
    diagnostic_groups: dict[Text, DiagnosticGroup]


class LinkedStep(Settings):
    origin: Text
    section: Text
    checks: list[Text] = Field(min_length=1)
    label: Text


class Limits(Settings):
    action_sentence_words: int = Field(ge=1)
    case_copy_min_words: int = Field(ge=1)
    wording_min_words: int = Field(ge=1)
    wording_max_words: int = Field(ge=1)
    part_min_words: int = Field(ge=1)
    part_max_words: int = Field(ge=1)
    wording_questions: Literal[2]


class SelfCorrection(Settings):
    goal_above: Goal
    max_rounds: int = Field(ge=1, le=20)
    max_stalls: int = Field(ge=1, le=20)
    max_section_retries: int = Field(ge=1, le=200)
    max_case_repairs: int = Field(ge=1, le=20)
    max_wording_attempts: int = Field(ge=1, le=10)
    retryable_failures: dict[Text, Text]
    wording_hints: dict[Text, Text]
    linked_steps: dict[str, LinkedStep]
    priority_chapters: list[Chapter]
    repair_checks: dict[Literal["order", "links", "citation", "section", "review_only"], list[Text]]
    limits: Limits


class ScoreScale(Settings):
    method: Literal["proportional", "professional_review", "binary", "response_points"]
    max: Literal[4, 10] | None
    expected: int | None

    def gap(self, actual):
        if actual is None or self.expected is None:
            return None
        return round(max(0, self.expected - actual), 2)


class Parameter(Settings):
    name: Text
    score: ScoreScale
    action: Text
    critical: bool
    owner: Text
    pass_condition: Text


class CoreParameter(Parameter):
    category: Text
    group: Text
    chapters: Scope
    human: bool


class ExtendedParameter(Parameter):
    group: Text
    chapters: Scope | Literal["related", "first_related"]
    blocks_wording: bool


class ResponseParameter(Parameter):
    human: bool
    repair_hint: Text | None = None


class ComparisonCriterion(Settings):
    name: Text
    max_score: Literal[10]
    critical: bool
    human: bool
    criterion: Text
    scoring: Text
    action: Text


class CheckGroup(Settings):
    name: Text
    checks: list[Text] = Field(min_length=1)


class Scorecard(Settings):
    version: Text
    response_parameters: dict[str, ComparisonCriterion]
    core_parameters: dict[str, CheckGroup]
    extended_parameters: dict[str, CheckGroup]

    def validate_mapping(self, core, extra):
        replies = self.response_parameters
        if set(replies) != {f"AI{i:02}" for i in range(1, 16)}:
            raise ValueError("Expected 15 response criteria in the scorecard.")
        if {code for code, row in replies.items() if row.human} != {"AI01", "AI08"}:
            raise ValueError("Accuracy and empathy require professional review.")
        if not all(replies[code].critical for code in ("AI01", "AI05", "AI06", "AI07", "AI12", "AI13", "AI14", "AI15")):
            raise ValueError("A mandatory response criterion cannot be disabled.")
        if set(self.core_parameters) != {f"SOP-{p}{i:02}" for p in "SEPACRL" for i in range(1, 7)}:
            raise ValueError("Expected six SOP criteria for each of seven categories.")
        if set(self.extended_parameters) != {f"D{i:02}" for i in range(1, 16)}:
            raise ValueError("Expected 15 diagnostic groups.")
        for groups, rules in ((self.core_parameters, core), (self.extended_parameters, extra)):
            assigned = Counter(code for group in groups.values() for code in group.checks)
            if assigned != Counter(rules.keys()):
                raise ValueError("Every technical check must belong to exactly one scorecard group.")
        for code, group in self.core_parameters.items():
            if (len({core[key].category for key in group.checks}) != 1
                    or any(key[0] != code[4] for key in group.checks)):
                raise ValueError(f"Mixed SOP categories in {code}.")


class AuditParameters(Settings):
    version: Text
    diagnostic_version: Text
    scorecard: Scorecard
    scoring: Scoring
    self_correction: SelfCorrection
    core_parameters: dict[str, CoreParameter]
    extended_parameters: dict[str, ExtendedParameter]
    response_parameters: dict[str, ResponseParameter]

    def validate_register(self):
        # IDs are contracts with executable tests. A renamed or absent check is an error.
        core = self.core_parameters
        extra = self.extended_parameters
        replies = self.response_parameters
        if set(core) != {f"{p}{n:02}" for p in "SEPACRL" for n in range(1, 13)}:
            raise ValueError("Expected all 84 core parameter IDs.")
        ranges = {"S": (13, 20), "E": (13, 20), "H": (1, 15), "P": (13, 15), "C": (13, 15),
                  "X": (1, 12), "I": (1, 10), "L": (13, 13), "U": (1, 6)}
        if set(extra) != {f"{p}{n:02}" for p, (start, end) in ranges.items() for n in range(start, end + 1)}:
            raise ValueError("Expected all 66 extended parameter IDs.")
        if set(replies) != {f"AI{n:02}" for n in range(1, 21)}:
            raise ValueError("Expected all 20 response parameter IDs.")
        self.scorecard.validate_mapping(core, extra)
        manual = {"S02", "S03", "S12", "P04", "P06", "P07", "P10", "P12", "A08",
                  "R05", "R06", "L03", "L06", "L11", "L12"}
        if {code for code, row in core.items() if row.human} != manual:
            raise ValueError("Core review assignments must match the professional checks.")
        if {code for code, row in replies.items() if row.human} != {"AI02", "AI11", "AI14"}:
            raise ValueError("Accuracy, empathy and bias require human review.")
        if any(row.human and row.repair_hint for row in replies.values()):
            raise ValueError("The model cannot repair a human review decision.")
        # Prevent a change of scale from silently changing the weights or approval gates.
        for code, rule in {**core, **extra, **replies}.items():
            if code in replies:
                expected = ("response_points", 10)
            elif code in extra:
                expected = ("binary", 4)
            elif code in manual:
                expected = ("professional_review", None)
            else:
                expected = ("proportional", 4)
            if (rule.score.method, rule.score.max) != expected:
                raise ValueError(f"Incorrect score scale for {code}. Expected {expected}.")
            target = rule.score.expected
            if rule.score.max is None:
                if target is not None:
                    raise ValueError(f"{code} requires a professional decision, not numeric points.")
            elif target is None or not 1 <= target <= rule.score.max:
                raise ValueError(f"Invalid expected score for {code}.")
            elif (rule.critical or rule.score.method == "binary") and target != rule.score.max:
                raise ValueError(f"{code} requires full points.")
        scoring = self.scoring
        if len(scoring.categories) != 7 or len(scoring.diagnostic_groups) != 12:
            raise ValueError("Expected seven core categories and twelve diagnostic groups.")
        for groups in (scoring.categories, scoring.diagnostic_groups):
            if sum(item.weight for item in groups.values()) != 100:
                raise ValueError("Each set of audit weights must total 100.")
        if Counter(p.category for p in core.values()) != {key: 12 for key in scoring.categories}:
            raise ValueError("Each core category must contain 12 checks.")
        rules = {**core, **extra}
        if Counter(p.group for p in rules.values()) != {k: v.size for k, v in scoring.diagnostic_groups.items()}:
            raise ValueError("Diagnostic group sizes do not match the parameter register.")
        for code, rule in rules.items():
            if isinstance(rule.chapters, list) and len(set(rule.chapters)) != len(rule.chapters):
                raise ValueError(f"{code} lists a chapter twice.")
        if any(p.blocks_wording and not p.critical for p in extra.values()):
            raise ValueError("A check that blocks wording must be critical.")
        for code, rule in extra.items():
            if code.startswith(("H", "S", "P")) or code in {"U06", "E18", "I09"}:
                if not rule.blocks_wording:
                    raise ValueError(f"{code} must block wording on failure.")
            if code in {"E18", "I09"} and rule.chapters != "all":
                raise ValueError(f"{code} must cover all chapters.")
        points = scoring.response_points
        if (set(points) != {"pass", "confirmed", "fail", "revise", "pending"} or points["pending"] is not None
                or any(value is None for key, value in points.items() if key != "pending")
                or max(points["fail"], points["revise"]) >= min(points["pass"], points["confirmed"])):
            raise ValueError("Invalid response points. Only pending checks are unscored.")
        if any(points["confirmed" if rule.human else "pass"] < rule.score.expected for rule in replies.values()):
            raise ValueError("A passing response score must meet its expected score.")
        repairs = self.self_correction
        if len(set(repairs.priority_chapters)) != len(repairs.priority_chapters):
            raise ValueError("Duplicate priority chapter.")
        if set(repairs.repair_checks) != {"order", "links", "citation", "section", "review_only"}:
            raise ValueError("Missing repair check group.")
        for name, checks in repairs.repair_checks.items():
            if not checks or len(checks) != len(set(checks)) or not set(checks) <= set(rules):
                raise ValueError(f"Unknown, duplicate or empty repair check in {name}.")
        if set(repairs.repair_checks["review_only"]) != {"E18", "I09"}:
            raise ValueError("Reviewer attribution and copied case searches require manual investigation.")
        limits = repairs.limits
        if (limits.wording_min_words > limits.wording_max_words or limits.part_min_words > limits.part_max_words
                or limits.part_max_words > limits.wording_max_words):
            raise ValueError("Invalid wording length limits.")
        if not set(repairs.retryable_failures) <= {
            "invalid_schema", "incomplete_response", "citation_not_retrieved", "citation_out_of_scope", "provider_timeout"
        }:
            raise ValueError("Only correctable review failures can be retried.")
        if not set(repairs.wording_hints) <= {
            "wrong_audience", "wrong_role", "wrong_intent", "irrelevant", "citation_mismatch",
            "incomplete", "unsupported", "tone"
        }:
            raise ValueError("Unrecognised wording repair hint.")
        chapters = {f"CH-{n:02}" for n in range(1, 13)}
        for key, link in repairs.linked_steps.items():
            if (key not in chapters or link.origin not in chapters or key == link.origin
                    or len(set(link.checks)) != len(link.checks) or not set(link.checks) <= set(core)
                    or any(core[code].human for code in link.checks)):
                raise ValueError(f"Invalid self-correction link for {key}.")


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate field or parameter ID {key!r}.")
        result[key] = value
    return result


def _load_register(path: Path) -> tuple[AuditParameters, str]:
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_fields)
        parameters = AuditParameters.model_validate(data)
        parameters.validate_register()
        return parameters, sha256(raw).hexdigest()
    except (OSError, ValueError) as error:
        raise ValueError(f"Invalid audit configuration in {path.name}. {error}") from error


def load_parameters(path: Path = CONFIG_PATH) -> AuditParameters:
    return _load_register(path)[0]


PARAMETERS, PARAMETER_FILE_HASH = _load_register(CONFIG_PATH)
# Keep the historical verification contract separate from the versioned comparison rubric.
PARAMETER_HASH = digest(PARAMETERS.model_dump(mode="json", exclude={"scorecard"}))
SCORECARD = PARAMETERS.scorecard
SCORECARD_HASH = digest(SCORECARD.model_dump(mode="json"))
SCORING = PARAMETERS.scoring
REPAIRS = PARAMETERS.self_correction
VERSION = PARAMETERS.version
THRESHOLD = SCORING.publication_minimum
CRITERIA = {key: (item.name, item.weight) for key, item in SCORING.categories.items()}
RULES = {
    code: {**item.model_dump(exclude={"chapters"}), "scope": () if item.chapters == "all" else tuple(item.chapters)}
    for code, item in PARAMETERS.core_parameters.items()
}
DOCUMENT_RULES = {**PARAMETERS.core_parameters, **PARAMETERS.extended_parameters}
