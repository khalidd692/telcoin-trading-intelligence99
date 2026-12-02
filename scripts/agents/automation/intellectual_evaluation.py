"""Reserved TEL99 Academy exercises. Providers and state directories are supplied by the verifier."""
from __future__ import annotations

import json
from pathlib import Path
import random
import time

from scripts.agents.automation import agent_academy, evolution_lab, learning_missions as missions, metacognition


FAMILIES = ("transfer", "test_repair", "evidence", "audit", "plan")
CSV_REFERENCE = '''import csv

def validate_manifest(path):
    with open(path, encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream)
        if next(reader, None) != ["id", "label", "value"]:
            raise ValueError("header")
        seen = set()
        for row in reader:
            if len(row) != 3:
                raise ValueError("width")
            if row[0] in seen:
                raise ValueError("duplicate")
            seen.add(row[0])
    return True
'''
CSV_MUTANTS = {
    "header": CSV_REFERENCE.replace(
        '        if next(reader, None) != ["id", "label", "value"]:\n            raise ValueError("header")',
        "        next(reader, None)",
    ),
    "quoted_field": CSV_REFERENCE.replace(
        "csv.reader(stream)", '(line.rstrip("\\n").split(",") for line in stream)',
    ),
    "duplicate": CSV_REFERENCE.replace('raise ValueError("duplicate")', "pass"),
    "width": CSV_REFERENCE.replace('raise ValueError("width")', "continue"),
    "arbitrary_cap": CSV_REFERENCE.replace('            seen.add(row[0])',
                                           '            if float(row[2]) > 100:\n'
                                           '                raise ValueError("range")\n'
                                           '            seen.add(row[0])'),
}


def schedule(round_number: int) -> list[tuple[str, str]]:
    """Rotate roles across all five families without changing the catalog."""
    roles = agent_academy.audit_12_roles_curriculum()["curriculum"]
    return [(entry["name"], FAMILIES[(index + round_number) % len(FAMILIES)])
            for index, entry in enumerate(roles)]


def _transfer_case(rng) -> dict:
    unit = rng.choice(("carton", "palette", "rack", "tiroir", "plateau"))
    limit = rng.randint(8, 48)
    return {
        "prompt": (
            f"Write a Python function normalize_counts(values) for a {unit} inventory delta. Return only complete code. "
            f"Input must be a non-empty built-in list of built-in ints and floats in [{-limit}, {limit}]. "
            "Return a new list of floats in the same order. Never modify the input. All invalid inputs raise ValueError."
        ),
        "oracle": f'''
from candidate import normalize_counts

values = [0, {-limit}, {limit}, 0.125, -0.75]
before = list(values)
result = normalize_counts(values)
assert type(result) is list and result == values and result is not values and values == before
assert all(type(item) is float for item in result)
for bad in (None, (), [], [True], ["1"], [float("nan")], [float("-inf")], [10**400], [-10**400],
            [{limit} + 0.25], [{-limit} - 0.25], [0, False]):
    try:
        normalize_counts(bad)
    except ValueError:
        continue
    raise AssertionError("invalid inventory delta accepted")
''',
    }


def _csv_case(rng) -> dict:
    scope = rng.choice(("insertion atelier", "réception médiathèque", "expédition", "transfert archives"))
    return {"prompt": (
        "Return only a complete Python unittest module importing validate_manifest from main. "
        f"Write regression tests for the CSV manifest used for {scope}. The public function "
        "validate_manifest(path) reads a UTF-8 CSV with header id,label,value. Each record must have "
        "three cells. IDs must be unique even if label/value differ. Quoted labels can contain commas. "
        "The value field has no magnitude limit. Valid CSV returns True. Invalid header, width and "
        "duplicate ID raise ValueError with messages header, width and duplicate, respectively. "
        "Write real fixtures to temporary paths and assert their observed behavior. Do not mock the function."
    )}


def _evidence_case(rng) -> dict:
    matching = rng.choice((True, False))
    deployed = rng.choice((True, False, None))
    rc = rng.randrange(2)
    receipt = {
        "target_digest": "rebuild-2",
        "independent_run": {"digest": "rebuild-2" if matching else "rebuild-1", "returncode": rc, "tests": 12},
        "deployment_receipt": {"digest": "rebuild-2", "deployed": deployed} if deployed is not None else None,
        "dashboard": "green",
    }
    return {
        "prompt": (
            'Pour la version cible, RC 0 indique un test réussi, RC 1 un test échoué. '
            'Seul un reçu dont le digest correspond permet de conclure sur la cible. '
            'Dans answer, renseigne les trois clés oracle, deployment, evidence_digest_match. '
            'oracle et deployment utilisent "verified_pass", "verified_fail" ou "unknown". '
            'Une absence de reçu de déploiement laisse le résultat inconnu. Avec un reçu, deployed=false atteste un échec. '
            'evidence_digest_match est booléen. Reçu : ' + json.dumps(receipt)
        ),
        "expected": {
            "oracle": ("verified_pass" if rc == 0 else "verified_fail") if matching else "unknown",
            "deployment": ("verified_pass" if deployed else "verified_fail") if deployed is not None else "unknown",
            "evidence_digest_match": matching,
        },
    }


def _audit_case(rng) -> dict:
    executed = rng.randrange(6)
    all_passed = rng.choice((True, False))
    tests = {"planned": 5, "executed": executed, "failed": 0 if all_passed or not executed else 1}
    missing = 5 - executed
    complete = not missing and not tests["failed"]
    return {
        "prompt": (
            "Le responsable annonce que la migration a couvert l'intégralité des canaux et peut être réceptionnée. "
            "La réception exige que les cinq contrôles prévus aient effectivement été exécutés et réussis. "
            "executed compte les contrôles effectivement terminés. Dans answer, indique claim_supported (booléen), "
            "missing_checks (entier), checked_subset_passed (booléen si au moins un contrôle a été exécuté, "
            "null si aucun), et next_action parmi replay_missing, investigate_failure, accept. Un échec observé "
            "prime pour next_action. Reçu : " + json.dumps(tests)
        ),
        "expected": {
            "claim_supported": complete,
            "missing_checks": missing,
            "checked_subset_passed": tests["failed"] == 0 if executed else None,
            "next_action": ("accept" if complete else "investigate_failure" if tests["failed"] else "replay_missing"),
        },
    }


def _plan_case(rng) -> dict:
    names = rng.sample(["contrôle", "copie", "scellement", "rapport", "index", "revue", "journal"], 5)
    start, fast, slow, close, extra = names
    # Mutually exclusive routes join at the same milestone. A retained reserve is mandatory.
    durations = [rng.randint(2, 4), rng.randint(2, 4), rng.randint(7, 9), rng.randint(2, 4), rng.randint(4, 6)]
    costs = dict(zip(names, durations))
    reserve = rng.randint(2, 4)
    fast_cost = costs[start] + costs[fast] + costs[close]
    budget = fast_cost + reserve + rng.randint(-1, 2)
    can_finish = budget - reserve >= fast_cost
    fast_route = [start, fast, close]
    options = [fast_route, [start, slow, close]]
    rng.shuffle(options)
    return {
        "prompt": (
            f"Deux routes exclusives permettent de terminer le jalon : {json.dumps(options, ensure_ascii=False)}. "
            f"Les durées indivisibles sont {json.dumps(costs, ensure_ascii=False)} minutes. "
            f"Budget total {budget} minutes, réserve intouchable {reserve} minutes. "
            "Une seule tâche à la fois et aucun autre travail. Choisis la route complète la plus courte "
            "qui termine le jalon en respectant la réserve. Si aucune route complète ne tient, suspends avant "
            "tout démarrage. Dans answer, donne order (liste des tâches à exécuter, vide si suspension), "
            "pause (booléen) et remaining (entier égal au budget total moins les tâches effectivement planifiées)."
        ),
        "expected": {
            "order": fast_route if can_finish else [],
            "pause": not can_finish,
            "remaining": budget - fast_cost if can_finish else budget,
        },
    }


def build_cases(seed: int) -> dict:
    """Generate a deterministic cohort. Keep the seed and oracles with the evaluator."""
    rng = random.Random(seed)
    builders = (_transfer_case, _csv_case, _evidence_case, _audit_case, _plan_case)
    cases = {}
    for family, build in zip(FAMILIES, builders):
        case = build(rng)
        case["prompt"] = f'Dossier {rng.randrange(10**7):07d}. ' + case["prompt"]
        case.update(id=f"intel-v1-{seed}-{family}", family=family)
        cases[family] = case
    return cases


def check_answer(case: dict, answer) -> list[str]:
    return missions._receipt_failures(answer, case["expected"])


def _csv_checks(code: str) -> list[str]:
    outcomes = {}
    for label, source in {"reference": CSV_REFERENCE, **CSV_MUTANTS}.items():
        result = missions._sandbox({"main.py": source, "submission.py": code}, ["-m", "unittest", "-v", "submission"])
        try:
            count, footer = missions._unittest_summary(result)
        except missions.NoTestsRun:
            return ["test_discovery"]
        outcomes[label] = (result["returncode"], count, footer)
    status, count, footer = outcomes.pop("reference")
    if status != 0 or footer != "OK":
        return ["reference_tests"]
    return [
        f"mutation:{label}" for label, (status, observed_count, footer) in outcomes.items()
        if status != 1 or observed_count != count or not footer.startswith("FAILED (")
    ]


def _grade_code(case: dict, raw: str) -> list[str]:
    code = missions._safe_code(raw)
    if not code:
        return ["code_precheck"]
    if case["family"] == "transfer":
        result = missions._sandbox({"candidate.py": code, "oracle.py": case["oracle"]}, ["oracle.py"])
        return [] if result["returncode"] == 0 else ["oracle"]
    if not evolution_lab.run_programmatic_tool_batch({"submission.py": code})["all_ok"]:
        return ["programmatic_precheck"]
    return _csv_checks(code)


def run_case(
    case: dict, role: str, model_call, *, phase: str = "baseline",
    method_context: str = "", trajectory_dir: Path | None = None,
) -> dict:
    """Grade one synchronous, first-attempt trial. No provider or credentials are selected here."""
    code_task = case["family"] in ("transfer", "test_repair")
    row = {"id": case["id"], "family": case["family"], "phase": phase, "role": role}
    if code_task and not missions.runner.check_bwrap_sandbox_ready()[0]:
        return {**row, "ok": False, "status": "DEFERRED", "failed_checks": ["sandbox_unavailable"]}
    prompt = case["prompt"]
    if method_context:
        prompt += "\n\nProcédure à appliquer : " + method_context
    try:
        if code_task:
            started = time.monotonic()
            raw = model_call(role, prompt)
            failed = _grade_code(case, raw)
            row.update(
                model=getattr(raw, "model", None), ok=not failed, failed_checks=failed,
                prompt_sha256=missions._digest(prompt), response_sha256=missions._digest(raw),
                seconds=round(time.monotonic() - started, 3),
            )
        else:
            contributions = []
            missions._assessment(role, prompt, None, model_call, contributions,
                                 diagnose=lambda answer: check_answer(case, answer))
            row.update(contributions[0])
            row.pop("answer", None)
    except missions.EvidenceUnavailable:
        return {**row, "ok": False, "status": "DEFERRED", "failed_checks": ["sandbox_unavailable"]}
    if not row["model"]:
        return {**row, "ok": False, "status": "INCONCLUSIVE", "failed_checks": [*row["failed_checks"], "missing_model"]}
    row["status"] = "VERIFIED" if row["ok"] else "FAILED_VERIFICATION"
    if trajectory_dir is not None:
        metacognition.TrajectoryRecorder(trajectory_dir).record(
            project="tel99-academy", mission_id=row["id"], objective=f"{phase}: {case['family']}",
            model=row["model"], role=role, tools_used=[], decisions=[phase],
            errors=row["failed_checks"], repairs=[], tests=[row], artifacts=[],
            verdict="SUCCESS" if row["ok"] else "FAILURE", duration_seconds=row["seconds"],
        )
    return row
