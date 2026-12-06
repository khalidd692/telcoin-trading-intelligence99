import json
import tempfile
import time
import signal
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.agents.automation import autonomous_project_runner as runner
from scripts.agents.automation import continuous_learning_worker as worker
from scripts.agents.automation import local_deterministic_tools as tools


class NightSessionRegressions(unittest.TestCase):
    def test_existing_plan_rejects_impossible_python_symbols(self):
        plan = {"contracts": [{"id": "REQ-CORE", "target_file": "main.py"}],
                "mission_meta": {"REQ-CORE": {"required_symbols": ["def", "hashlib.sha256"]}}}
        result = runner.verify_plan_independent(plan, {})
        self.assertFalse(result["ok"])
        self.assertTrue(any("'def'" in issue for issue in result["issues"]))
        self.assertEqual(runner._check_symbol_extension_coherence(
            "main.py", ["def main()", "hashlib.sha256", "async def scan()"]), [])

    def test_rejected_test_does_not_invalidate_accepted_server(self):
        plan = {"server_entry": "main.py", "contracts": [
            {"id": "SRV", "target_file": "main.py"},
            {"id": "TEST", "target_file": "tests/test_core.py"},
        ]}
        implicated = runner._identify_implicated_missions(
            plan, {"tests_ok": False, "server_e2e_ok": False, "server_probe": None},
            statuses={"SRV": "ACCEPTED", "TEST": "REJECTED"},
        )
        self.assertEqual(implicated, ["TEST"])

    def test_expired_budget_preserves_inflight_without_charging_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            item = w.enqueue_mission("Détecteur de doublons", domain="project_build")["item"]

            def stop_project(**kwargs):
                raise tools.SessionDeadlineReached()

            with (patch.object(w, "can_run_background", return_value=(True, "ready")),
                  patch.object(runner, "check_docker_sandbox_ready", return_value=(True, "")),
                  patch.object(runner, "run_autonomous_project", side_effect=stop_project),
                  patch.object(worker, "_notify_owner_local")):
                report = w.run_autonomous_session(authorized_snapshot={}, max_initiatives=1)
            self.assertEqual(report["stop_reason"], "time_budget_exhausted")
            self.assertEqual(report["in_flight"]["id"], item["id"])
            self.assertIsNone(report["productive_seconds"])
            self.assertGreaterEqual(report["elapsed_seconds"], 0)
            self.assertEqual(w.load_mission_queue()["items"][0]["status"], "PENDING")

    def test_bounded_timeout_uses_remaining_budget(self):
        with tools.session_deadline(time.monotonic() + 5):
            self.assertEqual(tools.bounded_timeout(1), 1)
            self.assertLessEqual(tools.bounded_timeout(120), 5)
        with tools.session_deadline(time.monotonic() - 1):
            with self.assertRaises(tools.SessionDeadlineReached):
                tools.bounded_timeout(120)

    @unittest.skipUnless(hasattr(signal, "setitimer"), "POSIX wall-clock timer")
    def test_deadline_unwinds_a_blocking_call_and_restores_alarm(self):
        previous = signal.getsignal(signal.SIGALRM)
        with self.assertRaises(tools.SessionDeadlineReached):
            with tools.session_deadline(time.monotonic() + 0.05, enforce_wall_clock=True):
                time.sleep(2)
        self.assertEqual(signal.getsignal(signal.SIGALRM), previous)

    def test_oldest_domain_is_selected_across_one_action_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            for name in ("research_business", "project_build", "learning_evolution"):
                w.enqueue_mission(f"Mission contrôlée {name}", domain=name)

            def brief(**kwargs):
                item_id = kwargs["authorized_snapshot"]["scheduled_queue_id"]
                w._mark_queue_item_status(item_id, "DONE")
                return {"ok": True, "status": "DONE", "brief_id": item_id}

            with (patch.object(w, "can_run_background", return_value=(True, "ready")),
                  patch.object(w, "run_proactive_cycle", side_effect=brief) as briefs,
                  patch.object(worker, "_notify_owner_local"),
                  patch.object(runner, "check_docker_sandbox_ready", return_value=(True, "")),
                  patch.object(runner, "run_autonomous_project", return_value={"ok": True})):
                for _ in range(3):
                    w.run_autonomous_session(authorized_snapshot={}, max_initiatives=1)
            self.assertEqual(briefs.call_count, 2)
            self.assertEqual({row["status"] for row in w.load_mission_queue()["items"]}, {"DONE"})

    def test_legacy_daily_keys_are_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(Path(tmp))
            w.proactive_state_path.write_text('{"daily_executed_keys":["2026-12-01","2026-12-01"]}')
            self.assertEqual(w.load_proactive_state()["daily_executed_keys"], ["2026-12-01"])

    def test_owner_work_precedes_g6_and_interrupted_work_keeps_its_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            project = w.enqueue_mission("Détecteur local en lecture seule", domain="project_build", priority=1)["item"]
            w.enqueue_mission("Audit précis des briefs", domain="research_business")
            with (patch.object(w, "can_run_background", return_value=(True, "ready")),
                  patch.object(w, "run_verified_g6_chain") as g6,
                  patch.object(worker, "_notify_owner_local"),
                  patch.object(runner, "check_docker_sandbox_ready", return_value=(True, "")),
                  patch.object(runner, "run_autonomous_project",
                               side_effect=[tools.SessionDeadlineReached(), {"ok": True}]) as build):
                for _ in range(2):
                    w.run_autonomous_session(authorized_snapshot={}, max_initiatives=1, model_call=lambda *_: "")
            g6.assert_not_called()
            self.assertEqual(build.call_count, 2)
            self.assertEqual(w.load_mission_queue()["items"][0]["id"], project["id"])
            self.assertEqual(w.load_mission_queue()["items"][0]["status"], "DONE")

    def test_controlled_deadline_returns_running_file_to_ack(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "controlled-deadline"
            plan = {"summary": "A core and independent test", "missions": [
                {"id": "m-core", "target_file": "core.py", "specialist": "tel99-dev",
                 "objective": "Implement a tiny deterministic function.", "required_symbols": ["compute"],
                 "dependencies": []},
                {"id": "m-test", "target_file": "tests/test_core.py", "specialist": "tel99-verifier",
                 "objective": "Test the function with independent assertions.", "dependencies": ["m-core"]},
            ]}

            def suspend(_):
                raise tools.SessionDeadlineReached()

            for _ in range(2):
                with self.assertRaises(tools.SessionDeadlineReached):
                    runner.run_autonomous_project(
                        goal_text="Build a minimal Python module with unittest.",
                        project_dir=project, plan_override=plan, custom_executor=suspend,
                    )
                ledger = project / "state" / "campaign-controlled-deadline" / "ledger" / "kilo-local" / "m-core.json"
                state = json.loads(ledger.read_text())
                self.assertEqual(state["status"], "ACK")
                self.assertFalse(state.get("auto_recovery_count", 0))

            plan_path = project / "artifacts" / "project_plan.json"
            legacy = json.loads(plan_path.read_text())
            legacy["mission_meta"]["m-core"]["required_symbols"] = ["def"]
            plan_path.write_text(json.dumps(legacy))
            blocked = runner.run_autonomous_project(
                goal_text="Build a minimal Python module with unittest.",
                project_dir=project, custom_executor=suspend,
            )
            self.assertTrue(blocked["requires_plan_revision"])
            with patch.object(runner, "generate_plan_with_coordinator",
                              side_effect=tools.SessionDeadlineReached()) as revise:
                with self.assertRaises(tools.SessionDeadlineReached):
                    runner.run_autonomous_project(
                        goal_text="Build a minimal Python module with unittest.",
                        project_dir=project, allow_plan_revision=True, custom_executor=suspend,
                    )
                revise.assert_called_once()


class OwnerLearningDispatchTests(unittest.TestCase):
    def test_verified_evidence_dispatch_bypasses_proposal_and_replays_awaiting_item(self):
        from scripts.agents.automation import learning_missions

        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            q = w.load_mission_queue()
            q["items"] = [{"id": learning_missions.LOGIC, "domain": "learning_evolution",
                           "status": "AWAITING_EVIDENCE", "source": "owner", "title": "DAG"}]
            w.save_mission_queue(q)
            with (patch.object(w, "can_run_background", return_value=(True, "ready")),
                  patch.object(w, "run_proactive_cycle") as proposal,
                  patch.object(worker, "_notify_owner_local"),
                  patch.object(learning_missions, "execute", side_effect=[
                      {"ok": False, "status": "DEFERRED"},
                      {"ok": True, "status": "VERIFIED"},
                  ])):
                first = w.run_autonomous_session(authorized_snapshot={}, max_initiatives=1, model_call=lambda *_: "")
                self.assertEqual(first["actions"][0]["status"], "DEFERRED")
                self.assertEqual(w.load_mission_queue()["items"][0]["status"], "AWAITING_EVIDENCE")
                w.run_autonomous_session(authorized_snapshot={}, max_initiatives=1, model_call=lambda *_: "")
            proposal.assert_not_called()
            self.assertEqual(w.load_mission_queue()["items"][0]["status"], "DONE")

    def test_json_discovery_precedes_code_and_uses_json_response_format(self):
        from scripts.agents.automation import provider_router as pr
        captured = {}

        class FakeProvider:
            last_metadata = {"done_reason": "stop"}

            def __init__(self, **kwargs):
                captured["init"] = kwargs

            def complete(self, *, system, prompt, response_format=None):
                captured["system"] = system
                captured["response_format"] = response_format
                return '{"answer": {"deploy": false, "keep_regression": true}, "confidence": 0.95}'

        with patch.object(worker.ollama_native, "OllamaNativeProvider", FakeProvider), \
             patch.object(pr, "resolve_local_model_for_role", return_value=("nemotron-3.5-bolt:e4b", {})):
            out = worker._ollama_model_call(
                "tel99-coordination",
                "Réponds STRICTEMENT en JSON. code retour 1, nouveau test Python.",
                model="auto",
            )
        self.assertEqual(captured["response_format"], "json")
        self.assertNotIn("Return only clean", captured["system"])
        self.assertEqual(captured["init"]["model"], "ministral-3:8b")
        self.assertEqual(getattr(out, "model", None), "ministral-3:8b")

    def test_recall_verified_methods_preserves_control_arm_and_recalls_methods(self):
        self.assertEqual(worker._recall_verified_methods("Define normalize_sample_rate(config)"), "")
        hint = worker._recall_verified_methods("Planifie ce DAG réel. DAG et prérequis : {}")
        self.assertIsInstance(hint, str)

    def test_explicit_code_prompt_not_overridden_by_business_word_and_thermal_error_not_swallowed(self):
        from scripts.agents.automation import provider_router as pr
        from scripts.agents.native.provider import ProviderError

        captured = {}

        class FakeProvider:
            last_metadata = {"done_reason": "stop"}

            def __init__(self, **kwargs):
                captured["model"] = kwargs["model"]

            def complete(self, *, system, prompt, response_format=None):
                captured["system"] = system
                return "def f(x):\n    return float(x)\n"

        with patch.object(worker.ollama_native, "OllamaNativeProvider", FakeProvider), \
             patch.object(pr, "resolve_local_model_for_role", return_value=("nemotron-3.5-bolt:e4b", {})):
            out = worker._ollama_model_call(
                "tel99-dev",
                "Return ONLY complete Python code. Reject overflow before applying business bounds.",
                model="auto",
            )
        self.assertEqual(captured["model"], "ministral-3:8b")
        self.assertIn("Return only clean", captured["system"])
        self.assertEqual(getattr(out, "model", None), "ministral-3:8b")

        calls = []

        class ThermalFailProvider:
            last_metadata = {}

            def __init__(self, **kwargs):
                calls.append(kwargs["model"])

            def complete(self, *, system, prompt, response_format=None):
                raise ProviderError("thermal_headroom_unconfirmed: CPU=86 GPU=79")

        with patch.object(worker.ollama_native, "OllamaNativeProvider", ThermalFailProvider), \
             patch.object(pr, "resolve_local_model_for_role", side_effect=[("nemotron-3.5-bolt:e4b", {}), ("mimo-v2.6:9b-q4_K_M", {})]):
            with self.assertRaises(ProviderError):
                worker._ollama_model_call("tel99-dev", "Return ONLY complete Python code.", model="auto")
        self.assertEqual(len(calls), 1)


class CognitiveEvolutionWiringTests(unittest.TestCase):
    def test_evolution_cycle_in_session_passes_model_call_and_separates_smoke_from_learning(self):
        from scripts.agents.automation import intellectual_evaluation as ie

        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            seen_models = []

            def fake_call(role, prompt, model="mock-ministral"):
                seen_models.append((role, model))
                if "parse_age" in prompt:
                    return worker._OllamaReply(
                        "def parse_age(val):\n"
                        "    if isinstance(val, bool) or not isinstance(val, int) or not (0 <= val <= 130):\n"
                        "        raise ValueError('bad')\n"
                        "    return val\n",
                        model,
                    )
                if "clamp_pct" in prompt:
                    return worker._OllamaReply(
                        "import math\n"
                        "def clamp_pct(val):\n"
                        "    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):\n"
                        "        raise ValueError('bad')\n"
                        "    return float(max(0.0, min(100.0, val)))\n",
                        model,
                    )
                return worker._OllamaReply('{"answer": {}, "confidence": 0.5}', model)

            st = w.load_state()
            st["g6_chain_proven"] = True
            st["transfer_verified"] = True
            w.save_state(st)
            fake_rec = {
                "ok": True, "status": "VERIFIED", "model": "mock-ministral",
                "failed_checks": [], "seconds": 0.1, "response_sha256": "0" * 64,
                "request_settings_sha256": "1" * 64,
            }
            with patch.object(w, "can_run_background", return_value=(True, "ready")), \
                 patch.object(ie, "run_case", side_effect=[
                     {**fake_rec, "ok": False, "status": "FAILED_VERIFICATION", "failed_checks": ["oracle"]},
                     fake_rec,
                     {**fake_rec, "ok": False, "status": "FAILED_VERIFICATION", "failed_checks": ["oracle"]},
                     fake_rec,
                 ]), \
                 patch.object(worker, "_notify_owner_local"):
                report = w.run_autonomous_session(
                    authorized_snapshot={}, max_minutes=10, max_initiatives=2,
                    model_call=lambda r, p: fake_call(r, p),
                    pinned_model_call=fake_call,
                    probe_engines=False,
                    build_queued_projects=False,
                )
            self.assertTrue(any(a["mode"] == "learning_reserved_eval" for a in report["actions"]))
            self.assertTrue(any(a["mode"] == "evolution" for a in report["actions"]))
            evo_json = json.loads((Path(tmp) / "learning" / "evolution_report.json").read_text(encoding="utf-8"))
            self.assertFalse(evo_json["smoke_checks_only"]["counted_as_learning"])
            self.assertEqual(evo_json["smoke_checks_only"]["agent_academy_scope"], "curriculum_audit_only")
            self.assertTrue(evo_json["real_learning_verified"]["counted_as_learning"])
            self.assertTrue(evo_json["real_learning_verified"]["smoke_tests_excluded"])
            self.assertNotEqual(evo_json["champion_challenger"].get("action"), "NOT_EVALUATED")
            self.assertTrue(seen_models)

    def test_reserved_eval_rotates_all_12_roles_and_preserves_control_purity(self):
        from scripts.agents.automation import intellectual_evaluation as ie

        # Control arm purity for reserved Dossier prompts without Procédure à appliquer
        self.assertEqual(worker._recall_verified_methods("Dossier 0123456. Planifie ce DAG et prérequis."), "")

        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            roles_seen = []
            families_seen = set()

            def stub_run_case(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "mock-8b", "ok": bool(method_context),
                    "status": "VERIFIED" if method_context else "FAILED_VERIFICATION",
                    "failed_checks": [] if method_context else ["oracle"],
                    "seconds": 0.05, "response_sha256": "a" * 64,
                    "request_settings_sha256": "1" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_run_case):
                for _ in range(12):
                    res = w.run_reserved_intellectual_slot(
                        model_call=lambda r, p: worker._OllamaReply("x", "mock-8b"),
                        pinned_model_call=lambda r, p, model="mock-8b": worker._OllamaReply("x", model),
                    )
                    roles_seen.append(res["role"])
                    families_seen.add(res["family"])
                    self.assertTrue(res["paired_model"])
                    self.assertTrue(res["observed_gain"])
            self.assertEqual(len(set(roles_seen)), 12)
            self.assertEqual(families_seen, set(ie.FAMILIES))
            receipts_lines = (Path(tmp) / "learning" / "reserved_eval_receipts.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(receipts_lines), 12)

    def test_session_history_and_daily_category_balance_prevent_overwriting_and_starvation(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            w.enqueue_mission("Projet lourd 1", domain="project_build", priority=0.95)
            w.enqueue_mission("Projet lourd 2", domain="project_build", priority=0.95)
            w.enqueue_mission("Étude stratégique micro-SaaS", domain="research_business", priority=0.8)

            def brief(**kwargs):
                item_id = kwargs["authorized_snapshot"]["scheduled_queue_id"]
                w._mark_queue_item_status(item_id, "DONE")
                return {"ok": True, "status": "DONE", "brief_id": item_id}

            with patch.object(w, "can_run_background", return_value=(True, "ready")), \
                 patch.object(w, "run_proactive_cycle", side_effect=brief) as briefs, \
                 patch.object(worker, "_notify_owner_local"), \
                 patch.object(runner, "check_docker_sandbox_ready", return_value=(True, "")), \
                 patch.object(runner, "run_autonomous_project", return_value={"ok": True}):
                s1 = w.run_autonomous_session(authorized_snapshot={}, max_minutes=5, max_initiatives=2)
                s2 = w.run_autonomous_session(authorized_snapshot={}, max_minutes=5, max_initiatives=2)

            self.assertGreaterEqual(briefs.call_count, 1)
            self.assertIn("time_by_category_seconds", s1)
            self.assertIn("daily_category_shares", s2)
            self.assertTrue(s2["verified_learning_summary"]["smoke_tests_excluded"])
            hist_dir = Path(tmp) / "learning" / "session_history"
            session_files = sorted(hist_dir.glob("session-*.json"))
            daily_files = sorted(hist_dir.glob("daily-*.json"))
            self.assertEqual(len(session_files), 2)
            self.assertEqual(len(daily_files), 1)
            daily = json.loads(daily_files[0].read_text(encoding="utf-8"))
            self.assertEqual(daily["sessions_count"], 2)

    def test_timeout_cap_and_repeated_attempt_prevent_multi_wave_burn(self):
        import os
        from scripts.agents.native.provider import ProviderError

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "stuck-tests"
            plan = {"summary": "Core + stuck test", "missions": [
                {"id": "m-core", "target_file": "core.py", "specialist": "tel99-dev",
                 "objective": "Implement core.", "required_symbols": ["compute"], "dependencies": []},
                {"id": "unit-tests", "target_file": "tests/test_app.py", "specialist": "tel99-verifier",
                 "objective": "Test broken upstream module.", "required_symbols": ["unittest"], "dependencies": ["m-core"]},
            ]}

            # 1. Core accepted, then unit-tests hits 2 timeouts -> MISSION_TIMEOUT_CAP without refunding attempts or wave 2
            test_calls = []

            def timeout_call(**kwargs):
                if "core.py" in kwargs.get("system", ""):
                    return ("```python\ndef compute(x):\n    return x\n```",
                            "ollama", "ministral-3:8b", 0, {"done_reason": "stop"})
                test_calls.append(kwargs.get("exclude_models", ()))
                raise ProviderError("Ollama request timed out")

            def verify_core_ok_test_fail(root, target_rel, **kwargs):
                if target_rel == "core.py":
                    return {"ok": True, "security_ok": True, "sandbox_used": True, "error": None,
                            "checks_passed": ["exists", "ast_syntax"], "verifiers_run": ["ast"]}
                return {"ok": False, "security_ok": True, "sandbox_used": True,
                        "error": "unittest failed (rc=1): AttributeError: no attribute 'rules'",
                        "checks_passed": ["exists"], "verifiers_run": ["unittest"]}

            with patch.dict(os.environ, {"TEL99_OLLAMA_NUM_GPU": "0"}), \
                 patch.object(runner, "_call_model", side_effect=timeout_call), \
                 patch.object(runner, "verify_delivered_file", side_effect=verify_core_ok_test_fail):
                res_to = runner.run_autonomous_project(
                    goal_text="Build a Python module with unittest.", project_dir=project, plan_override=plan,
                    require_sandbox=False, max_replan_rounds=2, preserve_accepted=True,
                )
            self.assertFalse(res_to["ok"])
            self.assertEqual(len(test_calls), 2)
            # Slow 14B model excluded automatically under TEL99_OLLAMA_NUM_GPU=0
            self.assertIn("deepseek-r1:14b", test_calls[0])
            att_rows = json.loads((project / "artifacts" / "attempts" / "unit-tests.json").read_text(encoding="utf-8"))["attempts"]
            self.assertIn("MISSION_TIMEOUT_CAP:", att_rows[-1]["error"])

            # 2. Repeated identical failing test stops on attempt 2 without wave 2
            project2 = Path(tmp) / "repeat-tests"
            rep_calls = []

            def repeat_call(**kwargs):
                if "core.py" in kwargs.get("system", ""):
                    return ("```python\ndef compute(x):\n    return x\n```",
                            "ollama", "ministral-3:8b", 0, {"done_reason": "stop"})
                rep_calls.append(1)
                return ("```python\nimport unittest\nclass T(unittest.TestCase):\n    def test_x(self): self.assertTrue(False)\n```",
                        "ollama", "ministral-3:8b", 0, {"done_reason": "stop"})

            with patch.object(runner, "_call_model", side_effect=repeat_call), \
                 patch.object(runner, "verify_delivered_file", side_effect=verify_core_ok_test_fail):
                res_rep = runner.run_autonomous_project(
                    goal_text="Build a Python module with unittest.", project_dir=project2, plan_override=plan,
                    require_sandbox=False, max_replan_rounds=2, preserve_accepted=True,
                )
            self.assertFalse(res_rep["ok"])
            self.assertEqual(len(rep_calls), 2)
            att_rows2 = json.loads((project2 / "artifacts" / "attempts" / "unit-tests.json").read_text(encoding="utf-8"))["attempts"]
            self.assertTrue(att_rows2[-1]["repeated"])
            self.assertIn("REPEATED_ATTEMPT:", att_rows2[-1]["error"])

    def test_measurement_integrity_transport_errors_and_cc_min_sample(self):
        from scripts.agents.automation import intellectual_evaluation as ie

        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)

            # 1. Transport error must NEVER count as real learning or comparable pair, yet must advance cursor
            def transport_boom(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                raise RuntimeError("Ollama native API unavailable (ConnectionRefusedError)")

            with patch.object(w, "can_run_background", return_value=(True, "ready")), \
                 patch.object(ie, "run_case", side_effect=transport_boom):
                evo_err = w.run_evolution_cycle(
                    model_call=lambda r, p: worker._OllamaReply("x", "ministral-3:8b"),
                    probe_engines=False,
                )
            self.assertFalse(evo_err["real_learning_verified"]["counted_as_learning"])
            self.assertFalse(evo_err["comparable_pair"])
            self.assertGreaterEqual(evo_err["transport_errors"], 1)
            self.assertEqual(evo_err["champion_challenger"]["action"], "NOT_EVALUATED")
            st = w.load_state()
            self.assertEqual(st["reserved_eval_cursor"]["slot_index"], 1)
            self.assertEqual(st["reserved_eval_cursor"]["total_pairs"], 0)

            # 2. Fewer than 3 comparable pairs -> HOLD_INSUFFICIENT_SAMPLE
            def stub_gain(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "ministral-3:8b", "ok": bool(method_context),
                    "status": "VERIFIED" if method_context else "FAILED_VERIFICATION",
                    "failed_checks": [] if method_context else ["oracle"],
                    "seconds": 0.05, "response_sha256": "b" * 64,
                    "request_settings_sha256": "1" * 64,
                }

            with patch.object(w, "can_run_background", return_value=(True, "ready")), \
                 patch.object(ie, "run_case", side_effect=stub_gain):
                evo1 = w.run_evolution_cycle(
                    model_call=lambda r, p: worker._OllamaReply("x", "ministral-3:8b"),
                    pinned_model_call=lambda r, p, model="ministral-3:8b": worker._OllamaReply("x", model),
                    probe_engines=False,
                )
            self.assertTrue(evo1["real_learning_verified"]["counted_as_learning"])
            self.assertTrue(evo1["learning_verified"])
            self.assertEqual(evo1["champion_challenger"]["action"], "HOLD_INSUFFICIENT_SAMPLE")
            self.assertEqual(evo1["champion_challenger"]["min_required"], 3)

            # 3. Reach 3 comparable pairs for same (family, method_version) -> Champion-Challenger evaluates cohort
            fam = evo1["real_learning_verified"]["reserved_eval"]["family"]
            ver = evo1["real_learning_verified"]["reserved_eval"]["method_version"]
            with patch.object(w, "can_run_background", return_value=(True, "ready")), \
                 patch.object(ie, "run_case", side_effect=stub_gain):
                w.run_reserved_intellectual_slot(
                    model_call=lambda r, p: worker._OllamaReply("x", "ministral-3:8b"),
                    pinned_model_call=lambda r, p, model="ministral-3:8b": worker._OllamaReply("x", model),
                    override_family=fam, method_version_override=ver, advance_cursor=False,
                )
                w.run_reserved_intellectual_slot(
                    model_call=lambda r, p: worker._OllamaReply("x", "ministral-3:8b"),
                    pinned_model_call=lambda r, p, model="ministral-3:8b": worker._OllamaReply("x", model),
                    override_family=fam, method_version_override=ver, advance_cursor=False,
                )
                evo3 = w.run_evolution_cycle(model_call=None, probe_engines=False)
            self.assertGreaterEqual(evo3["champion_challenger"]["comparable_pairs"], 3)
            self.assertNotIn(evo3["champion_challenger"]["action"], ("NOT_EVALUATED", "HOLD_INSUFFICIENT_SAMPLE"))

    def test_pedagogical_cycle_retention_schedule_and_immutable_daily_rollup(self):
        from scripts.agents.automation import intellectual_evaluation as ie

        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            calls_roles = []

            def fake_call(role, prompt, model="ministral-3:8b"):
                calls_roles.append(role)
                if "Réponds STRICTEMENT en JSON" in prompt:
                    return worker._OllamaReply(
                        json.dumps({
                            "verdict": "PASS",
                            "causal_axis": "contract",
                            "defect_evidence": "Contrat vérifié, manque de borne supérieure explicite.",
                            "blind_spot_evidence": "Risque silencieux: bool sous-classe de int en Python.",
                            "preventive_rule": "Toujours rejeter bool avant tout contrôle numérique.",
                        }),
                        model,
                    )
                return worker._OllamaReply(
                    "Contrat: vérifier types et bornes. Étapes: valider, exécuter, prouver. Piège: bool sous-type de int.",
                    model,
                )

            def stub_gain(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "ministral-3:8b", "ok": bool(method_context),
                    "status": "VERIFIED" if method_context else "FAILED_VERIFICATION",
                    "failed_checks": [] if method_context else ["oracle"],
                    "seconds": 0.05, "response_sha256": "c" * 64,
                    "request_settings_sha256": "1" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_gain):
                res = w.run_pedagogical_learning_cycle(
                    model_call=lambda r, p: fake_call(r, p),
                    pinned_model_call=fake_call,
                    role="tel99-mobile",
                    family="evidence",
                )
            self.assertTrue(res["comparable_pair"])
            self.assertTrue(res["observed_gain"])
            self.assertTrue(res["acquisition_verified"])
            self.assertTrue(res["promoted_memory_id"])
            self.assertEqual(len(res["retention_scheduled"]), 2)
            # Independent critic role must differ from target role
            self.assertEqual(res["pedagogical_cycle"]["role"], "tel99-mobile")
            self.assertNotEqual(res["pedagogical_cycle"]["critic_role"], "tel99-mobile")
            # Mark J+1 retention check as due and execute it
            sched_path = Path(tmp) / "learning" / "retention_schedule.json"
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            sched["items"][0]["due_at_ts"] = 1.0
            sched_path.write_text(json.dumps(sched), encoding="utf-8")
            with patch.object(ie, "run_case", side_effect=stub_gain):
                ret_res = w._run_due_retention_check(
                    model_call=lambda r, p: fake_call(r, p),
                    pinned_model_call=fake_call,
                )
            self.assertIsNotNone(ret_res)
            self.assertEqual(ret_res["retention_check"]["status"], "PASSED_MEMORY_ASSISTED")
            self.assertFalse(ret_res["retention_check"]["retained"])
            self.assertTrue(ret_res["retention_check"]["retained_with_memory"])

    def test_ast_node_symbol_rejection_and_selective_upstream_reopen(self):
        # 1. AST node class names must be rejected on .py contracts
        bad = runner._check_symbol_extension_coherence("src/log_analyzer.py", ["FunctionDef", "ClassDef", "def"])
        self.assertEqual(len(bad), 3)
        good = runner._check_symbol_extension_coherence("src/log_analyzer.py", ["LogAnalyzer", "parse_line"])
        self.assertEqual(good, [])

        # 2. Selective upstream reopen identifies ACCEPTED app/main.py on AttributeError traceback
        contracts = [
            {"id": "core-app", "target_file": "app/main.py"},
            {"id": "unit-tests", "target_file": "tests/test_app.py"},
        ]
        statuses = {"core-app": "ACCEPTED", "unit-tests": "REJECTED"}
        post_ver = {
            "tests_ok": False,
            "tests_output": (
                'Traceback (most recent call last):\n'
                '  File "/workspace/tests/test_app.py", line 12, in test_classify\n'
                '    c.classify("invoice")\n'
                '  File "/workspace/app/main.py", line 25, in classify\n'
                "    for r in self.rules:\n"
                "AttributeError: 'DocumentClassifier' object has no attribute 'rules'\n"
            ),
        }
        up = runner._find_behavioral_upstream_implicated(contracts, post_ver, statuses)
        self.assertEqual(up, ["core-app"])

    def test_offline_resilience_blocked_pivot_and_local_capitalization(self):
        import os
        from scripts.agents.automation import technology_watch

        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            p1 = w.enqueue_mission("Projet bloqué", domain="project_build", priority=0.95)
            build_calls = []

            def failing_build(**kwargs):
                build_calls.append(kwargs.get("project_dir"))
                return {"ok": False, "status": "BLOCKED", "error": "upstream_bug"}

            def offline_boom(_day):
                raise OSError("Network is unreachable")

            with patch.dict(os.environ, {"TEL99_OFFLINE_ONLY": "1", "TEL99_POWER_MODE": "BATTERY_ADAPTED"}), \
                 patch.object(w, "can_run_background", return_value=(True, "ready")), \
                 patch.object(worker, "_notify_owner_local"), \
                 patch.object(runner, "check_docker_sandbox_ready", return_value=(True, "")), \
                 patch.object(runner, "run_autonomous_project", side_effect=failing_build):
                # 1. Offline radar degrades cleanly without hanging or raising
                rad = technology_watch.run_daily(Path(tmp) / "learning", day=worker.datetime.now(worker.timezone.utc).date(), notify=lambda *a: None, collector=offline_boom)
                self.assertTrue(rad.get("offline"))
                self.assertEqual(rad.get("status"), "offline_skipped")

                # 2. Session tries blocked project ONCE, immediately pivots to evolution + local capitalization instead of repeating!
                summ = w.run_autonomous_session(
                    authorized_snapshot={}, max_minutes=5, max_initiatives=4,
                    model_call=None, probe_engines=False, build_queued_projects=True,
                    radar_collector=offline_boom,
                )
            self.assertEqual(len(build_calls), 1)
            self.assertTrue(summ["offline_mode"])
            self.assertEqual(summ["power_mode"], "BATTERY_ADAPTED")
            self.assertEqual(summ["session_classification"], "PRODUCTIVE")
            self.assertTrue(any(a["mode"] == "local_capitalization" and a["ok"] for a in summ["actions"]))
            self.assertTrue((Path(tmp) / "learning" / "capitalization_report.json").is_file())

    def test_ffb362bd_public_contract_card_precheck_and_smart_repair_diagnostics(self):
        from scripts.agents.automation import smart_repair

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app").mkdir(parents=True, exist_ok=True)
            (root / "app" / "main.py").write_text(
                "import hashlib, sys\nfrom pathlib import Path\n\n"
                "def main():\n"
                "    if len(sys.argv) != 2:\n"
                "        raise ValueError('Usage')\n"
                "    p = Path(sys.argv[1]).resolve()\n"
                "    if not p.is_file():\n"
                "        raise ValueError('Not found')\n"
                "    print(hashlib.sha256(str(p.stat().st_size).encode()).hexdigest())\n",
                encoding="utf-8",
            )
            meta_by_id = {"core-app": {"target_file": "app/main.py"}}

            # 1. Public Contract Card extracts module path, arity, exceptions, sys.exit=False & collision rule
            contract = runner._extract_python_public_contract(root, "app/main.py")
            self.assertTrue(contract["parse_ok"])
            self.assertEqual(contract["module_path"], "app.main")
            self.assertEqual(contract["functions"]["main"]["max_pos"], 0)
            self.assertTrue(contract["reads_sys_argv"])
            self.assertFalse(contract["calls_sys_exit"])
            self.assertEqual(contract["raises"], ["ValueError"])
            self.assertEqual(contract["import_collision_names"], ["main"])

            dep_ctx = runner._build_dependency_context(root, ["core-app"], meta_by_id)
            self.assertIn("from app.main import main", dep_ctx)
            self.assertIn("calls_sys_exit=False", dep_ctx)

            # 2. Deterministic AST precheck catches ALL 3 real 02:06-02:41 failure modes
            bad_mod_call = "import unittest\nfrom app import main\nclass T(unittest.TestCase):\n    def test_x(self): main()\n"
            bad_arity = "import unittest\nfrom app import main\nclass T(unittest.TestCase):\n    def test_x(self): main.main('a.txt')\n"
            bad_sysexit = "import unittest\nfrom app.main import main\nclass T(unittest.TestCase):\n    def test_x(self):\n        with self.assertRaises(SystemExit): main()\n"
            good_test = "import sys, unittest\nfrom unittest.mock import patch\nfrom app.main import main\nclass T(unittest.TestCase):\n    def test_x(self):\n        with patch.object(sys, 'argv', ['prog']), self.assertRaises(ValueError): main()\n"

            self.assertTrue(any("MODULE" in x for x in runner._precheck_test_contract_coherence(root, bad_mod_call, ["core-app"], meta_by_id)))
            self.assertTrue(any("positional arg" in x for x in runner._precheck_test_contract_coherence(root, bad_arity, ["core-app"], meta_by_id)))
            self.assertTrue(any("SystemExit" in x for x in runner._precheck_test_contract_coherence(root, bad_sysexit, ["core-app"], meta_by_id)))
            self.assertEqual(runner._precheck_test_contract_coherence(root, good_test, ["core-app"], meta_by_id), [])

            # 3. Smart repair diagnoses all 3 error classes cleanly
            self.assertIn("from app.main import main", smart_repair.diagnose_error_pattern("TypeError: 'module' object is not callable"))
            self.assertIn("sys.argv", smart_repair.diagnose_error_pattern("TypeError: main() takes 0 positional arguments but 1 was given"))
            self.assertIn("sys.exit", smart_repair.diagnose_error_pattern("AssertionError: SystemExit not raised"))

    def test_coordinator_fallback_measures_real_duration_and_stops_after_2_timeouts(self):
        import time as _t

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            calls = []

            def slow_timeout(**kwargs):
                calls.append(kwargs.get("attempt"))
                _t.sleep(0.05)
                raise RuntimeError("ResourceUnavailableError: Ollama request timed out")

            manifest = runner.build_requirements_manifest("Outil CLI Python stdlib de hachage avec tests unitaires et README.md", project_slug="demo-dup")
            with patch.object(runner, "_call_model", side_effect=slow_timeout):
                plan, trace = runner.generate_plan_with_coordinator(
                    goal_text="Outil CLI Python stdlib de hachage avec tests unitaires et README.md",
                    project_root=root,
                    project_slug="demo-dup",
                    manifest=manifest,
                )
            self.assertTrue(trace.get("fallback_deterministic_plan"))
            self.assertEqual(len(calls), 2)
            self.assertEqual(trace["attempts"], 2)
            self.assertGreater(trace["duration_seconds"], 0.0)
            self.assertEqual(len(trace["attempt_durations_seconds"]), 2)
            self.assertTrue(plan.get("contracts"))

    def test_substantive_json_critique_and_already_competent_vs_observed_gain_separation(self):
        from scripts.agents.automation import intellectual_evaluation as ie

        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)

            # 1. Plain prose (no valid JSON critique) must NEVER pass practice_ok via length/keywords!
            def prose_only(role, prompt, model="ministral-3:8b"):
                return worker._OllamaReply("Angle mort risque contre-exemple contrat bornes limite piège silencieux " * 4, model)

            def stub_already_ok(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "ministral-3:8b", "ok": True, "status": "VERIFIED",
                    "failed_checks": [], "seconds": 0.05, "response_sha256": "d" * 64,
                    "request_settings_sha256": "1" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_already_ok):
                res = w.run_pedagogical_learning_cycle(
                    model_call=lambda r, p: prose_only(r, p),
                    pinned_model_call=prose_only,
                    role="tel99-audit",
                    family="audit",
                )
            cyc = res["pedagogical_cycle"]
            # Prose-only critic response rejected as non-structured
            self.assertFalse(cyc["practice_ok"])
            self.assertFalse(cyc["critical_thinking_checked"])
            self.assertFalse(cyc["blind_spot_identified"])
            # A=OK & B=OK is strictly already_competent, NOT observed_gain or acquisition_verified!
            self.assertTrue(res["already_competent"])
            self.assertFalse(res["observed_gain"])
            self.assertFalse(res["acquisition_verified"])
            self.assertTrue(res["method_confirmed"])
            self.assertIsNone(res["promoted_memory_id"])
