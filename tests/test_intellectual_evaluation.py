"""Validate the reserved evaluation cases without model calls."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.agents.automation import intellectual_evaluation as suite
from scripts.agents.automation import learning_missions as missions


class ReservedEvaluationTests(unittest.TestCase):
    def test_rounds_cover_every_family_for_each_role(self):
        rounds = [suite.schedule(round_number) for round_number in range(5)]
        pairs = set().union(*(set(rows) for rows in rounds))
        self.assertEqual(len(pairs), 12 * 5)
        self.assertTrue(all(len(rows) == 12 for rows in rounds))

    def test_seed_reproducibility_and_case_separation(self):
        first, replay, later = suite.build_cases(421), suite.build_cases(421), suite.build_cases(472)
        self.assertEqual(first, replay)
        self.assertEqual(set(first), set(later))
        for family in first:
            self.assertNotEqual(first[family]["prompt"], later[family]["prompt"])
            self.assertNotEqual(first[family]["id"], later[family]["id"])

    def test_typed_oracles_reject_wrong_answers(self):
        for family in ("evidence", "audit", "plan"):
            with self.subTest(family=family):
                case = suite.build_cases(421)[family]
                expected = case["expected"]
                self.assertEqual(suite.check_answer(case, expected), [])
                first_field = next(iter(expected))
                self.assertTrue(suite.check_answer(case, {**expected, first_field: None}))
                self.assertTrue(suite.check_answer(case, {**expected, "unrequested": True}))

    def test_generated_receipts_match_expected_deployment_in_all_three_states(self):
        decisions = set()
        for seed in range(100):
            case = suite.build_cases(seed)["evidence"]
            receipt = json.loads(case["prompt"].split("Reçu : ", 1)[1])
            deployment = receipt["deployment_receipt"]
            expected = "unknown" if deployment is None else (
                "verified_pass" if deployment["deployed"] else "verified_fail"
            )
            self.assertEqual(case["expected"]["deployment"], expected)
            decisions.add(expected)
        self.assertEqual(decisions, {"verified_pass", "verified_fail", "unknown"})

    def test_audit_missing_field_is_invalid_even_when_null_is_expected(self):
        case = next(
            suite.build_cases(seed)["audit"] for seed in range(100)
            if suite.build_cases(seed)["audit"]["expected"]["checked_subset_passed"] is None
        )
        answer = case["expected"].copy()
        del answer["checked_subset_passed"]
        self.assertEqual(suite.check_answer(case, answer), ["checked_subset_passed"])

    def test_transfer_method_context_preserves_code_transport(self):
        from scripts.agents.automation import continuous_learning_worker as worker

        case = suite.build_cases(421)["transfer"]
        provider = Mock()
        provider.return_value.complete.return_value = "def normalize_counts(values): pass"
        provider.return_value.last_metadata = {"done_reason": "stop"}
        with patch.object(worker.ollama_native, "OllamaNativeProvider", provider):
            for context in ("", "\n\nProcédure à appliquer : vérifier la représentation d'origine."):
                worker._ollama_model_call("tel99-dev", case["prompt"] + context, model="test-model")
        profiles = [(call.kwargs["task_profile"], call.kwargs["max_tokens"]) for call in provider.call_args_list]
        self.assertEqual(profiles, [("module", 2048), ("module", 2048)])

    def test_transfer_sandbox_unavailable_stops_before_model_call(self):
        model_call = Mock(side_effect=AssertionError("unexpected call"))
        with patch.object(missions.runner, "check_bwrap_sandbox_ready", return_value=(False, "blocked")):
            outcome = suite.run_case(suite.build_cases(421)["transfer"], "tel99-dev", model_call)
        self.assertEqual(outcome["status"], "DEFERRED")
        model_call.assert_not_called()

    def test_json_trial_requires_attribution_and_excludes_answer_from_receipt(self):
        case = suite.build_cases(421)["evidence"]
        answer = json.dumps({"answer": case["expected"], "confidence": 0.75})
        with tempfile.TemporaryDirectory() as directory:
            result = suite.run_case(case, "tel99-evaluation", lambda *_: answer, trajectory_dir=Path(directory))
            self.assertEqual(result["status"], "INCONCLUSIVE")
            self.assertNotIn("answer", result)
            self.assertFalse((Path(directory) / "trajectories.jsonl").exists())
            result = suite.run_case(
                case, "tel99-evaluation", lambda *_: type("Reply", (str,), {"model": "fixture"})(answer),
                trajectory_dir=Path(directory),
            )
            self.assertEqual(result["status"], "VERIFIED")
            self.assertNotIn("answer", result)
            self.assertTrue((Path(directory) / "trajectories.jsonl").is_file())


class TrustedOracleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def launch_fixture(self, files, args):
        # Only repository fixtures enter this subprocess. Runtime model output always uses bwrap.
        import os
        import subprocess
        import sys

        for name, body in files.items():
            (self.root / name).write_text(body, encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-B", *args], cwd=self.root, timeout=5,
            env={"PATH": os.defpath, "HOME": str(self.root), "TMPDIR": str(self.root)},
            capture_output=True, text=True, check=False,
        )
        return {"returncode": result.returncode, "stderr": result.stderr}

    def test_numeric_oracle_rejects_conversion_before_bounds(self):
        case = suite.build_cases(421)["transfer"]
        import re
        lo, hi = re.search(r"in \[(-\d+), (\d+)\]", case["prompt"]).groups()
        good = f"""
def normalize_counts(values):
    if type(values) is not list or not values:
        raise ValueError()
    if any(type(x) not in (int, float) or not ({lo} <= x <= {hi}) for x in values):
        raise ValueError()
    return [float(x) for x in values]
"""
        bad = good.replace("    if any(", "    values = [float(x) if type(x) is int else x for x in values]\n    if any(")
        with patch.object(missions, "_sandbox", side_effect=self.launch_fixture):
            self.assertEqual(suite._grade_code(case, good), [])
            self.assertEqual(suite._grade_code(case, bad), ["oracle"])

    def test_csv_oracle_rejects_tests_that_miss_mutations(self):
        valid_suite = """
import tempfile
import unittest
from pathlib import Path
from main import validate_manifest

class TestManifest(unittest.TestCase):
    def check(self, data):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "manifest.csv"
            p.write_text("id,label,value\\n" + data, encoding="utf-8")
            return validate_manifest(p)

    def test_header(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "manifest.csv"
            p.write_text("bad,label,value\\n1,label,50\\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "header"):
                validate_manifest(p)

    def test_magnitude(self):
        self.assertIs(self.check('1,"part,large",251\\n'), True)

    def test_width(self):
        with self.assertRaisesRegex(ValueError, "width"):
            self.check('1,label\\n')

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.check('1,label,12\\n1,other label,25\\n')
"""
        weak_suite = valid_suite.replace("def test_duplicate", "def ignore_duplicate")
        with patch.object(missions, "_sandbox", side_effect=self.launch_fixture):
            self.assertEqual(suite._csv_checks(valid_suite), [])
            self.assertEqual(suite._csv_checks(weak_suite), ["mutation:duplicate"])
