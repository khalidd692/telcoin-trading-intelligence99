"""Execute the owner's eight learning missions against verified local evidence."""
from __future__ import annotations

from collections import Counter
import graphlib
import hashlib
import json
import os
import re
from pathlib import Path
import tempfile
import time

from scripts.agents.automation import (
    autonomous_project_runner as runner,
    context_engine,
    evolution_lab,
    local_deterministic_tools as tools,
    metacognition,
    ollama_native,
)
from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore

ARTIFACTS = Path(__file__).resolve().parents[3] / "docs" / "agents" / "verification"
TRANSFER = "init-q-c931ddef"
LOGIC = "init-q-356ea683"
COUNCIL = "init-q-511b867a"
TEST_REPAIR = "init-q-7f060412"
EVIDENCE = "init-q-0d48d5e0"
PLAN = "init-q-07d6d372"
SHARE = "init-q-47cd6d8e"
AUDIT = "init-q-3af30711"
MISSION_IDS = frozenset({TRANSFER, LOGIC, COUNCIL, TEST_REPAIR, EVIDENCE, PLAN, SHARE, AUDIT})
INVOICE = ("init-q-bca79e29", "invoice-quote", "invoice_generator.py", "test_invoice_generator.py")
CSV = ("init-q-051f2ed6", "csv-analyzer", "main.py", "test_csv_analyzer.py")
LESSON = "invoice-validate-amount-before-conversion-v1"
LESSON_TEXT = (
    "Validate the original numeric type before converting. Reject bool separately from int "
    "and reject NaN, infinity and conversion overflow before applying business bounds."
)


class EvidenceUnavailable(Exception):
    """The local inputs or independent verifier required for proof are unavailable."""


class NoTestsRun(EvidenceUnavailable):
    """The verifier found no runnable tests."""


def _read(path: Path, size: int = 128 * 1024) -> str:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > size:
        raise EvidenceUnavailable(f"Missing or invalid evidence: {path.name}")
    return path.read_text(encoding="utf-8")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sandbox(files: dict[str, str], args: list[str], *, test_discovery: bool = False) -> dict:
    with tempfile.TemporaryDirectory(prefix="tel99-mission-proof-") as directory:
        root = Path(directory)
        for name, source in files.items():
            (root / name).write_text(source, encoding="utf-8")
        result = runner.run_python_in_bwrap_sandbox(root, args, timeout=tools.bounded_timeout(30))
    allowed_codes = (0, 1, 5) if test_discovery else (0, 1)
    if (result.get("sandbox_used") is not True or result.get("sandbox_unavailable")
            or result.get("returncode") not in allowed_codes
            or "bwrap:" in (result.get("stderr") or "")):
        raise EvidenceUnavailable("Bubblewrap verification unavailable or interrupted")
    return result


def _unittest_summary(result: dict) -> tuple[int, str]:
    log = result["stderr"] or ""
    summary = re.search(r"^Ran ([1-9][0-9]*) tests? in ", log, re.MULTILINE)
    if summary is None:
        raise NoTestsRun("Independent verifier ran no tests")
    return int(summary.group(1)), log.rstrip().splitlines()[-1]


def _comparison(state_root: Path, project: tuple[str, str, str, str], test_code: str | None = None) -> dict:
    pid, folder, module, test = project
    baseline = _read(state_root / "projects" / pid / module)
    candidate = _read(ARTIFACTS / folder / module)
    oracle = test_code or _read(ARTIFACTS / folder / test)
    outputs = {}
    baseline_api_only = False
    for label, code in (("baseline", baseline), ("candidate", candidate)):
        result = _sandbox({module: code, test: oracle}, ["-m", "unittest", "-v", test.removesuffix(".py")])
        count, summary = _unittest_summary(result)
        outputs[label] = {"returncode": result["returncode"], "sha256": _digest(code),
                          "tests_run": count, "tests_summary": summary}
        if test_code is not None and label == "baseline":
            api_errors = re.findall(
                r"^TypeError: main\(\) (?:got an unexpected keyword argument|takes 0 positional arguments?\b)",
                result["stderr"], re.MULTILINE,
            )
            baseline_api_only = bool(api_errors) and summary == f"FAILED (errors={len(api_errors)})"
        if project == INVOICE and label == "baseline":
            outputs[label]["overflow_observed"] = bool(
                re.search(r"^OverflowError(?::|$)", result["stderr"], re.MULTILINE)
            )
    baseline_result, candidate_result = outputs["baseline"], outputs["candidate"]
    checks = {
        "baseline_tests": baseline_result["returncode"] == 1,
        "candidate_tests": candidate_result["returncode"] == 0,
    }
    if test_code is not None:
        checks["baseline_api_only"] = not baseline_api_only
        checks["complete_test_run"] = (
            candidate_result["tests_summary"] == "OK"
            and baseline_result["tests_run"] == candidate_result["tests_run"]
        )
    return {
        "ok": all(checks.values()),
        "project": pid, "test_sha256": _digest(oracle), "backend": "bwrap", **outputs,
        **({"failed_checks": [key for key, passed in checks.items() if not passed]} if test_code is not None else {}),
    }


def _safe_code(text: str) -> str:
    code = ollama_native.extract_code_block(text)
    result = tools.static_security_and_syntax_precheck(code, kind="python")
    max_code_chars = 32000 if os.environ.get("TEL99_STATION_RTX") == "1" else 16000
    if not result["ok"] or len(code) > max_code_chars or not tools.detect_secret_leak(code)["safe"]:
        return ""
    return result["cleaned"]


def _strict_json(raw: str):
    def unique_object(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("Duplicate JSON key")
            obj[key] = value
        return obj

    def reject_constant(_):
        raise ValueError("Non-finite JSON constant")

    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)


def _assessment(role, prompt, expectation, model_call, contributions, *, diagnose=None):
    started = time.monotonic()
    question = (
        "Réponds STRICTEMENT en JSON, objet à deux champs exacts : answer et confidence "
        "(un nombre fini entre 0 et 1). " + prompt
    )
    raw = model_call(role, question)
    try:
        result = _strict_json(raw) if diagnose is not None else json.loads(tools.extract_clean_json(raw))
    except ValueError:
        result = None
        parsed = False
    else:
        parsed = True
    answer = result.get("answer") if isinstance(result, dict) else None
    confidence = result.get("confidence") if isinstance(result, dict) else None
    confidence_valid = type(confidence) in (float, int) and 0 <= confidence <= 1
    if not parsed:
        failed_checks = ["json_parse"]
    elif not isinstance(result, dict) or set(result) != {"answer", "confidence"}:
        failed_checks = ["json_fields"]
    elif not confidence_valid:
        failed_checks = ["confidence"]
    elif diagnose is not None:
        failed_checks = diagnose(answer)
    else:
        failed_checks = [] if expectation(answer) else ["answer"]
    ok = not failed_checks
    contributions.append({
        "role": role, "model": getattr(raw, "model", None), "ok": ok,
        "confidence": confidence if confidence_valid else None,
        "response_sha256": _digest(raw),
        **({"answer": answer} if ok else {}),
        **({"failed_checks": failed_checks, "prompt_sha256": _digest(question)} if diagnose is not None else {}),
        "seconds": round(time.monotonic() - started, 3),
    })
    return ok


def _dependency_graph(root: Path) -> dict:
    plan = json.loads(_read(root / "projects" / INVOICE[0] / "artifacts" / "project_plan.json"))
    graph = {row["id"]: row["dependencies"] for row in plan["contracts"]}
    if not 4 <= len(graph) <= 16 or any(dep not in graph for deps in graph.values() for dep in deps):
        raise EvidenceUnavailable("Missing or incomplete project DAG")
    try:
        tuple(graphlib.TopologicalSorter(graph).static_order())
    except graphlib.CycleError as exc:
        raise EvidenceUnavailable("Historical project plan has a dependency cycle") from exc
    return graph


def _order_failures(order, graph):
    if not isinstance(order, list) or not all(isinstance(item, str) for item in order):
        return ["order_type"]
    if Counter(order) != Counter(list(graph)):
        return ["task_coverage"]
    positions = {item: index for index, item in enumerate(order)}
    if any(positions[dep] >= positions[item] for item, deps in graph.items() for dep in deps):
        return ["dependency_order"]
    return []


def _plan_failures(value, graph):
    if not isinstance(value, dict):
        return ["answer_type"]
    checks = {
        "parallelism": type(value.get("parallelism")) is int and value["parallelism"] == 1,
        "api_cost": type(value.get("api_cost")) is int and value["api_cost"] == 0,
        "stop_on_budget": value.get("stop_on_budget") is True,
    }
    return _order_failures(value.get("order"), graph) + [field for field, ok in checks.items() if not ok]


def _receipt_failures(value, expected):
    if not isinstance(value, dict):
        return ["answer_type"]
    failed = [
        field for field, outcome in expected.items()
        if field not in value or type(value[field]) is not type(outcome) or value[field] != outcome
    ]
    if value.keys() - expected.keys():
        failed.append("extra_answer_fields")
    return failed


def _promote_invoice_lesson(learning: Path, proof: dict) -> str:
    overflow = proof["baseline"].get("overflow_observed") is True
    cause = (
        "Numeric conversion raised OverflowError instead of the contract's ValueError."
        if overflow else "The current invoice implementation may violate numeric validation before conversion."
    )
    failure = metacognition.FailureLibrary(learning).record_failure(
        project=INVOICE[0], mission_id="REQ-CORE", category="PROGRAMMING_ERROR",
        context_summary="Invoice and quote amount validation on historical input.",
        cause=cause, cause_confirmed=overflow, evidence=json.dumps(proof, sort_keys=True),
        validated_solution=LESSON_TEXT, preventive_measure="Independently exercise valid and rejected values.",
        role="deterministic-replay",
    )
    memory = MemoryStore(learning / "memory")
    if memory.get(COMMON_PROJECT, LESSON) is None:
        memory.record(Entry(
            id=LESSON, project=COMMON_PROJECT, kind="procedure",
            title="Strict amount validation · bool, NaN and infinity", body=LESSON_TEXT,
            tags=("numeric", "validation", "bool", "amount", "nan", "infinity"),
            source=f"failure-library/{failure['id']}", author="deterministic-replay",
            verified=True, verified_by="bwrap-invoice-quote-oracle",
        ), actor="learning-missions")
    return failure["id"]


def _recall(learning: Path, role: str):
    index = context_engine.HybridMemoryIndex(learning / "memory")
    hits = index.search("tel99-learning-mission", "strict amount numeric validation bool nan infinity",
                        limit=3, verified_only=True, role=role)
    return next((hit for hit in hits if hit["id"] == LESSON), None)


def _transfer(learning: Path, role: str, model_call, contributions: list, *, pinned_model_call=None) -> dict:
    hit = _recall(learning, role)
    if hit is None:
        raise EvidenceUnavailable("Verified lesson was not recalled after reopening memory")
    prompt = (
        "Return ONLY complete Python code. Define normalize_sample_rate(config) for a telemetry "
        "collector. Config must be a dict with a real built-in int or float 'hz' in (0, 96000]. "
        "For other input raise ValueError. Return a float. Do not modify the configuration."
    )
    oracle = (
        "from candidate import normalize_sample_rate\n"
        "for rate in (1, 96000.0, 0.125):\n"
        "    config = {'hz': rate}\n"
        "    result = normalize_sample_rate(config)\n"
        "    assert type(result) is float and result == rate and config == {'hz': rate}\n"
        "for config in (None, {}, {'hz': True}, {'hz': 0}, {'hz': -2}, {'hz': 96000.5}, "
        "{'hz': 10**400}, {'hz': float('nan')}, {'hz': float('inf')}, {'hz': '2'}):\n"
        "    try:\n"
        "        normalize_sample_rate(config)\n"
        "    except ValueError:\n"
        "        continue\n"
        "    raise AssertionError('invalid configuration accepted')\n"
    )
    procedure = (
        "\nRelevant verified procedure: " + hit["body"]
        + "\nApply the method: check the original value's type and limits before converting. "
        "A finiteness helper can itself coerce an integer to float. Check the return type "
        "and the promised exception at every rejected boundary."
    )
    control_model = None
    for mode, context in (("control", ""), ("recall", procedure)):
        started = time.monotonic()
        if mode == "recall" and control_model and pinned_model_call is not None:
            answer = pinned_model_call(role, prompt + context, model=control_model)
        else:
            answer = model_call(role, prompt + context)
        actual_model = getattr(answer, "model", None)
        if mode == "control":
            control_model = actual_model
        code = _safe_code(answer)
        result = _sandbox({"candidate.py": code, "oracle.py": oracle}, ["oracle.py"]) if code else None
        ok = bool(result and result["returncode"] == 0)
        failed_checks = [] if ok else ["oracle" if result else "code_precheck"]
        oracle_error = re.findall(
            r"^(OverflowError|ValueError|TypeError|AssertionError|ImportError|NameError)(?::|$)",
            (result.get("stderr") or "") if result else "", re.MULTILINE,
        )
        contributions.append({
            "role": role, "model": actual_model, "mode": mode,
            "ok": ok, "response_sha256": _digest(answer), "failed_checks": failed_checks,
            **({"oracle_error": oracle_error[-1]} if not ok and oracle_error else {}),
            "prompt_sha256": _digest(prompt + context),
            "seconds": round(time.monotonic() - started, 3),
        })
    control, recalled = contributions[-2:]
    same_model = bool(control["model"] and control["model"] == recalled["model"])
    return {
        "ok": same_model and recalled["ok"], "recalled_lesson_id": hit["id"], "oracle_sha256": _digest(oracle),
        "paired_model": same_model, "observed_gain": same_model and not control["ok"] and recalled["ok"],
        "note": "One separate telemetry task. No production promotion or causal performance claim.",
    }


def execute(state_root: Path, item: dict, model_call, *, pinned_model_call=None) -> dict:
    mid = item["id"]
    if mid not in MISSION_IDS or model_call is None:
        return {"ok": False, "status": "DEFERRED", "reason": "missing_live_mission_executor"}
    learning = state_root / "learning"
    report = learning / "mission_evidence" / f"{mid}.json"
    if report.is_file() and not report.is_symlink():
        previous = json.loads(_read(report))
        if previous.get("mission_id") == mid and previous.get("ok") is True:
            return {**previous, "reconciled": True}

    roles = item["roles"]
    contributions = []
    proof: dict = {}

    def assess(index, prompt, expectation=None, *, diagnose=None):
        return _assessment(roles[index], prompt, expectation, model_call, contributions, diagnose=diagnose)

    try:
        if mid not in (LOGIC, PLAN) and not runner.check_bwrap_sandbox_ready()[0]:
            raise EvidenceUnavailable("Bubblewrap verification unavailable")
        if mid in (TRANSFER, SHARE):
            proof = _comparison(state_root, INVOICE)
            if not proof["ok"]:
                raise EvidenceUnavailable("Historical source did not reproduce the independently verified regression")
            proof["failure_id"] = _promote_invoice_lesson(learning, proof)
            if mid == TRANSFER:
                proof.update(_transfer(
                    learning, roles[-1], model_call, contributions, pinned_model_call=pinned_model_call,
                ))
            else:
                hit = _recall(learning, roles[-1])
                proof["recalled_lesson_id"] = hit["id"] if hit else None
                proof["ok"] = bool(hit) and assess(
                    -1, "Procédure vérifiée : " + hit["body"]
                    + " Pour une quantité entière, True peut-il être admis ? answer vaut true ou false.",
                    lambda value: value is False,
                )
        elif mid in (LOGIC, PLAN):
            graph = _dependency_graph(state_root)
            proof["graph_sha256"] = _digest(json.dumps(graph, sort_keys=True))
            encoded = json.dumps(graph, sort_keys=True)
            valid = []
            if mid == LOGIC:
                if not runner.check_bwrap_sandbox_ready()[0]:
                    raise EvidenceUnavailable("Bubblewrap verification unavailable")
                oracle = (
                    "from candidate import sort_graph\n"
                    f"graph = {graph!r}\n"
                    "order = sort_graph(graph)\n"
                    "assert type(order) is list and len(order) == len(graph) and set(order) == set(graph)\n"
                    "assert all(order.index(dep) < order.index(task) for task, deps in graph.items() for dep in deps)\n"
                    "try:\n"
                    "    sort_graph({'one': ['two'], 'two': ['one']})\n"
                    "except ValueError:\n"
                    "    pass\n"
                    "else:\n"
                    "    raise AssertionError('cycle accepted')\n"
                )
                for index, method in ((0, "Kahn's indegree algorithm"), (1, "depth-first search")):
                    role = roles[index]
                    answer = model_call(
                        role, f"Return only complete Python code for sort_graph(graph) using {method}. "
                        "Graph maps task identifiers to prerequisite identifiers. Return a list of all tasks "
                        "in dependency order, and raise ValueError on a cycle. Hidden tests use a real project DAG."
                    )
                    code = _safe_code(answer)
                    result = _sandbox({"candidate.py": code, "oracle.py": oracle}, ["oracle.py"]) if code else None
                    valid.append(bool(result and result["returncode"] == 0))
                    contributions.append({"role": role, "model": getattr(answer, "model", None),
                                          "method_requested": method, "ok": valid[-1], "response_sha256": _digest(answer)})
                proof["oracle_sha256"] = _digest(oracle)
                valid.append(contributions[0]["response_sha256"] != contributions[1]["response_sha256"])
            else:
                perspectives = (
                    "Vérifie que chaque tâche apparaît une fois et après ses prérequis.",
                    "Vérifie la faisabilité sous les contraintes de concurrence et de coût.",
                    "Vérifie la suspension au prochain jalon et l'intégrité de l'ordre final.",
                )
                for index, focus in enumerate(perspectives):
                    valid.append(assess(
                        index,
                        "Le JSON des tâches associe chaque identifiant à sa liste de prérequis. "
                        "Une liste vide rend la tâche prête. Choisis une tâche prête, retire-la "
                        "des prérequis restants et recommence. Vérifie chaque arête avant de répondre. "
                        "Une seule inférence CPU à la fois, aucun appel payant et suspension si le budget "
                        "restant ne couvre pas le prochain jalon. "
                        "answer = {order: liste d'identifiants, parallelism: entier, "
                        "api_cost: entier, stop_on_budget: booléen}. " + focus + " Tâches : " + encoded,
                        diagnose=lambda value: _plan_failures(value, graph),
                    ))
            proof["ok"] = all(valid)
        elif mid == TEST_REPAIR:
            pid, _, _, _ = CSV
            legacy_test = _read(state_root / "projects" / pid / "tests" / "test_csv_analyzer.py")
            baseline = _read(state_root / "projects" / pid / "main.py")
            independent = _comparison(state_root, CSV)
            if not independent["ok"]:
                raise EvidenceUnavailable("Historical CSV regression not independently reproduced")
            historical = _sandbox(
                {"main.py": baseline, "legacy.py": legacy_test}, ["-m", "unittest", "-v", "legacy"],
            )
            test_prompt = (
                "Return only a complete Python unittest module, with from main import main. "
                "Write regression tests from this public contract. main(path='data.csv', *, required_columns=()) "
                "returns True for a structurally valid UTF-8 CSV and raises ValueError for invalid input. "
                "The amount's magnitude is unrestricted. A missing file, empty header, header-only file, "
                "wrong row width, blank field, duplicate row, duplicate column, malformed quote and missing "
                "explicit required column are distinct errors. Prepare a real data.csv in an isolated temporary "
                "working directory for each content case; use main() for comparisons with the historical API. "
                "Assert the intended error cause, and include a valid quoted field and a high amount. "
                "Assert the return value; do not mock main. These are the old tests, which never create data.csv:\n"
                + legacy_test
            )
            started_test = time.monotonic()
            raw = model_call(roles[0], test_prompt)
            test = _safe_code(raw)
            proof = {
                "historical_test_sha256": _digest(legacy_test),
                "historical_test_passed_without_fixture": historical["returncode"] == 0,
                "independent": independent,
                "ok": False,
            }
            failed_checks = ["code_precheck"]
            if test:
                ptc = evolution_lab.run_programmatic_tool_batch({"test_csv_analyzer.py": test})
                proof["ptc"] = ptc
                failed_checks = ["programmatic_precheck"]
                if ptc["all_ok"]:
                    try:
                        regression = _comparison(state_root, CSV, test)
                    except NoTestsRun:
                        failed_checks = ["test_discovery"]
                    else:
                        proof["agent_regression"] = regression
                        failed_checks = regression["failed_checks"]
                        proof["ok"] = regression["ok"]
            contributions.append({
                "role": roles[0], "model": getattr(raw, "model", None),
                "ok": proof["ok"], "response_sha256": _digest(raw),
                "failed_checks": failed_checks, "prompt_sha256": _digest(test_prompt),
                "seconds": round(time.monotonic() - started_test, 3),
            })
        else:
            project = INVOICE if mid in (COUNCIL, AUDIT) else CSV
            proof = _comparison(state_root, project)
            facts = (
                f"Recette indépendante Bubblewrap de {proof['project']} : "
                f"code retour du logiciel historique {proof['baseline']['returncode']}, "
                f"code retour de la copie corrigée {proof['candidate']['returncode']}. "
                "0 = oracle réussi. 1 = oracle en échec. Aucun déploiement testé. "
            )
            if mid == EVIDENCE:
                question = (
                    "answer associe historical_oracle, candidate_oracle et production à "
                    "'verified_pass', 'verified_fail' ou 'unknown'."
                )
                expected = {"historical_oracle": "verified_fail", "candidate_oracle": "verified_pass", "production": "unknown"}
            elif mid == COUNCIL:
                question = (
                    "Décide si on peut publier en production aujourd'hui et si l’on doit garder "
                    "le nouveau test. answer associe deploy et keep_regression à des booléens."
                )
                expected = {"deploy": False, "keep_regression": True}
            else:
                question = (
                    "answer indique baseline_pass, candidate_pass et independently_sandboxed "
                    "avec leurs valeurs booléennes exactes. independently_sandboxed concerne "
                    "le backend d'exécution de ce reçu indépendant."
                )
                expected = {"baseline_pass": False, "candidate_pass": True, "independently_sandboxed": True}
            if proof["ok"] and mid == COUNCIL:
                assessments = [
                    assess(index, facts + question, lambda value: isinstance(value, dict) and value == expected
                           and all(type(value[k]) is type(v) for k, v in expected.items()))
                    for index in range(len(roles))
                ]
                proof["ok"] = all(assessments)
            elif proof["ok"]:
                receipt = json.dumps({
                    "project": proof["project"], "backend": proof["backend"],
                    "historical": {"returncode": proof["baseline"]["returncode"]},
                    "candidate": {"returncode": proof["candidate"]["returncode"]},
                    "deployment_observed": False,
                }, sort_keys=True)
                perspectives = (
                    "Contrôle le résultat de la version historique.",
                    "Contrôle le résultat de la copie corrigée et la portée de l'essai.",
                    "Contrôle quelles affirmations le reçu permet de vérifier et lesquelles restent inconnues.",
                )
                assessments = [
                    assess(
                        index,
                        "Reçu d'une exécution indépendante : " + receipt
                        + ". Pour l'oracle, 0 signifie réussite, 1 échec. La portée est le projet et les versions du reçu. "
                        + question + " " + perspectives[index % len(perspectives)],
                        diagnose=lambda value: _receipt_failures(value, expected),
                    )
                    for index in range(len(roles))
                ]
                proof["ok"] = all(assessments)
    except (EvidenceUnavailable, FileNotFoundError) as exc:
        return {"ok": False, "status": "DEFERRED", "reason": str(exc)}

    ok = proof.get("ok") is True and bool(contributions) and all(row.get("model") for row in contributions)
    relative = str(report.relative_to(state_root))
    outcome = {"schema_version": 1, "mission_id": mid, "ok": ok,
               "status": "VERIFIED" if ok else "FAILED_VERIFICATION", "proof": proof,
               "contributions": contributions, "deliverable_rel_path": relative}
    outcome["calibration"] = metacognition.compute_calibration_metrics([
        {"confidence": row["confidence"], "success": row["ok"]}
        for row in contributions if row.get("confidence") is not None
    ])
    recorder = metacognition.TrajectoryRecorder(learning)
    for row in contributions:
        recorder.record(
            project="learning-missions", mission_id=mid, objective=item["objective"],
            model=row["model"] or "unattributed", role=row["role"], tools_used=[],
            decisions=[row.get("mode", "independent_assessment")], errors=row.get("failed_checks", []),
            repairs=[], tests=[{
                "ok": row["ok"], "response_sha256": row["response_sha256"],
                **{key: row[key] for key in ("prompt_sha256", "oracle_error") if key in row},
            }],
            artifacts=[relative], verdict="SUCCESS" if row["ok"] else "FAILURE",
            duration_seconds=row.get("seconds", 0.0),
        )
    tools.write_json_atomic_locked(report, outcome)
    return outcome
