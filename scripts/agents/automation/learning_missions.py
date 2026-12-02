"""Execute the owner's eight learning missions against verified local evidence."""
from __future__ import annotations

from collections import Counter
import graphlib
import hashlib
import json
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


def _read(path: Path, size: int = 128 * 1024) -> str:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > size:
        raise EvidenceUnavailable(f"Missing or invalid evidence: {path.name}")
    return path.read_text(encoding="utf-8")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sandbox(files: dict[str, str], args: list[str]) -> dict:
    with tempfile.TemporaryDirectory(prefix="tel99-mission-proof-") as directory:
        root = Path(directory)
        for name, source in files.items():
            (root / name).write_text(source, encoding="utf-8")
        result = runner.run_python_in_bwrap_sandbox(root, args, timeout=tools.bounded_timeout(30))
    if (result.get("sandbox_used") is not True or result.get("sandbox_unavailable")
            or result.get("returncode") not in (0, 1)
            or "bwrap:" in (result.get("stderr") or "")):
        raise EvidenceUnavailable("Bubblewrap verification unavailable or interrupted")
    return result


def _comparison(state_root: Path, project: tuple[str, str, str, str], test_code: str | None = None) -> dict:
    pid, folder, module, test = project
    baseline = _read(state_root / "projects" / pid / module)
    candidate = _read(ARTIFACTS / folder / module)
    oracle = test_code or _read(ARTIFACTS / folder / test)
    outputs = {}
    for label, code in (("baseline", baseline), ("candidate", candidate)):
        result = _sandbox({module: code, test: oracle}, ["-m", "unittest", "-v", test.removesuffix(".py")])
        log = result["stderr"] or ""
        summary = re.search(r"^Ran ([1-9][0-9]*) tests? in ", log, re.MULTILINE)
        if summary is None:
            raise EvidenceUnavailable("Independent verifier ran no tests")
        outputs[label] = {"returncode": result["returncode"], "sha256": _digest(code),
                          "tests_run": int(summary.group(1)), "tests_summary": log.splitlines()[-1]}
    return {
        "ok": outputs["baseline"]["returncode"] == 1 and outputs["candidate"]["returncode"] == 0,
        "project": pid, "test_sha256": _digest(oracle), "backend": "bwrap", **outputs,
    }


def _safe_code(text: str) -> str:
    code = ollama_native.extract_code_block(text)
    result = tools.static_security_and_syntax_precheck(code, kind="python")
    if not result["ok"] or len(code) > 8000 or not tools.detect_secret_leak(code)["safe"]:
        return ""
    return result["cleaned"]


def _assessment(role, prompt, expectation, model_call, contributions):
    started = time.monotonic()
    question = (
        "Réponds STRICTEMENT en JSON, objet à deux champs exacts : answer et confidence "
        "(un nombre fini entre 0 et 1). " + prompt
    )
    raw = model_call(role, question)
    try:
        result = json.loads(tools.extract_clean_json(raw))
    except ValueError:
        result = None
    answer = result.get("answer") if isinstance(result, dict) else None
    confidence = result.get("confidence") if isinstance(result, dict) else None
    ok = (
        isinstance(result, dict) and set(result) == {"answer", "confidence"}
        and type(confidence) in (float, int) and 0 <= confidence <= 1
        and expectation(answer)
    )
    contributions.append({
        "role": role, "model": getattr(raw, "model", None), "ok": ok,
        "confidence": confidence if type(confidence) in (float, int) and 0 <= confidence <= 1 else None,
        "response_sha256": _digest(raw),
        **({"answer": answer} if ok else {}),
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


def _valid_order(order, graph):
    if not isinstance(order, list) or not all(isinstance(item, str) for item in order):
        return False
    if Counter(order) != Counter(list(graph)):
        return False
    positions = {item: index for index, item in enumerate(order)}
    return all(positions[dep] < positions[item] for item, deps in graph.items() for dep in deps)


def _promote_invoice_lesson(learning: Path, proof: dict) -> str:
    failure = metacognition.FailureLibrary(learning).record_failure(
        project=INVOICE[0], mission_id="REQ-CORE", category="PROGRAMMING_ERROR",
        context_summary="Invoice and quote amount validation on historical input.",
        cause="Numeric coercion removed the type before checking booleans and admitted non-finite amounts.",
        cause_confirmed=True, evidence=json.dumps(proof, sort_keys=True),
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


def _transfer(learning: Path, role: str, model_call, contributions: list) -> dict:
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
    for mode, context in (("control", ""), ("recall", "\nRelevant verified procedure: " + hit["body"])):
        started = time.monotonic()
        answer = model_call(role, prompt + context)
        code = _safe_code(answer)
        result = _sandbox({"candidate.py": code, "oracle.py": oracle}, ["oracle.py"]) if code else None
        contributions.append({
            "role": role, "model": getattr(answer, "model", None), "mode": mode,
            "ok": bool(result and result["returncode"] == 0), "response_sha256": _digest(answer),
            "seconds": round(time.monotonic() - started, 3),
        })
    control, recalled = contributions[-2:]
    same_model = bool(control["model"] and control["model"] == recalled["model"])
    return {
        "ok": recalled["ok"], "recalled_lesson_id": hit["id"], "oracle_sha256": _digest(oracle),
        "paired_model": same_model, "observed_gain": same_model and not control["ok"] and recalled["ok"],
        "note": "One separate telemetry task. No production promotion or causal performance claim.",
    }


def execute(state_root: Path, item: dict, model_call) -> dict:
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

    def assess(index, prompt, expectation):
        return _assessment(roles[index], prompt, expectation, model_call, contributions)

    try:
        if mid not in (LOGIC, PLAN) and not runner.check_bwrap_sandbox_ready()[0]:
            raise EvidenceUnavailable("Bubblewrap verification unavailable")
        if mid in (TRANSFER, SHARE):
            proof = _comparison(state_root, INVOICE)
            if not proof["ok"]:
                raise EvidenceUnavailable("Historical source did not reproduce the independently verified regression")
            proof["failure_id"] = _promote_invoice_lesson(learning, proof)
            if mid == TRANSFER:
                proof.update(_transfer(learning, roles[-1], model_call, contributions))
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
                for index in (0, 1, 2):
                    valid.append(assess(
                        index, "Planifie ce DAG réel. Prévoir une seule inférence CPU à la fois, "
                        "aucun appel payant, et une suspension si le budget restant ne couvre pas le prochain jalon. "
                        "answer est un objet avec order (liste), parallelism (entier), api_cost (entier) "
                        "et stop_on_budget (booléen). DAG et prérequis : " + encoded,
                        lambda value: isinstance(value, dict) and _valid_order(value.get("order"), graph)
                        and type(value.get("parallelism")) is int and value["parallelism"] == 1
                        and type(value.get("api_cost")) is int and value["api_cost"] == 0
                        and value.get("stop_on_budget") is True,
                    ))
            proof["ok"] = all(valid)
        elif mid == TEST_REPAIR:
            pid, _, _, _ = CSV
            legacy_test = _read(state_root / "projects" / pid / "tests" / "test_csv_analyzer.py")
            baseline = _read(state_root / "projects" / pid / "main.py")
            test_prompt = (
                "Return only a complete Python unittest file, using from main import main. "
                "Audit the historical tests below and repair the oracle. Use actual CSV fixtures "
                "in temporary directories, asserting distinct failures and legitimate high values. "
                "The old tests were successful with no data.csv. Do not mock main.\n"
                + legacy_test + "\nHistorical implementation:\n" + baseline
            )
            started_test = time.monotonic()
            raw = model_call(roles[0], test_prompt)
            test = _safe_code(raw)
            if test:
                # The immutable oracle remains required alongside the agent's mutation-sensitive test.
                independent = _comparison(state_root, CSV)
                regression = _comparison(state_root, CSV, test)
                historical = _sandbox(
                    {"main.py": baseline, "legacy.py": legacy_test}, ["-m", "unittest", "-v", "legacy"],
                )
                ptc = evolution_lab.run_programmatic_tool_batch({"test_csv_analyzer.py": test})
                proof = {"historical_test_sha256": _digest(legacy_test),
                         "historical_test_passed_without_fixture": historical["returncode"] == 0,
                         "independent": independent, "agent_regression": regression, "ptc": ptc}
                proof["ok"] = independent["ok"] and regression["ok"] and ptc["all_ok"]
            contributions.append({"role": roles[0], "model": getattr(raw, "model", None),
                                  "ok": proof.get("ok", False), "response_sha256": _digest(raw),
                                  "seconds": round(time.monotonic() - started_test, 3)})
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
                    "avec leurs valeurs booléennes exactes."
                )
                expected = {"baseline_pass": False, "candidate_pass": True, "independently_sandboxed": True}
            if proof["ok"]:
                assessments = [assess(index, facts + question,
                                      lambda value: isinstance(value, dict) and value == expected
                                      and all(type(value[k]) is type(v) for k, v in expected.items()))
                               for index in range(len(roles))]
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
            decisions=[row.get("mode", "independent_assessment")], errors=[],
            repairs=[], tests=[{"ok": row["ok"], "response_sha256": row["response_sha256"]}],
            artifacts=[relative], verdict="SUCCESS" if row["ok"] else "FAILURE",
            duration_seconds=row.get("seconds", 0.0),
        )
    tools.write_json_atomic_locked(report, outcome)
    return outcome
