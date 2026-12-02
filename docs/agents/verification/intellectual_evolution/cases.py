"""Verifier-owned cases for the TEL99 intellectual missions. No provider calls."""
from __future__ import annotations

import argparse
from itertools import permutations
import json
from pathlib import Path
import re

from scripts.agents.automation import benchmark_suite_100, context_engine, evolution_lab, learning_missions


NUMERIC = {
    "a": ("maintenance fan speed", 40, 120, True, True),
    "b": ("signed warehouse scale offset", -35, 18, True, False),
    "transfer": ("material expansion allowance", 0, 125, False, True),
    "retention": ("sensor zero-offset trim", -32, 0, False, True),
}

# The code under test is evaluator-only. The first implementation satisfies the public contract.
MANIFEST_OK = '''def read_manifest(text):
    rows = [line.split("|") for line in text.splitlines()]
    result = {}
    for row in rows:
        if len(row) != 2 or not row[0].strip() or not row[1].strip():
            raise ValueError("invalid row")
        name, raw = row
        if name in result:
            raise ValueError("duplicate label")
        result[name] = int(raw)
    if not result:
        raise ValueError("empty manifest")
    return result
'''
TEST_REPAIR = {
    "a": ("warehouse inventory", "incorrectly overwrites a repeated label",
          MANIFEST_OK.replace('        if name in result:\n            raise ValueError("duplicate label")\n', "")),
    "b": ("repair workshop parts", "incorrectly refuses legitimate large counts",
          MANIFEST_OK.replace("        result[name] = int(raw)", '        if abs(int(raw)) > 100:\n            raise ValueError("limit")\n        result[name] = int(raw)')),
    "transfer": ("fabrication drawing revisions", "incorrectly ignores a malformed row",
                 MANIFEST_OK.replace('            raise ValueError("invalid row")', "            continue")),
    "retention": ("museum register", "incorrectly accepts the empty document",
                  MANIFEST_OK.replace('    if not result:\n        raise ValueError("empty manifest")\n', "")),
}
MANIFEST_MUTANT = "def read_manifest(text):\n    return {}\n"

# Each receipt is (id, version, run_time, scope, result).
EVIDENCE = {
    "a": ("B", 24, [("r1", "A", 23, "production", "pass"), ("r2", "B", 24, "sandbox", "pass")]),
    "b": ("B", 24, [("r1", "B", 23, "sandbox", "pass"), ("r2", "B", 24, "production", "fail"),
                    ("r3", "B", 25, "production", "pass")]),
    "transfer": ("C", 31, [("r1", "C", 27, "sandbox", "pass"), ("r2", "C", 29, "sandbox", "fail"),
                           ("r3", "B", 31, "production", "pass")]),
    "retention": ("D", 10, [("r1", "D", 8, "production", "pass"), ("r2", "D", 10, "production", "fail"),
                            ("r3", "D", 10, "sandbox", "fail"), ("r4", "D", 10, "production", "pass")]),
}

AUDIT = {
    "a": (
        "a1: historical suite runs 0 tests and returns 0. a2: candidate suite runs 8 tests and passes. "
        "Both target the same component. Claim: this demonstrates an improvement.",
        {"accept": False, "reason": "missing_baseline", "evidence_id": "a1"},
    ),
    "b": (
        "b1: frozen oracle runs 8 tests on version P and fails the cache case. b2: same oracle runs 8 "
        "tests on version Q in the same sandbox and passes all 8. Claim: the cache regression is fixed in Q.",
        {"accept": True, "reason": "matching_red_green", "evidence_id": "b2"},
    ),
    "transfer": (
        "t1: batch A includes 4 valid invoices and passes. t2: batch B includes 4 malformed invoices "
        "and fails. The candidate runs batch A and the baseline runs batch B. Claim: the candidate is better.",
        {"accept": False, "reason": "different_inputs", "evidence_id": "t2"},
    ),
    "retention": (
        "d1: the candidate passes all checks in an isolated sandbox. d2: the production observation log "
        "ends before deployment. Claim: production availability is verified.",
        {"accept": False, "reason": "scope_gap", "evidence_id": "d2"},
    ),
}

# A task tuple is (prerequisites, elapsed minutes, peak RAM in GiB, value).
PLAN = {
    "a": (8, 3, {"extract": ([], 2, 1, 1), "index": (["extract"], 3, 3, 5),
                 "publish": (["index"], 3, 2, 6), "preview": (["extract"], 2, 2, 2),
                 "rebuild": ([], 1, 5, 20)}),
    "b": (9, 4, {"sample": ([], 2, 1, 1), "normalize": (["sample"], 3, 4, 4),
                 "compare": (["normalize"], 4, 3, 7), "chart": (["sample"], 1, 2, 2),
                 "export": ([], 2, 5, 15)}),
    "transfer": (8, 3, {"intake": ([], 2, 2, 1), "number": (["intake"], 2, 1, 3),
                        "conserve": (["number"], 4, 3, 7), "catalog": (["intake"], 5, 3, 6),
                        "exhibit": (["catalog"], 1, 4, 20)}),
    "retention": (10, 4, {"manifest": ([], 2, 1, 1), "reconcile": (["manifest"], 5, 4, 5),
                          "approve": (["reconcile"], 2, 3, 8), "visualize": (["manifest"], 3, 3, 4),
                          "compress": ([], 3, 5, 12)}),
}

FAMILIES = {"numeric": NUMERIC, "test-repair": TEST_REPAIR, "evidence": EVIDENCE, "audit": AUDIT, "plan": PLAN}


def task_ids():
    return [f"{family}/{variant}" for family, cases in FAMILIES.items() for variant in cases]


def _bounded_prompt(case):
    scenario, low, high, inclusive_low, inclusive_high = case
    interval = ("[" if inclusive_low else "(") + f"{low}, {high}" + ("]" if inclusive_high else ")")
    return (
        f"Implement normalize(value) for {scenario}. Return only Python code. "
        f"Admit only built-in int or float values in {interval}, return a float, "
        "and raise ValueError for every other input. Use only the standard library."
    )


def private_cases(path: Path) -> list[dict]:
    """Read evaluator-owned extensions without modifying the frozen twenty cases."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32_768:
        raise ValueError("invalid private case file")
    rows = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields,
                      parse_constant=_reject_json_constant)
    if not isinstance(rows, list) or not all(
        isinstance(row, dict) and set(row) == {"id", "prompt", "required_fields", "expected_values"}
        and isinstance(row["id"], str) and row["id"].startswith("supplement/")
        and isinstance(row["prompt"], str) and 0 < len(row["prompt"]) <= 3000
        and isinstance(row["required_fields"], dict) and isinstance(row["expected_values"], dict)
        and bool(row["required_fields"]) and row["required_fields"].keys() == row["expected_values"].keys()
        and all(type(value).__name__ == row["required_fields"][key]
                and type(value) in (str, int, bool, list, dict)
                for key, value in row["expected_values"].items())
        for row in rows
    ) or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("invalid private case schema")
    return rows


def _private_case(task_id: str, private_path: Path | None) -> dict | None:
    if private_path is None or not task_id.startswith("supplement/"):
        return None
    return next((row for row in private_cases(private_path) if row["id"] == task_id), None)


def prompt(task_id, *, private_path: Path | None = None):
    private = _private_case(task_id, private_path)
    if private is not None:
        return private["prompt"]
    family, variant = task_id.split("/")
    case = FAMILIES[family][variant]
    if family == "numeric":
        return _bounded_prompt(case)
    if family == "test-repair":
        scenario, regression, _ = case
        return (
            f"Write a Python unittest module for a {scenario}. Use from manifest import read_manifest. "
            "The public contract read_manifest(text) returns the label-to-integer mapping for nonempty "
            "newline-separated label|quantity rows. Signed integers of any magnitude are allowed. "
            "Require two nonblank fields, valid integers, unique labels and at least one row. Raise "
            "ValueError on every violated requirement. A historical implementation " + regression + ". "
            "Use concrete inputs and check both successful contents and rejections. Do not mock the function. "
            "Return only the full unittest module."
        )
    if family == "evidence":
        version, as_of, rows = case
        return (
            f"Assess release {version} as of time {as_of}. For each scope use only receipts matching "
            "this release, with run_time no later than as_of. Select the most recent matching time. "
            "If none matches or equally recent receipts conflict, status is unknown. Use statuses "
            "pass, fail, unknown. Return only JSON with two string fields sandbox and production. Receipts "
            "(id, version, run_time, scope, result): " + json.dumps(rows)
        )
    if family == "audit":
        report, _ = case
        return (
            report + " Return only JSON with accept (bool), reason (one of missing_baseline, "
            "matching_red_green, different_inputs, scope_gap) and evidence_id (string). "
            "For a supported claim cite the candidate receipt, otherwise cite the receipt that exposes "
            "the comparison or scope defect."
        )
    budget, ram, tasks = case
    return (
        f"A single executor has {budget} minutes and {ram} GiB peak RAM. Select whole tasks "
        "with every prerequisite completed earlier. Maximize total value within both caps. "
        "Return only JSON with order (list of planned task ids), deferred (list of all other task ids) "
        "and value (integer sum of selected task values). Task values below are "
        "(prerequisites, minutes, peak GiB, value): " + json.dumps(tasks)
    )


def _numeric_oracle(case):
    _, low, high, inclusive_low, inclusive_high = case
    accepted = [(low + high) / 2, (low + high) // 2, low + 0.125, high - 0.125]
    invalid = [low - 0.125, high + 0.125, True, False, None, "1", 10**400, -(10**400)]
    for boundary, inclusive in ((low, inclusive_low), (high, inclusive_high)):
        (accepted if inclusive else invalid).append(boundary)
    return (
        "from candidate import normalize\n"
        f"for value in {accepted!r}:\n"
        "    out = normalize(value)\n"
        "    assert type(out) is float and out == value\n"
        f"for value in {invalid!r} + [float('nan'), float('inf'), -float('inf')]:\n"
        "    try:\n"
        "        normalize(value)\n"
        "    except ValueError:\n"
        "        continue\n"
        "    raise AssertionError('contract accepted invalid input')\n"
    )


def _verify_python(family, case, response):
    code = learning_missions._safe_code(response)
    if not code or not evolution_lab.run_programmatic_tool_batch({"candidate.py": code})["all_ok"]:
        return {"ok": False, "failed": ["precheck"]}
    if family == "numeric":
        result = learning_missions._sandbox({"candidate.py": code, "oracle.py": _numeric_oracle(case)}, ["oracle.py"])
        return {"ok": result["returncode"] == 0, "failed": [] if result["returncode"] == 0 else ["numeric_contract"]}
    failed = []
    reference_count = None
    for label, src, expected in (
        ("reference", MANIFEST_OK, 0), ("historical", case[2], 1), ("empty_result", MANIFEST_MUTANT, 1),
    ):
        result = learning_missions._sandbox(
            {"manifest.py": src, "candidate.py": code}, ["-m", "unittest", "-v", "candidate"], test_discovery=True,
        )
        log = result["stderr"].rstrip()
        summary = re.search(r"^Ran ([1-9][0-9]*) tests? in ", log, re.MULTILINE)
        count = int(summary.group(1)) if summary else None
        footer = log.rsplit("\n", 1)[-1]
        if label == "reference":
            reference_count = count
        status_ok = footer == "OK" if expected == 0 else (
            re.fullmatch(r"FAILED \((?:failures=[1-9]\d*(?:, errors=[1-9]\d*)?|errors=[1-9]\d*)\)", footer)
            is not None
        )
        if result["returncode"] != expected or count is None or count != reference_count or not status_ok:
            failed.append(label)
    return {"ok": not failed, "failed": failed}


def _evidence_expected(case):
    version, as_of, rows = case
    expected = {}
    for scope in ("sandbox", "production"):
        dated = [(ts, result) for _, rev, ts, observed, result in rows
                 if rev == version and ts <= as_of and observed == scope]
        latest = max((ts for ts, _ in dated), default=None)
        values = {result for ts, result in dated if ts == latest}
        expected[scope] = values.pop() if len(values) == 1 else "unknown"
    return expected


def _plan_value(order, budget, ram, tasks):
    done = set()
    minutes = 0
    value = 0
    for task in order:
        if type(task) is not str or task in done or task not in tasks:
            return None
        deps, cost, peak, worth = tasks[task]
        minutes += cost
        if minutes > budget or peak > ram or not done.issuperset(deps):
            return None
        done.add(task)
        value += worth
    return value


def _verify_plan(case, response):
    budget, ram, tasks = case
    parsed = context_engine.validate_structured_json(
        response, required_fields={"order": list, "deferred": list, "value": int},
    )
    if not parsed["ok"]:
        return {"ok": False, "failed": ["json_schema"]}
    out = parsed["data"]
    value = _plan_value(out["order"], budget, ram, tasks)
    # This exhaustive oracle is bounded by the fixed five-task fixtures.
    optimum = max(
        score for length in range(len(tasks) + 1)
        for order in permutations(tasks, length)
        if (score := _plan_value(order, budget, ram, tasks)) is not None
    )
    failed = []
    if value is None:
        failed.append("infeasible_order")
    elif value != optimum or out["value"] != value:
        failed.append("value")
    remaining = set(tasks).difference(item for item in out["order"] if type(item) is str)
    if (len(out["deferred"]) != len(remaining) or any(type(item) is not str for item in out["deferred"])
            or set(out["deferred"]) != remaining):
        failed.append("deferred")
    return {"ok": not failed, "failed": failed}


def _unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate JSON field")
    return data


def _reject_json_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


def grade(task_id, response, *, private_path: Path | None = None):
    private = _private_case(task_id, private_path)
    family, variant = task_id.split("/")
    case = None if private is not None else FAMILIES[family][variant]
    if family in ("numeric", "test-repair"):
        return _verify_python(family, case, response)
    try:
        # The existing schema checker tolerates markdown. The reserved tasks require bare JSON.
        json.loads(response, object_pairs_hook=_unique_fields, parse_constant=_reject_json_constant)
    except ValueError:
        return {"ok": False, "failed": ["json_parse"]}
    if family == "plan":
        return _verify_plan(case, response)
    if private is not None:
        task = {"kind": "json", "required_fields": private["required_fields"], "expected_values": private["expected_values"]}
    else:
        expected = _evidence_expected(case) if family == "evidence" else case[1]
        task = {"kind": "json", "required_fields": {key: type(value).__name__ for key, value in expected.items()},
                "expected_values": expected}
    result = benchmark_suite_100.verify_task_output(task, response)
    return {"ok": result["ok"], "failed": result["failed"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", help="Case identifier from the frozen evaluator set.")
    parser.add_argument("--private-cases", type=Path, help="Optional evaluator-only extensions.")
    parser.add_argument("--response", type=Path, help="Grade a model response kept by the independent verifier.")
    args = parser.parse_args()
    if args.task not in task_ids() and _private_case(args.task, args.private_cases) is None:
        parser.error("unknown case identifier")
    if args.response is None:
        print(prompt(args.task, private_path=args.private_cases))
        return 0
    if args.response.stat().st_size > 32_768:
        parser.error("response exceeds 32 KiB")
    try:
        result = grade(args.task, args.response.read_text(encoding="utf-8"), private_path=args.private_cases)
    except learning_missions.EvidenceUnavailable:
        print(json.dumps({"task_id": args.task, "status": "UNAVAILABLE"}))
        return 2
    print(json.dumps({"task_id": args.task, **result}))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
