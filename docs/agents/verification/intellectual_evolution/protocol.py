"""Offline contracts for the existing TEL99 reserved evaluator."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from scripts.agents.automation import agent_academy, benchmark_suite_100

from . import cases

COMMON_SHA_FIELDS = (
    "candidate_sha256", "case_sha256", "model_sha256", "prompt_sha256",
    "options_sha256", "budget_sha256", "context_sha256", "tools_sha256", "verifier_sha256",
)
OBSERVED_STATUSES = {"VERIFIED", "FAILED_VERIFICATION"}
PILOT_CASES = {
    "development": "evidence/a",
    "quant": "audit/a",
    "quality": "plan/a",
    "coordination": "numeric/a",
    "cloud": "numeric/b",
    "security": "plan/b",
    "mobile": "plan/a",
    "documentation": "evidence/b",
    "evaluation": "test-repair/a",
    "market_data": "audit/b",
    "monitoring": "numeric/a",
    "release": "test-repair/b",
}


def seal(value) -> str:
    """Hash canonical JSON data; exclude elapsed time and other mutable metadata."""
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def case_seal(task: str) -> str:
    family, variant = task.split("/")
    return seal({"prompt": cases.prompt(task), "fixture": cases.FAMILIES[family][variant],
                 "grader": hashlib.sha256(Path(cases.__file__).read_bytes()).hexdigest()})


def pilot_plan() -> list[dict]:
    curriculum = agent_academy.audit_12_roles_curriculum()["curriculum"]
    if {entry["role"] for entry in curriculum} != PILOT_CASES.keys():
        raise ValueError("pilot roles differ from the Academy roster")
    return [
        {"role": entry["role"], "agent": entry["name"], "case": PILOT_CASES[entry["role"]],
         "case_sha256": case_seal(PILOT_CASES[entry["role"]]), "order": "AB" if index % 2 == 0 else "BA"}
        for index, entry in enumerate(curriculum)
    ]


def pair_issues(a: dict, b: dict, slot: dict, expected_method: str) -> list[str]:
    """Qualify two first-attempt receipts without interpreting transport failures as scores."""
    issues = []
    for field in COMMON_SHA_FIELDS:
        if not _is_sha(a.get(field)) or a[field] != b.get(field):
            issues.append(field)
    if a.get("case_sha256") != slot["case_sha256"] and "case_sha256" not in issues:
        issues.append("case_sha256")
    for field in ("model", "quantization"):
        if not isinstance(a.get(field), str) or not a[field].strip() or a[field] != b.get(field):
            issues.append(field)
    for field in ("role", "case"):
        if a.get(field) != slot[field] or b.get(field) != slot[field]:
            issues.append(field)
    if a.get("arm") != "A" or b.get("arm") != "B":
        issues.append("arm")
    if slot.get("order") not in {"AB", "BA"} or any(
        type(row.get("ordinal")) is not int or row["ordinal"] != slot["order"].index(arm) + 1
        for arm, row in (("A", a), ("B", b))
    ):
        issues.append("order")
    sessions = (a.get("session"), b.get("session"))
    if any(not isinstance(session, str) or not session.strip() for session in sessions) or sessions[0] == sessions[1]:
        issues.append("session")
    if ("method_sha256" not in a or a["method_sha256"] is not None
            or not _is_sha(expected_method) or b.get("method_sha256") != expected_method):
        issues.append("intervention")
    for arm, row in (("A", a), ("B", b)):
        if (row.get("source") != "live" or row.get("status") not in OBSERVED_STATUSES
                or row.get("transport_complete") is not True or not _is_sha(row.get("response_sha256"))
                or not _is_sha(row.get("verifier_receipt_sha256"))
                or type(row.get("attempt")) is not int or row["attempt"] != 1
                or row.get("first_pass") is not (row["status"] == "VERIFIED")):
            issues.append(f"{arm}:observation")
    return issues


def _is_sha(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def overlap_flags(training: dict[str, str], reserved: dict[str, str]) -> list[dict]:
    """Flag near-verbatim text for the verifier. Semantic review is still required."""
    def tokens(text):
        return re.findall(r"[^\W_]+", text.casefold())

    def passages(words):
        width = 8
        return {tuple(words[index:index + width]) for index in range(len(words) - width + 1)}

    train = {key: (words, passages(words)) for key, text in training.items() if (words := tokens(text))}
    flags = []
    for evaluation_id, text in reserved.items():
        words = tokens(text)
        spans = passages(words)
        for training_id, (other, prior_spans) in train.items():
            kind = "exact" if words == other else "shared_passage" if spans & prior_spans else None
            if kind:
                flags.append({"training": training_id, "reserved": evaluation_id, "kind": kind})
    return flags


def card_inventory(card_path: Path) -> list[dict]:
    cards = []
    sections = re.split(r"^## ", card_path.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]
    for section in sections:
        title, _, detail = section.partition("\n")
        recall = re.search(r"^\*\*Rappel court\.\*\* (.+)$", detail, re.MULTILINE)
        if recall:
            text = recall.group(1)
            if len(text) > 240:
                raise ValueError(f"recall exceeds existing memory budget: {title}")
            cards.append({"title": title, "version": 2, "recall_sha256": seal(text)})
    if len(cards) != len(cases.FAMILIES):
        raise ValueError("the existing five cards must each supply one short recall")
    return [dict(card, family=family) for family, card in zip(cases.FAMILIES, cards)]


def manifest(card_path: Path, *, private_path: Path | None = None) -> dict:
    reserved = [{"id": task, "prompt_sha256": seal(cases.prompt(task)), "case_sha256": case_seal(task)}
              for task in cases.task_ids()]
    private = [] if private_path is None else [
        {"id": row["id"], "seal_sha256": seal(row)} for row in cases.private_cases(private_path)
    ]
    benchmark = benchmark_suite_100.benchmark_manifest()
    return {
        "schema_version": 1,
        "reserved_cases": reserved,
        "private_supplements": private,
        "cases_source_sha256": hashlib.sha256(Path(cases.__file__).read_bytes()).hexdigest(),
        "curriculum_sha256": hashlib.sha256(card_path.read_bytes()).hexdigest(),
        "candidate_cards": card_inventory(card_path),
        "academy_calibration_sha256": seal(agent_academy.CALIBRATION_EXERCISES),
        "benchmark_split_sha256": benchmark["seals_sha256"],
        "pilot": pilot_plan(),
    }
