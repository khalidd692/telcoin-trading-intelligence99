"""Additional offline checks for strict diagnostics and immutable receipts."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.agents.automation import learning_missions as missions


class MissionReceiptTests(unittest.TestCase):
    def test_strict_assessment_reports_shape_and_value_separately(self):
        expected = {"baseline_pass": False, "candidate_pass": True}
        rows = []

        def grade(answer):
            return missions._receipt_failures(answer, expected)

        for raw, failure in (
            ('{"answer":{"baseline_pass":0,"candidate_pass":true},"confidence":1}', "baseline_pass"),
            ('{"answer":{},"answer":{},"confidence":1}', "json_parse"),
            ('```json\n{"answer":{},"confidence":1}\n```', "json_parse"),
            ('{"answer":null,"confidence":1}', "answer_type"),
            ('{"answer":{},"confidence":NaN}', "json_parse"),
        ):
            with self.subTest(failure=failure):
                self.assertFalse(missions._assessment("role", "prompt", None, lambda *_: raw, rows, diagnose=grade))
                self.assertIn(failure, rows[-1]["failed_checks"])
                self.assertNotIn("answer", rows[-1])
        valid = json.dumps({"answer": expected, "confidence": 0.9})
        self.assertTrue(missions._assessment("role", "prompt", None, lambda *_: valid, rows, diagnose=grade))

    def test_plan_distinguishes_task_coverage_and_dependency_order(self):
        graph = {"base": [], "audit": ["base"], "close": ["audit"]}
        plan = {"order": ["audit", "base", "close"], "parallelism": True, "api_cost": 0, "stop_on_budget": True}
        self.assertEqual(missions._plan_failures(plan, graph), ["dependency_order", "parallelism"])
        plan.update(order=["base", "audit", "close"], parallelism=1)
        self.assertEqual(missions._plan_failures(plan, graph), [])
        plan.update(order=["base", "audit", "audit"])
        self.assertEqual(missions._plan_failures(plan, graph), ["task_coverage"])

    def test_csv_comparison_rejects_candidate_pass_with_skips_or_less_coverage(self):
        with patch.object(missions, "_read", return_value="source"):
            for count, footer in ((2, "OK (skipped=1)"), (1, "OK")):
                outcomes = [
                    {"returncode": 1, "stderr": "Ran 2 tests in 0s\n\nFAILED (failures=1)\n"},
                    {"returncode": 0, "stderr": f"Ran {count} tests in 0s\n\n{footer}\n"},
                ]
                with self.subTest(count=count, footer=footer), patch.object(missions, "_sandbox", side_effect=outcomes):
                    self.assertFalse(missions._comparison(Path("/unused"), missions.CSV, "test suite")["ok"])

    def test_csv_signature_change_alone_is_not_regression_evidence(self):
        results = [
            {"returncode": 1, "stderr": (
                "TypeError: main() got an unexpected keyword argument 'required_columns'\n"
                "Ran 1 test in 0s\n\nFAILED (errors=1)\n"
            )},
            {"returncode": 0, "stderr": "Ran 1 test in 0s\n\nOK\n"},
        ]
        with patch.object(missions, "_read", return_value="source"), patch.object(missions, "_sandbox", side_effect=results):
            proof = missions._comparison(Path("/unused"), missions.CSV, "test suite")
        self.assertFalse(proof["ok"])
        self.assertEqual(proof["failed_checks"], ["baseline_api_only"])

    def test_invoice_root_cause_is_confirmed_only_when_the_oracle_observes_overflow(self):
        with tempfile.TemporaryDirectory() as directory:
            for overflow in (False, True):
                with self.subTest(overflow=overflow):
                    root = Path(directory) / str(overflow)
                    proof = {"baseline": {"overflow_observed": overflow}}
                    failure = missions._promote_invoice_lesson(root, proof)
                    rows = json.loads((root / "failure_library.json").read_text())
                    self.assertEqual(rows[0]["id"], failure)
                    self.assertEqual(rows[0]["cause_status"], "CONFIRMED" if overflow else "HYPOTHESIS")

    def test_verified_receipt_for_any_mission_is_reconciled_without_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reports = root / "learning" / "mission_evidence"
            reports.mkdir(parents=True)
            for mission in missions.MISSION_IDS:
                path = reports / f"{mission}.json"
                receipt = json.dumps({"mission_id": mission, "status": "VERIFIED", "ok": True})
                path.write_text(receipt, encoding="utf-8")
                result = missions.execute(root, {"id": mission}, lambda *_: self.fail("unexpected model call"))
                self.assertTrue(result["reconciled"])
                self.assertEqual(path.read_text(encoding="utf-8"), receipt)
