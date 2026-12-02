"""Offline regression tests for the five learning missions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.agents.automation import continuous_learning_worker as worker
from scripts.agents.automation import learning_missions as missions


def reply(value, model="test-model"):
    return worker._OllamaReply(json.dumps(value) if isinstance(value, dict) else value, model)


class IntellectualMissionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_transfer_pins_the_actual_control_model_and_adds_method_only_to_recall(self):
        control = Mock(return_value=reply("def f(): pass", "fallback"))
        pinned = Mock(return_value=reply("def f(): pass", "fallback"))
        contributions = []
        with patch.object(missions, "_recall", return_value={"id": "lesson", "body": "verified method"}), \
             patch.object(missions, "_sandbox", side_effect=[
                 {"returncode": 1, "stderr": "OverflowError: int too large"},
                 {"returncode": 0, "stderr": ""},
             ]):
            proof = missions._transfer(self.root, "tel99-dev", control, contributions, pinned_model_call=pinned)

        self.assertEqual(pinned.call_args.kwargs, {"model": "fallback"})
        self.assertNotIn("before converting", control.call_args.args[1])
        self.assertIn("before converting", pinned.call_args.args[1])
        self.assertEqual(contributions[0]["oracle_error"], "OverflowError")
        self.assertTrue(proof["observed_gain"])

    def test_mixed_models_cannot_verify_a_paired_transfer(self):
        control = Mock(side_effect=[reply("def f(): pass", "first"), reply("def f(): pass", "second")])
        with patch.object(missions, "_recall", return_value={"id": "lesson", "body": "verified method"}), \
             patch.object(missions, "_sandbox", return_value={"returncode": 0, "stderr": ""}):
            proof = missions._transfer(self.root, "tel99-dev", control, [])
        self.assertFalse(proof["ok"])
        self.assertFalse(proof["paired_model"])

    def test_csv_prompt_uses_public_contract_and_failure_receipt_names_the_stage(self):
        raw = reply("import unittest\nclass TestCSV(unittest.TestCase):\n    def test_value(self): self.assertTrue(True)\n")
        call = Mock(return_value=raw)
        independent = {"ok": True}
        regression = {"ok": False, "failed_checks": ["candidate_tests"]}
        item = {"id": missions.TEST_REPAIR, "roles": ["tel99-verifier"], "objective": "CSV"}
        with patch.object(missions.runner, "check_bwrap_sandbox_ready", return_value=(True, "ok")), \
             patch.object(missions, "_read", side_effect=["historical test", "historical implementation"]), \
             patch.object(missions, "_comparison", side_effect=[independent, regression]), \
             patch.object(missions, "_sandbox", return_value={"returncode": 0}), \
             patch.object(missions.evolution_lab, "run_programmatic_tool_batch", return_value={"all_ok": True}):
            out = missions.execute(self.root, item, call)
        prompt = call.call_args.args[1]
        self.assertIn("required_columns=()", prompt)
        self.assertIn("data.csv", prompt)
        self.assertIn("historical test", prompt)
        self.assertNotIn("historical implementation", prompt)
        self.assertEqual(out["contributions"][0]["failed_checks"], ["candidate_tests"])
        trajectory = json.loads((self.root / "learning" / "trajectories.jsonl").read_text())
        self.assertEqual(trajectory["errors"], ["candidate_tests"])

    def test_rejected_ptc_does_not_execute_generated_code(self):
        raw = reply("import unittest\n")
        item = {"id": missions.TEST_REPAIR, "roles": ["tel99-verifier"], "objective": "CSV"}
        with patch.object(missions.runner, "check_bwrap_sandbox_ready", return_value=(True, "ok")), \
             patch.object(missions, "_read", side_effect=["historical test", "historical implementation"]), \
             patch.object(missions, "_comparison", return_value={"ok": True}) as compare, \
             patch.object(missions, "_sandbox", return_value={"returncode": 0}), \
             patch.object(missions.evolution_lab, "run_programmatic_tool_batch", return_value={"all_ok": False}):
            out = missions.execute(self.root, item, Mock(return_value=raw))
        self.assertEqual(compare.call_count, 1)
        self.assertEqual(out["contributions"][0]["failed_checks"], ["programmatic_precheck"])

    def test_plan_names_failed_checks_without_storing_the_wrong_answer(self):
        graph = {"a": [], "b": ["a"], "c": ["a"], "d": ["b", "c"]}
        wrong = {"order": ["d", "a", "b", "c"], "parallelism": True, "api_cost": 0, "stop_on_budget": True}
        call = Mock(return_value=reply({"answer": wrong, "confidence": 0.9}))
        item = {"id": missions.PLAN, "roles": ["tel99-coordination", "tel99-cloud", "tel99-release"], "objective": "PLAN"}
        with patch.object(missions, "_dependency_graph", return_value=graph):
            result = missions.execute(self.root, item, call)
        self.assertEqual(result["status"], "FAILED_VERIFICATION")
        for contribution in result["contributions"]:
            self.assertEqual(contribution["failed_checks"], ["dependency_order", "parallelism"])
            self.assertNotIn("answer", contribution)
        prompts = [args.args[1] for args in call.call_args_list]
        self.assertEqual(len(set(prompts)), 3)
        self.assertTrue(all("prérequis" in prompt for prompt in prompts))

    def test_evidence_and_audit_get_typed_receipt_and_distinct_role_perspectives(self):
        proof = {"ok": True, "project": "test", "backend": "bwrap",
                 "baseline": {"returncode": 1}, "candidate": {"returncode": 0}}
        expected_by_mission = {
            missions.EVIDENCE: {"historical_oracle": "verified_fail", "candidate_oracle": "verified_pass", "production": "unknown"},
            missions.AUDIT: {"baseline_pass": False, "candidate_pass": True, "independently_sandboxed": True},
        }
        for mission, expected in expected_by_mission.items():
            with self.subTest(mission=mission):
                call = Mock(return_value=reply({"answer": expected, "confidence": 0.8}))
                item = {"id": mission, "roles": ["first", "second", "third"], "objective": "receipt"}
                with patch.object(missions.runner, "check_bwrap_sandbox_ready", return_value=(True, "ok")), \
                     patch.object(missions, "_comparison", return_value=proof.copy()):
                    result = missions.execute(self.root, item, call)
                self.assertTrue(result["ok"])
                prompts = [args.args[1] for args in call.call_args_list]
                self.assertEqual(len(set(prompts)), 3)
                for prompt in prompts:
                    self.assertIn('"returncode": 1', prompt)
                    self.assertIn('"returncode": 0', prompt)
                    self.assertIn('"backend": "bwrap"', prompt)
                    self.assertIn('"deployment_observed": false', prompt)

    def test_verified_legacy_receipts_are_reconciled_without_calls_or_writes(self):
        for mission in (missions.LOGIC, missions.COUNCIL, missions.SHARE, missions.EVIDENCE):
            with self.subTest(mission=mission):
                path = self.root / "learning" / "mission_evidence" / f"{mission}.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                old = json.dumps({"mission_id": mission, "ok": True, "status": "VERIFIED"})
                path.write_text(old)
                call = Mock(side_effect=AssertionError("verified receipt was rerun"))
                outcome = missions.execute(self.root, {"id": mission}, call)
                self.assertTrue(outcome["reconciled"])
                self.assertEqual(path.read_text(), old)
                call.assert_not_called()
