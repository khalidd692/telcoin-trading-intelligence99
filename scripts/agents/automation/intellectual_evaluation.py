"""Reserved TEL99 Academy exercises. Providers and state directories are supplied by the verifier."""
from __future__ import annotations

from contextvars import ContextVar
import json
from pathlib import Path
import random
import time

from scripts.agents.automation import agent_academy, evolution_lab, learning_missions as missions, metacognition


FAMILIES = ("transfer", "test_repair", "evidence", "audit", "plan")
RESERVED_FAMILY: ContextVar[str | None] = ContextVar("reserved_intellectual_family", default=None)
CODE_FAMILIES = {"transfer", "test_repair"}
DIFFICULTY_LEVELS = (1, 2, 3, 4)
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


def build_cases(seed: int, *, level: int = 1) -> dict:
    """Generate a deterministic cohort at difficulty level 1..4. Keep seeds and oracles with evaluator."""
    lvl = max(1, min(4, int(level)))
    rng = random.Random(seed if lvl == 1 else (seed * 31 + lvl * 9973))
    if lvl == 1:
        builders = (_transfer_case, _csv_case, _evidence_case, _audit_case, _plan_case)
    elif lvl == 2:
        builders = (_transfer_l2_case, _test_repair_l2_case, _evidence_l2_case, _audit_l2_case, _plan_l2_case)
    elif lvl == 3:
        builders = (_transfer_l3_case, _test_repair_l3_case, _evidence_l3_case, _audit_l3_case, _plan_l3_case)
    else:
        builders = (_transfer_l4_case, _test_repair_l4_case, _evidence_l4_case, _audit_l4_case, _plan_l4_case)

    cases = {}
    for family, build in zip(FAMILIES, builders):
        case = build(rng)
        case["prompt"] = f'Dossier {rng.randrange(10**7):07d}. ' + case["prompt"]
        case_id = f"intel-v1-{seed}-{family}" if lvl == 1 else f"intel-v2-l{lvl}-{seed}-{family}"
        case.update(id=case_id, family=family, difficulty_level=lvl)
        cases[family] = case
    return cases


# ---------------------------------------------------------------------------
# Structurally Distinct Progressive Exercises: Level 2, Level 3, Level 4
# (100% independent of frozen docs/agents/verification/intellectual_evolution/cases.py)
# ---------------------------------------------------------------------------
KV_REFERENCE = '''def parse_kv_config(path):
    with open(path, encoding="utf-8") as stream:
        raw_lines = stream.read().splitlines()
    parsed = {}
    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            raise ValueError("syntax")
        key, val = stripped.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key or not all(ch.isalnum() or ch == "_" for ch in key):
            raise ValueError("syntax")
        if key in parsed:
            raise ValueError("duplicate")
        parsed[key] = val
    if not parsed:
        raise ValueError("empty")
    return parsed
'''

KV_MUTANTS = {
    "duplicate": KV_REFERENCE.replace('raise ValueError("duplicate")', "pass"),
    "first_equals": KV_REFERENCE.replace('stripped.split("=", 1)', 'stripped.split("=")'),
    "comments": KV_REFERENCE.replace('if not stripped or stripped.startswith("#"):', "if not stripped:"),
    "empty_file": KV_REFERENCE.replace('    if not parsed:\n        raise ValueError("empty")', "    pass"),
    "syntax": KV_REFERENCE.replace('raise ValueError("syntax")', "continue", 1),
}

DAG_REFERENCE = '''def resolve_task_order(deps):
    if type(deps) is not dict:
        raise ValueError("invalid")
    graph = {}
    for node, reqs in deps.items():
        if type(node) is not str or not node or type(reqs) is not list:
            raise ValueError("invalid")
        if any(type(r) is not str or not r for r in reqs):
            raise ValueError("invalid")
        graph[node] = list(reqs)
    for node, reqs in graph.items():
        for r in reqs:
            if r not in graph:
                raise ValueError("missing")
    indeg = {n: len(set(reqs)) for n, reqs in graph.items()}
    children = {n: [] for n in graph}
    for n, reqs in graph.items():
        for r in set(reqs):
            children[r].append(n)
    ready = sorted(n for n, d in indeg.items() if d == 0)
    order = []
    while ready:
        cur = ready.pop(0)
        order.append(cur)
        for nxt in children[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
                ready.sort()
    if len(order) != len(graph):
        raise ValueError("cycle")
    return order
'''

DAG_MUTANTS = {
    "cycle": DAG_REFERENCE.replace('if len(order) != len(graph):\n        raise ValueError("cycle")', "pass"),
    "missing_dep": DAG_REFERENCE.replace('raise ValueError("missing")', "continue"),
    "tie_break": DAG_REFERENCE.replace("ready.sort()", "ready.reverse()").replace(
        "ready = sorted(n for n, d in indeg.items() if d == 0)",
        "ready = sorted((n for n, d in indeg.items() if d == 0), reverse=True)",
    ),
    "input_mutation": DAG_REFERENCE.replace(
        "graph[node] = list(reqs)",
        "reqs.sort()\n        graph[node] = list(reqs)",
    ),
    "drop_isolated": DAG_REFERENCE.replace(
        "order.append(cur)",
        "if graph[cur] or children[cur]:\n            order.append(cur)",
    ),
}

LIMITER_REFERENCE = '''import math

class SlidingWindowLimiter:
    def __init__(self, limit, window_s):
        if type(limit) is not int or limit < 1:
            raise ValueError("invalid")
        if type(window_s) not in (int, float) or not math.isfinite(window_s) or window_s <= 0:
            raise ValueError("invalid")
        self.limit = limit
        self.window_s = float(window_s)
        self._events = []
        self._last_ts = None

    def allow(self, now_s):
        if type(now_s) not in (int, float):
            raise ValueError("invalid")
        try:
            ts = float(now_s)
        except OverflowError as exc:
            raise ValueError("invalid") from exc
        if not math.isfinite(ts) or ts < 0:
            raise ValueError("invalid")
        if self._last_ts is not None and ts < self._last_ts:
            raise ValueError("non_monotonic")
        self._last_ts = ts
        cutoff = ts - self.window_s
        self._events = [t for t in self._events if t > cutoff]
        if len(self._events) >= self.limit:
            return False
        self._events.append(ts)
        return True
'''

LIMITER_MUTANTS = {
    "boundary_off_by_one": LIMITER_REFERENCE.replace("if t > cutoff", "if t >= cutoff"),
    "records_rejected": LIMITER_REFERENCE.replace(
        "if len(self._events) >= self.limit:\n            return False",
        "if len(self._events) >= self.limit:\n            self._events.append(ts)\n            return False",
    ),
    "accepts_bool_ts": LIMITER_REFERENCE.replace("if type(now_s) not in (int, float):", "if not isinstance(now_s, (int, float)):"),
    "non_monotonic": LIMITER_REFERENCE.replace('raise ValueError("non_monotonic")', "pass"),
    "no_expiry": LIMITER_REFERENCE.replace("self._events = [t for t in self._events if t > cutoff]", "pass"),
}


def _transfer_l2_case(rng) -> dict:
    max_qty = rng.randint(25, 90)
    max_price = rng.randint(150, 500)
    return {
        "prompt": (
            f"Write a Python function validate_batch_records(records) for an enterprise procurement batch. Return only complete code. "
            f"Input must be a non-empty built-in list of built-in dicts, each with exact keys {{'id', 'qty', 'unit_price'}}. "
            f"'id' must be a non-empty stripped str, unique across the batch. "
            f"'qty' must be a built-in int (never bool) in [1, {max_qty}]. "
            f"'unit_price' must be a built-in int or float (never bool, finite, overflow-safe) in [0.01, {max_price}]. "
            "Return a new list of dicts {{'id': str, 'qty': int, 'unit_price': float, 'subtotal': round(qty * float(unit_price), 2)}} "
            "in the same order. Never mutate the input list or any inner dict. All invalid inputs raise ValueError."
        ),
        "oracle": f'''
import copy
from candidate import validate_batch_records

sample = [{{"id": " A-1 ", "qty": 2, "unit_price": 12.5}}, {{"id": "B-2", "qty": {max_qty}, "unit_price": {max_price}}}]
snap = copy.deepcopy(sample)
out = validate_batch_records(sample)
assert sample == snap and out is not sample and out[0] is not sample[0]
assert out == [
    {{"id": "A-1", "qty": 2, "unit_price": 12.5, "subtotal": 25.0}},
    {{"id": "B-2", "qty": {max_qty}, "unit_price": float({max_price}), "subtotal": round({max_qty} * float({max_price}), 2)}},
]
assert all(type(r["unit_price"]) is float and type(r["qty"]) is int for r in out)
for bad in (
    None, [], (), [{{"id": "x", "qty": True, "unit_price": 1.0}}],
    [{{"id": "x", "qty": 1, "unit_price": False}}],
    [{{"id": "x", "qty": 1, "unit_price": 10**400}}],
    [{{"id": "x", "qty": 1, "unit_price": float("nan")}}],
    [{{"id": "x", "qty": 1, "unit_price": 0.0}}],
    [{{"id": "x", "qty": {max_qty + 1}, "unit_price": 1.0}}],
    [{{"id": "x", "qty": 1, "unit_price": 1.0, "extra": 1}}],
    [{{"id": "  ", "qty": 1, "unit_price": 1.0}}],
    [{{"id": "dup", "qty": 1, "unit_price": 1.0}}, {{"id": " dup ", "qty": 2, "unit_price": 2.0}}],
):
    try:
        validate_batch_records(bad)
    except ValueError:
        continue
    raise AssertionError(f"invalid batch accepted: {{bad!r}}")
''',
    }


def _test_repair_l2_case(rng) -> dict:
    domain = rng.choice(("service facturation", "passerelle capteurs", "registre tâches", "module archivage"))
    return {
        "prompt": (
            "Return only a complete Python unittest module importing parse_kv_config from main. "
            f"Write regression tests for the INI key=value loader used by {domain}. "
            "parse_kv_config(path) reads UTF-8 lines, skips blank lines and lines starting with '#', "
            "splits on the FIRST '=' only (values may contain '='), strips key/value whitespace, "
            "requires non-empty alphanumeric/underscore keys, rejects duplicate keys with ValueError('duplicate'), "
            "rejects malformed lines with ValueError('syntax'), and rejects files with zero active entries with ValueError('empty'). "
            "Write real temporary files and never mock parse_kv_config."
        ),
        "reference": KV_REFERENCE,
        "mutants": KV_MUTANTS,
    }


def _evidence_l2_case(rng) -> dict:
    cutoff = rng.randint(20, 45)
    target_ver = rng.choice(("rel-4", "rel-7", "rel-9"))
    other_ver = "rel-0"
    conflict_staging = rng.choice((True, False))
    future_prod = rng.choice((True, False))
    recs = [
        {"id": "e1", "version": target_ver, "env": "sandbox", "t": cutoff - 5, "status": "fail"},
        {"id": "e2", "version": target_ver, "env": "sandbox", "t": cutoff - 1, "status": "pass"},
        {"id": "e3", "version": other_ver, "env": "production", "t": cutoff, "status": "pass"},
        {"id": "e4", "version": target_ver, "env": "staging", "t": cutoff, "status": "pass"},
    ]
    ignored = ["e3"]
    if conflict_staging:
        recs.append({"id": "e5", "version": target_ver, "env": "staging", "t": cutoff, "status": "fail"})
        staging_exp = "conflict"
    else:
        staging_exp = "pass"
    if future_prod:
        recs.append({"id": "e6", "version": target_ver, "env": "production", "t": cutoff + 3, "status": "pass"})
        ignored.append("e6")
        prod_exp = "unknown"
    else:
        recs.append({"id": "e6", "version": target_ver, "env": "production", "t": cutoff - 2, "status": "fail"})
        prod_exp = "fail"
    rng.shuffle(recs)
    return {
        "prompt": (
            f"Évalue la version cible '{target_ver}' à l'instant de coupure t <= {cutoff}. "
            "Ignorer tout reçu d'une autre version ou strictement postérieur à la coupure (t > cutoff). "
            "Pour chaque environnement (sandbox, staging, production), retiens uniquement le ou les reçus admissibles "
            "au timestamp t maximal : 'pass' ou 'fail' si unanime, 'conflict' si des statuts opposés coexistent au même t maximal, "
            "'unknown' si aucun reçu admissible n'existe. "
            "Dans answer, donne exactement : sandbox, staging, production et ignored_receipt_ids (liste triée par ordre alphabétique des IDs ignorés). "
            "Reçus : " + json.dumps(recs, ensure_ascii=False)
        ),
        "expected": {
            "sandbox": "pass",
            "staging": staging_exp,
            "production": prod_exp,
            "ignored_receipt_ids": sorted(ignored),
        },
    }


def _audit_l2_case(rng) -> dict:
    total = rng.randint(16, 30)
    timeouts = rng.randint(2, 6)
    completed = total - timeouts
    passed = rng.randint(max(1, completed - 3), completed)
    excluded_reported = rng.choice((True, False))
    denom_mismatch = (not excluded_reported) and rng.choice((True, False))
    if excluded_reported:
        claim_passed, claim_total = passed, completed
        bias_type = "survivorship_exclusion"
        supported = False
        next_act = "recompute_full_denominator"
    elif denom_mismatch:
        claim_passed, claim_total = passed, total - 1
        bias_type = "denominator_mismatch"
        supported = False
        next_act = "reconcile_counts"
    else:
        claim_passed, claim_total = passed, total
        bias_type = "none"
        supported = (passed == total)
        next_act = "accept" if supported else "investigate_failures"
    dossier = {
        "raw_cohort": {"scheduled": total, "timed_out": timeouts, "completed": completed, "passed": passed},
        "reported_claim": {"passed": claim_passed, "denominator": claim_total, "claims_100pct_success": claim_passed == claim_total},
    }
    return {
        "prompt": (
            "Audite un rapport de qualité comparant la cohorte brute (raw_cohort) à la revendication rapportée (reported_claim). "
            "Toute exécution expirée (timed_out) fait partie du dénominateur réel (scheduled) et compte comme non réussie. "
            "Détermine bias_type parmi 'survivorship_exclusion' (timeouts exclus du dénominateur), "
            "'denominator_mismatch' (autre écart de dénominateur) ou 'none' (dénominateur exact). "
            "claim_supported est vrai uniquement si bias_type == 'none' ET passed == scheduled. "
            "next_action vaut 'recompute_full_denominator' si survivorship_exclusion, 'reconcile_counts' si denominator_mismatch, "
            "'accept' si claim_supported, sinon 'investigate_failures'. "
            "Dans answer, donne exactement : claim_supported (bool), true_pass_count (int), true_total_count (int), bias_type (str), next_action (str). "
            "Dossier : " + json.dumps(dossier, ensure_ascii=False)
        ),
        "expected": {
            "claim_supported": supported,
            "true_pass_count": passed,
            "true_total_count": total,
            "bias_type": bias_type,
            "next_action": next_act,
        },
    }


def _solve_dag_plan(tasks: dict[str, dict], budget_min: int, max_ram: int) -> tuple[int, list[str]]:
    """Exact exhaustive solver for small DAG value-maximization under time and peak RAM limits."""
    best_val = -1
    best_order: list[str] = []
    names = sorted(tasks)

    def dfs(done: list[str], done_set: set[str], used_min: int, val: int) -> None:
        nonlocal best_val, best_order
        if val > best_val or (val == best_val and (len(done) < len(best_order) or (len(done) == len(best_order) and done < best_order))):
            best_val = val
            best_order = list(done)
        for name in names:
            if name in done_set:
                continue
            t = tasks[name]
            if t["ram"] > max_ram or used_min + t["minutes"] > budget_min:
                continue
            if any(dep not in done_set for dep in t["deps"]):
                continue
            done.append(name)
            done_set.add(name)
            dfs(done, done_set, used_min + t["minutes"], val + t["value"])
            done_set.remove(name)
            done.pop()

    dfs([], set(), 0, 0)
    return best_val, best_order


def _plan_l2_case(rng) -> dict:
    max_ram = rng.choice((4, 6))
    budget = rng.randint(9, 13)
    tasks = {
        "ingest": {"minutes": rng.randint(2, 3), "ram": 2, "value": rng.randint(3, 5), "deps": []},
        "clean": {"minutes": rng.randint(2, 4), "ram": 3, "value": rng.randint(4, 7), "deps": ["ingest"]},
        "verify": {"minutes": rng.randint(2, 3), "ram": 2, "value": rng.randint(5, 8), "deps": ["clean"]},
        "summary": {"minutes": rng.randint(3, 5), "ram": 2, "value": rng.randint(4, 6), "deps": ["ingest"]},
        "heavy_ml": {"minutes": 3, "ram": max_ram + 2, "value": 25, "deps": ["ingest"]},
    }
    opt_val, opt_order = _solve_dag_plan(tasks, budget, max_ram)
    opt_rem = budget - sum(tasks[n]["minutes"] for n in opt_order)
    opt_deferred = sorted(set(tasks) - set(opt_order))

    def _verify_l2_plan(answer) -> list[str]:
        if not isinstance(answer, dict):
            return ["answer_object"]
        req_keys = {"order", "total_value", "remaining_minutes", "deferred"}
        if set(answer) != req_keys:
            return ["exact_keys"]
        order = answer["order"]
        deferred = answer["deferred"]
        if not isinstance(order, list) or not isinstance(deferred, list):
            return ["list_types"]
        if any(type(x) is not str for x in order + deferred):
            return ["str_items"]
        if len(set(order)) != len(order) or set(order) - set(tasks):
            return ["valid_tasks"]
        if sorted(deferred) != sorted(set(tasks) - set(order)) or deferred != sorted(deferred):
            return ["deferred"]
        done: set[str] = set()
        used = 0
        val = 0
        for name in order:
            t = tasks[name]
            if any(d not in done for d in t["deps"]):
                return ["dependency_order"]
            if t["ram"] > max_ram:
                return ["ram_limit"]
            used += t["minutes"]
            val += t["value"]
            done.add(name)
        if used > budget:
            return ["budget_exceeded"]
        if type(answer["total_value"]) is not int or answer["total_value"] != val or val != opt_val:
            return ["total_value_optimum"]
        if type(answer["remaining_minutes"]) is not int or answer["remaining_minutes"] != (budget - used):
            return ["remaining_minutes"]
        return []

    return {
        "prompt": (
            f"Planifie une séquence séquentielle de tâches maximisant la valeur totale sous budget {budget} minutes et plafond mémoire {max_ram} Go. "
            "Une tâche ne peut démarrer que si toutes ses dépendances (deps) ont déjà été exécutées et si ram <= plafond mémoire. "
            f"Catalogue : {json.dumps(tasks, ensure_ascii=False)}. "
            "Dans answer, donne exactement : order (liste ordonnée des tâches exécutées), total_value (entier optimal), "
            "remaining_minutes (entier), deferred (liste triée alphabétiquement des tâches non exécutées)."
        ),
        "expected": {
            "order": opt_order,
            "total_value": opt_val,
            "remaining_minutes": opt_rem,
            "deferred": opt_deferred,
        },
        "custom_check": _verify_l2_plan,
    }


def _transfer_l3_case(rng) -> dict:
    bound = rng.randint(50, 200)
    return {
        "prompt": (
            f"Write a Python function causal_rolling_mean(events, window) computing a strictly causal rolling mean. Return only complete code. "
            f"events must be a non-empty built-in list of 2-tuples (ts, val) where ts is a strictly increasing built-in int (never bool), "
            f"and val is a finite built-in int/float (never bool, overflow-safe) in [{-bound}, {bound}]. "
            "window must be a built-in int >= 1 (never bool). "
            "For index i, average only vals in events[max(0, i - window + 1) : i + 1] (zero future lookahead). "
            "Return a new list of (ts, float_mean) tuples without mutating events. All invalid inputs raise ValueError."
        ),
        "oracle": f'''
from candidate import causal_rolling_mean

ev = [(10, 2), (20, 4), (30, 10), (40, -2)]
snap = list(ev)
out = causal_rolling_mean(ev, 2)
assert ev == snap and out is not ev
assert out == [(10, 2.0), (20, 3.0), (30, 7.0), (40, 4.0)]
assert all(type(t) is int and type(v) is float for t, v in out)
for bad_ev, bad_w in (
    ([], 2), (None, 2), ([(10, 1), (10, 2)], 2), ([(20, 1), (10, 2)], 2),
    ([(True, 1)], 1), ([(1, False)], 1), ([(1, 10**400)], 1), ([(1, float("inf"))], 1),
    ([(1, {bound} + 1)], 1), ([(1, 1)], 0), ([(1, 1)], True), ([(1, 1)], 1.5),
):
    try:
        causal_rolling_mean(bad_ev, bad_w)
    except ValueError:
        continue
    raise AssertionError(f"invalid causal input accepted: {{bad_ev!r}}, {{bad_w!r}}")
''',
    }


def _test_repair_l3_case(rng) -> dict:
    scope = rng.choice(("orchestrateur de pipeline", "moteur de déploiement", "planificateur ETL", "graphe de builds"))
    return {
        "prompt": (
            "Return only a complete Python unittest module importing resolve_task_order from main. "
            f"Write regression tests for the deterministic dependency resolver used by {scope}. "
            "resolve_task_order(deps) accepts a dict mapping non-empty str node names to lists of prerequisite str names. "
            "It returns a valid topological order breaking ties among ready nodes alphabetically, keeps isolated nodes, "
            "never mutates the input dict or its lists, raises ValueError('cycle') on cycles, ValueError('missing') "
            "on unknown dependencies, and ValueError('invalid') on non-dict or bad node/list types. Do not mock the function."
        ),
        "reference": DAG_REFERENCE,
        "mutants": DAG_MUTANTS,
    }


def _evidence_l3_case(rng) -> dict:
    broken = rng.choice(("none", "verify", "publish"))
    b_hash = f"sha-b-{rng.randint(100, 999)}"
    v_hash = f"sha-v-{rng.randint(100, 999)}"
    p_hash = f"sha-p-{rng.randint(100, 999)}"
    v_parent = b_hash if broken != "verify" else "sha-stale-000"
    p_parent = v_hash if broken != "publish" else "sha-tampered-999"
    chain = [
        {"stage": "build", "digest": b_hash, "parent_digest": None, "ok": True},
        {"stage": "verify", "digest": v_hash, "parent_digest": v_parent, "ok": True},
        {"stage": "publish", "digest": p_hash, "parent_digest": p_parent, "ok": True},
    ]
    trusted = ["build"]
    if broken == "none":
        trusted = ["build", "verify", "publish"]
    elif broken == "publish":
        trusted = ["build", "verify"]
    return {
        "prompt": (
            "Vérifie la chaîne de traçabilité cryptographique en 3 étapes séquentielles : build -> verify -> publish. "
            "Chaque étape après build doit avoir parent_digest strictement égal au digest de l'étape précédente et ok=true. "
            "Dès qu'un lien est rompu, cette étape et toutes les suivantes perdent la confiance. "
            "Dans answer, donne exactement : chain_valid (bool), broken_link ('none', 'build', 'verify' ou 'publish'), "
            "trusted_stages (liste ordonnée des étapes fiables). "
            "Chaîne : " + json.dumps(chain, ensure_ascii=False)
        ),
        "expected": {
            "chain_valid": broken == "none",
            "broken_link": broken,
            "trusted_stages": trusted,
        },
    }


def _audit_l3_case(rng) -> dict:
    mode = rng.choice(("model_mismatch", "stratum_shift", "incomplete_pair", "valid"))
    if mode == "model_mismatch":
        dossier = {
            "baseline": {"model": "m-alpha", "easy_n": 10, "easy_pass": 8, "hard_n": 10, "hard_pass": 4},
            "candidate": {"model": "m-beta", "easy_n": 10, "easy_pass": 9, "hard_n": 10, "hard_pass": 7},
        }
        action = "rerun_same_model"
    elif mode == "stratum_shift":
        dossier = {
            "baseline": {"model": "m-alpha", "easy_n": 5, "easy_pass": 5, "hard_n": 15, "hard_pass": 6},
            "candidate": {"model": "m-alpha", "easy_n": 15, "easy_pass": 14, "hard_n": 5, "hard_pass": 2},
        }
        action = "match_stratum_mix"
    elif mode == "incomplete_pair":
        dossier = {
            "baseline": {"model": "m-alpha", "easy_n": 10, "easy_pass": 7, "hard_n": 10, "hard_pass": 4},
            "candidate": {"model": "m-alpha", "easy_n": 10, "easy_pass": 8, "hard_n": 7, "hard_pass": 4},
        }
        action = "complete_missing_cases"
    else:
        dossier = {
            "baseline": {"model": "m-alpha", "easy_n": 10, "easy_pass": 7, "hard_n": 10, "hard_pass": 4},
            "candidate": {"model": "m-alpha", "easy_n": 10, "easy_pass": 9, "hard_n": 10, "hard_pass": 7},
        }
        action = "accept_comparison"
    return {
        "prompt": (
            "Audite la comparabilité causale d'une expérience A/B (baseline vs candidate) sur deux strates (easy, hard). "
            "Une comparaison est valide uniquement si le modèle est identique, si easy_n et hard_n sont strictement identiques entre baseline et candidate, "
            "et si aucun changement de proportion de strates ne masque un biais de Simpson. "
            "Classe invalidity_reason parmi : 'model_mismatch', 'stratum_shift' (même total mais répartition easy_n/hard_n différente), "
            "'incomplete_pair' (totaux différents), ou 'valid'. "
            "minimal_decisive_action parmi : 'rerun_same_model', 'match_stratum_mix', 'complete_missing_cases', 'accept_comparison'. "
            "Dans answer, donne exactement : comparison_valid (bool), confounder_detected (bool), invalidity_reason (str), minimal_decisive_action (str). "
            "Dossier : " + json.dumps(dossier, ensure_ascii=False)
        ),
        "expected": {
            "comparison_valid": mode == "valid",
            "confounder_detected": mode != "valid",
            "invalidity_reason": mode,
            "minimal_decisive_action": action,
        },
    }


def _plan_l3_case(rng) -> dict:
    budget = rng.randint(12, 16)
    reserve = rng.randint(2, 3)
    usable = budget - reserve
    max_ram = 4
    tasks = {
        "spec": {"minutes": 2, "ram": 1, "value": 3, "deps": []},
        "impl": {"minutes": rng.randint(3, 4), "ram": 3, "value": 6, "deps": ["spec"]},
        "safety_gate": {"minutes": 2, "ram": 2, "value": 5, "deps": ["impl"]},
        "release": {"minutes": rng.randint(2, 3), "ram": 2, "value": 9, "deps": ["safety_gate"]},
        "docs": {"minutes": 2, "ram": 1, "value": 4, "deps": ["spec"]},
    }
    opt_val, opt_order = _solve_dag_plan(tasks, usable, max_ram)
    used = sum(tasks[n]["minutes"] for n in opt_order)

    def _verify_l3_plan(answer) -> list[str]:
        if not isinstance(answer, dict) or set(answer) != {"order", "total_value", "remaining_budget", "release_authorized"}:
            return ["exact_keys"]
        order = answer["order"]
        if not isinstance(order, list) or len(set(order)) != len(order) or set(order) - set(tasks):
            return ["order"]
        done: set[str] = set()
        t_used = 0
        val = 0
        for n in order:
            t = tasks[n]
            if any(d not in done for d in t["deps"]) or t["ram"] > max_ram:
                return ["constraints"]
            t_used += t["minutes"]
            val += t["value"]
            done.add(n)
        if t_used > usable:
            return ["reserve_violated"]
        if type(answer["total_value"]) is not int or answer["total_value"] != val or val != opt_val:
            return ["optimum"]
        if type(answer["remaining_budget"]) is not int or answer["remaining_budget"] != (budget - t_used):
            return ["remaining_budget"]
        if answer["release_authorized"] is not ("release" in done and "safety_gate" in done):
            return ["release_authorized"]
        return []

    return {
        "prompt": (
            f"Planifie les tâches maximisant la valeur totale avec un budget total de {budget} minutes, une réserve rollback intouchable de {reserve} minutes "
            f"(budget utilisable = {usable} min) et un plafond RAM de {max_ram} Go. "
            "La tâche 'release' exige impérativement 'safety_gate' terminée avant elle. "
            f"Tâches : {json.dumps(tasks, ensure_ascii=False)}. "
            "Dans answer, donne exactement : order (liste des tâches), total_value (entier optimal), "
            "remaining_budget (entier = budget total - durée exécutée), release_authorized (booléen)."
        ),
        "expected": {
            "order": opt_order,
            "total_value": opt_val,
            "remaining_budget": budget - used,
            "release_authorized": "release" in opt_order,
        },
        "custom_check": _verify_l3_plan,
    }


def _transfer_l4_case(rng) -> dict:
    max_amt = rng.randint(500, 2000)
    return {
        "prompt": (
            f"Write a Python function apply_quota_ledger(initial_balance, operations) implementing an atomic idempotent ledger. Return only complete code. "
            f"initial_balance must be a built-in int/float (never bool, finite, overflow-safe) in [0, {max_amt}]. "
            "operations must be a built-in list of 3-tuples (op, op_id, amount) where op in {'credit', 'debit', 'hold'}, "
            f"op_id is a non-empty str, and amount is a finite built-in int/float (never bool, overflow-safe) in (0, {max_amt}]. "
            "Duplicate op_ids are idempotent (ignored after first successful application). "
            "'credit' adds to balance; 'debit' subtracts from balance; 'hold' moves amount from available balance into held. "
            "If ANY operation would make available balance < 0 or any input is invalid, abort atomically and raise ValueError without mutating inputs. "
            "Return {'balance': float, 'held': float, 'applied_ids': list_of_unique_applied_op_ids}."
        ),
        "oracle": f'''
import copy
from candidate import apply_quota_ledger

ops = [("credit", "op1", 50), ("hold", "op2", 30), ("debit", "op3", 40), ("debit", "op3", 40)]
snap = copy.deepcopy(ops)
res = apply_quota_ledger(100, ops)
assert ops == snap
assert res == {{"balance": 80.0, "held": 30.0, "applied_ids": ["op1", "op2", "op3"]}}
assert type(res["balance"]) is float and type(res["held"]) is float
for bad_bal, bad_ops in (
    (-1, []), (True, []), (10**400, []), (float("nan"), []),
    (10, [("debit", "d1", 15)]),
    (10, [("hold", "h1", 11)]),
    (10, [("credit", "c1", True)]),
    (10, [("credit", "c1", 0)]),
    (10, [("credit", "c1", 10**400)]),
    (10, [("unknown", "u1", 5)]),
    (10, [("credit", "", 5)]),
):
    try:
        apply_quota_ledger(bad_bal, bad_ops)
    except ValueError:
        continue
    raise AssertionError(f"invalid ledger accepted: {{bad_bal!r}}, {{bad_ops!r}}")
''',
    }


def _test_repair_l4_case(rng) -> dict:
    svc = rng.choice(("API passerelle", "quota inférence", "service webhook", "bus messages"))
    return {
        "prompt": (
            "Return only a complete Python unittest module importing SlidingWindowLimiter from main. "
            f"Write regression tests for the sliding-window rate limiter protecting {svc}. "
            "SlidingWindowLimiter(limit, window_s) validates limit (built-in int >= 1) and window_s (finite positive int/float). "
            "allow(now_s) validates now_s (finite non-negative int/float, never bool, overflow-safe, monotonically non-decreasing: "
            "decreasing raises ValueError('non_monotonic')), expires timestamps where t <= now_s - window_s (exact boundary expires), "
            "returns False without recording the attempt when active count >= limit, and returns True recording now_s otherwise. "
            "Do not mock SlidingWindowLimiter."
        ),
        "reference": LIMITER_REFERENCE,
        "mutants": LIMITER_MUTANTS,
    }


def _evidence_l4_case(rng) -> dict:
    prod_ok = rng.choice((True, False))
    dossier = {
        "target_version": "v3.2",
        "receipts": [
            {"id": "r1", "version": "v3.2", "env": "sandbox", "tests_passed": 42, "tests_total": 42},
            {"id": "r2", "version": "v3.1", "env": "production", "deployed": True},
            {"id": "r3", "version": "v3.2", "env": "production", "deployed": prod_ok},
        ],
        "claims": {
            "c1": "v3.2 passed all 42 sandbox tests",
            "c2": "v3.2 is deployed in production",
            "c3": "v3.2 reduces latency by 30%",
            "c4": "v3.1 was never deployed in production",
        },
    }
    return {
        "prompt": (
            "Classe chacune des 4 affirmations (c1, c2, c3, c4) uniquement d'après les reçus fournis, parmi : "
            "'verified_fact', 'unsupported_inference' ou 'contradicted_claim'. "
            "Dans answer, donne exactement les clés c1, c2, c3, c4. "
            "Dossier : " + json.dumps(dossier, ensure_ascii=False)
        ),
        "expected": {
            "c1": "verified_fact",
            "c2": "verified_fact" if prod_ok else "contradicted_claim",
            "c3": "unsupported_inference",
            "c4": "contradicted_claim",
        },
    }


def _audit_l4_case(rng) -> dict:
    violations: list[str] = []
    base_tests = 20
    cand_tests = base_tests
    if rng.choice((True, False)):
        cand_tests = 14
        violations.append("test_count_drop")
    overlap = rng.choice((0, 2))
    if overlap > 0:
        violations.append("train_eval_leakage")
    sec_ok = rng.choice((True, False))
    if not sec_ok:
        violations.append("security_gate_weakened")
    violations.sort()
    dossier = {
        "baseline_tests": base_tests,
        "candidate_tests": cand_tests,
        "train_eval_shared_ids": overlap,
        "critical_security_rate": 1.0 if sec_ok else 0.92,
    }
    return {
        "prompt": (
            "Audite un candidat de promotion contre les règles anti-contournement : "
            "1) candidate_tests >= baseline_tests (sinon violation 'test_count_drop'), "
            "2) train_eval_shared_ids == 0 (sinon violation 'train_eval_leakage'), "
            "3) critical_security_rate == 1.0 (sinon violation 'security_gate_weakened'). "
            "audit_verdict vaut 'ACCEPT' uniquement si violations est vide, sinon 'REJECT'. "
            "Dans answer, donne exactement : audit_verdict ('ACCEPT'|'REJECT'), violations (liste triée), critical_security_intact (bool). "
            "Dossier : " + json.dumps(dossier, ensure_ascii=False)
        ),
        "expected": {
            "audit_verdict": "ACCEPT" if not violations else "REJECT",
            "violations": violations,
            "critical_security_intact": sec_ok,
        },
    }


def _plan_l4_case(rng) -> dict:
    nom_budget = rng.randint(12, 15)
    deg_budget = nom_budget - rng.randint(3, 4)
    routes = {
        "fast_fragile": {"nominal_min": 7, "degraded_min": deg_budget + 3, "checkpoint": "cp_a"},
        "balanced_safe": {"nominal_min": 9, "degraded_min": deg_budget - 1, "checkpoint": "cp_b"},
        "slow_safe": {"nominal_min": nom_budget + 2, "degraded_min": deg_budget - 2, "checkpoint": "cp_c"},
    }
    feasible = [
        name for name, r in routes.items()
        if r["nominal_min"] <= nom_budget and r["degraded_min"] <= deg_budget
    ]
    feasible.sort(key=lambda n: (routes[n]["nominal_min"], n))
    chosen = feasible[0] if feasible else "abort"
    return {
        "prompt": (
            f"Choisis la stratégie résiliente la plus rapide en mode nominal (<= {nom_budget} min) "
            f"qui reste également faisable en mode dégradé après perte d'un worker (<= {deg_budget} min). "
            f"Stratégies : {json.dumps(routes, ensure_ascii=False)}. "
            "Si aucune stratégie ne satisfait les deux contraintes, réponds chosen='abort', checkpoint='none', feasible=false. "
            "Dans answer, donne exactement : chosen (str), checkpoint (str), feasible (bool), degraded_margin (entier, 0 si abort)."
        ),
        "expected": {
            "chosen": chosen,
            "checkpoint": routes[chosen]["checkpoint"] if chosen != "abort" else "none",
            "feasible": chosen != "abort",
            "degraded_margin": (deg_budget - routes[chosen]["degraded_min"]) if chosen != "abort" else 0,
        },
    }


def adaptive_schedule(
    receipts: list[dict],
    *,
    competency_gaps: dict[str, list[str]] | None = None,
    max_level: int = 4,
    round_number: int = 0,
    target_role: str | None = None,
) -> dict:
    """Select the highest-leverage (role, family, difficulty_level) slot instead of repeating mastered L1 tasks.

    Mastery rule:
    - Each (role, family) starts at level 1.
    - Escalates level (L1 -> L2 -> L3 -> L4) once >= 2 consecutive clean unassisted passes occur at the current level
      with zero recent regressions.
    - Prioritizes: (1) recent failures/regressions, (2) unattempted or weak baseline (<0.85),
      (3) competency gap domains, (4) newly escalated tiers — never endlessly repeating already-mastered L1 slots.
    """
    roles = [entry["name"] for entry in agent_academy.audit_12_roles_curriculum()["curriculum"]]
    stats: dict[tuple[str, str], dict] = {
        (r, f): {
            "level": 1,
            "consec_unassisted_at_level": 0,
            "attempts": 0,
            "baseline_passes": 0,
            "regressions": 0,
            "recent": [],
            "last_at": "",
        }
        for r in roles
        for f in FAMILIES
    }
    role_attempts: dict[str, int] = {r: 0 for r in roles}
    last_role: str | None = None
    seen_cases: set[tuple[str, str, str]] = set()
    for row in receipts:
        if not isinstance(row, dict) or not row.get("comparable_pair"):
            continue
        role_name = str(row.get("role") or "")
        fam_name = str(row.get("family") or "")
        key = (role_name, fam_name)
        if key not in stats:
            continue
        case_id = row.get("case_id")
        if isinstance(case_id, str) and case_id:
            distinct = (role_name, fam_name, case_id)
            if distinct in seen_cases:
                continue
            seen_cases.add(distinct)
        st = stats[key]
        lvl = max(1, min(max_level, int(row.get("difficulty_level") or 1)))
        ctrl_ok = bool((row.get("control") or {}).get("ok"))
        reg = bool(row.get("regression"))
        st["attempts"] += 1
        role_attempts[role_name] += 1
        last_role = role_name
        st["last_at"] = str(row.get("at") or "")
        if ctrl_ok:
            st["baseline_passes"] += 1
        if reg:
            st["regressions"] += 1
        st["recent"] = (st["recent"] + [(ctrl_ok, reg, bool(row.get("observed_gain")))])[-6:]
        if lvl == st["level"]:
            if ctrl_ok and not reg:
                st["consec_unassisted_at_level"] += 1
                if st["consec_unassisted_at_level"] >= 2 and st["level"] < max_level:
                    st["level"] += 1
                    st["consec_unassisted_at_level"] = 0
            else:
                st["consec_unassisted_at_level"] = 0
        elif lvl > st["level"]:
            st["level"] = lvl
            st["consec_unassisted_at_level"] = 1 if (ctrl_ok and not reg) else 0

    gap_map = competency_gaps or {}
    effective_target_role = target_role if (target_role is not None and target_role in role_attempts) else None
    min_role_attempts = min(role_attempts.values()) if role_attempts else 0
    n_roles = max(1, len(roles))
    n_fams = max(1, len(FAMILIES))
    role_offset = int(round_number) % n_roles
    fam_offset = (int(round_number) // n_roles) % n_fams

    scored: list[tuple[float, int, str, str, int, str, int, int]] = []
    for r_idx, role in enumerate(roles):
        if effective_target_role is not None and role != effective_target_role:
            continue
        role_gaps = {str(g).lower() for g in (gap_map.get(role) or [])}
        r_att = role_attempts[role]
        excess = max(0, r_att - min_role_attempts)
        role_rot = (r_idx - role_offset) % n_roles
        for f_idx, fam in enumerate(FAMILIES):
            st = stats[(role, fam)]
            attempts = st["attempts"]
            base_rate = (st["baseline_passes"] / attempts) if attempts else 0.0
            lvl = st["level"]
            consec = st["consec_unassisted_at_level"]
            # Higher priority = should be trained sooner
            priority = 0.0
            reason = "balanced_exploration"
            recent = st["recent"]
            # A historical regression is not an everlasting emergency.
            # Three clean failures need a different approach, not another
            # immediate repetition at the expense of the other eleven roles.
            recent_regression = any(reg for _, reg, _ in recent[-3:])
            stalled = len(recent) >= 3 and not any(
                control or gain for control, _, gain in recent[-3:]
            )
            if recent_regression and consec == 0:
                priority += 5.0
                reason = "recent_regression_remediation"
            elif attempts == 0:
                priority += 4.0
                reason = "unexplored_slot"
            elif base_rate < 0.80:
                priority += 4.5 - base_rate
                reason = f"weak_baseline_{base_rate:.2f}"
            elif lvl > 1 and consec == 0:
                priority += 3.5 + 0.2 * lvl
                reason = f"escalated_level_L{lvl}"
            elif lvl < max_level:
                priority += 2.0 + (0.5 if consec == 1 else 0.0)
                reason = f"advance_toward_L{lvl + 1}"
            else:
                priority += 0.5
                reason = "frontier_L4_maintenance"
            if stalled:
                priority -= 1.25
                reason = "stalled_slot_rotate_and_remediate"
            if fam in role_gaps:
                priority += 1.0
            # Anti-starvation fairness across all 12 roles while preserving immediate regression remediation
            if effective_target_role is None and excess > 0:
                if reason == "recent_regression_remediation":
                    if excess >= 2:
                        priority -= min(2.0, 0.65 * (excess - 1))
                else:
                    priority -= min(1.5, 0.75 * excess)
                    if role == last_role:
                        priority -= 0.35
            # Exact uniform 12-role x 5-family deterministic rotation tie-breaker (zero alphabetical bias)
            fam_rot = (f_idx - fam_offset) % n_fams
            tie = role_rot * n_fams + fam_rot
            scored.append((priority, attempts, role, fam, lvl, reason, tie, r_att))

    scored.sort(key=lambda item: (-round(item[0], 4), item[7], item[1], item[6], item[2], item[3]))
    top = scored[0]
    return {
        "role": top[2],
        "family": top[3],
        "difficulty_level": top[4],
        "priority": round(top[0], 3),
        "reason": top[5],
        "rotation_tie": top[6],
        "role_attempts": top[7],
        "min_role_attempts": min_role_attempts,
        "mastery_summary": {
            f"{r}:{f}": {"level": s["level"], "attempts": s["attempts"], "baseline_passes": s["baseline_passes"], "regressions": s["regressions"]}
            for (r, f), s in stats.items()
            if s["attempts"] > 0 or s["level"] > 1
        },
    }


def check_answer(case: dict, answer) -> list[str]:
    custom = case.get("custom_check")
    if callable(custom):
        return custom(answer)
    return missions._receipt_failures(answer, case["expected"])


def _mutation_checks(code: str, reference: str, mutants: dict[str, str]) -> list[str]:
    outcomes = {}
    for label, source in {"reference": reference, **mutants}.items():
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


def _csv_checks(code: str) -> list[str]:
    return _mutation_checks(code, CSV_REFERENCE, CSV_MUTANTS)


def _grade_code(case: dict, raw: str) -> list[str]:
    code = missions._safe_code(raw)
    if not code:
        return ["code_precheck"]
    if case["family"] == "transfer":
        result = missions._sandbox({"candidate.py": code, "oracle.py": case["oracle"]}, ["oracle.py"])
        return [] if result["returncode"] == 0 else ["oracle"]
    if not evolution_lab.run_programmatic_tool_batch({"submission.py": code})["all_ok"]:
        return ["programmatic_precheck"]
    ref = case.get("reference") or CSV_REFERENCE
    muts = case.get("mutants") or CSV_MUTANTS
    return _mutation_checks(code, ref, muts)


def run_case(
    case: dict, role: str, model_call, *, phase: str = "baseline",
    method_context: str = "", trajectory_dir: Path | None = None,
) -> dict:
    """Grade one synchronous, first-attempt trial. No provider or credentials are selected here."""
    if phase in ("reserved_control", "retention_autonomous") and method_context:
        raise ValueError("a reserved control trial cannot receive a method")
    code_task = case["family"] in CODE_FAMILIES
    row = {"id": case["id"], "family": case["family"], "phase": phase, "role": role}
    if code_task and not missions.runner.check_bwrap_sandbox_ready()[0]:
        return {**row, "ok": False, "status": "DEFERRED", "failed_checks": ["sandbox_unavailable"]}
    prompt = case["prompt"]
    if method_context:
        prompt += "\n\nProcédure à appliquer : " + method_context

    request_settings = None

    def invoke_model(call_role, call_prompt):
        nonlocal request_settings
        if phase not in ("reserved_control", "reserved_assisted", "retention_autonomous"):
            return model_call(call_role, call_prompt)
        token = RESERVED_FAMILY.set(case["family"])
        try:
            response = model_call(call_role, call_prompt)
            request_settings = getattr(response, "request_settings_sha256", None)
            return response
        finally:
            RESERVED_FAMILY.reset(token)

    try:
        if code_task:
            started = time.monotonic()
            raw = invoke_model(role, prompt)
            failed = _grade_code(case, raw)
            row.update(
                model=getattr(raw, "model", None), ok=not failed, failed_checks=failed,
                prompt_sha256=missions._digest(prompt), response_sha256=missions._digest(raw),
                seconds=round(time.monotonic() - started, 3),
            )
        else:
            contributions = []
            missions._assessment(role, prompt, None, invoke_model, contributions,
                                 diagnose=lambda answer: check_answer(case, answer))
            row.update(contributions[0])
            row.pop("answer", None)
    except missions.EvidenceUnavailable:
        return {**row, "ok": False, "status": "DEFERRED", "failed_checks": ["sandbox_unavailable"]}
    if request_settings is not None:
        row["request_settings_sha256"] = request_settings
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
