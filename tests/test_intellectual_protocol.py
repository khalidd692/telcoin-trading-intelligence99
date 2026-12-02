"""Offline verifier checks. No transport provider or shared state is used."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docs.agents.verification.intellectual_evolution import cases, protocol


class ReservedProtocolTests(unittest.TestCase):
    def test_calendar_has_all_roles_and_balances_order(self):
        plan = protocol.pilot_plan()
        self.assertEqual(len(plan), 12)
        self.assertEqual(len({row["role"] for row in plan}), 12)
        self.assertEqual(sum(row["order"] == "AB" for row in plan), 6)
        self.assertEqual({row["case"].split("/")[0] for row in plan}, set(cases.FAMILIES))
        self.assertTrue(all(row["case"] in cases.task_ids() for row in plan))

    def test_comparison_requires_live_matching_independent_first_attempts(self):
        slot = protocol.pilot_plan()[0]
        conditions = {name: protocol.seal(name) for name in protocol.COMMON_SHA_FIELDS}
        conditions.update(model="model-tag", quantization="Q4", role=slot["role"], case=slot["case"],
                          case_sha256=slot["case_sha256"], transport_complete=True,
                          response_sha256=protocol.seal("response"), verifier_receipt_sha256=protocol.seal("receipt"))
        a = dict(conditions, arm="A", ordinal=1, session="first", method_sha256=None,
                 source="live", status="FAILED_VERIFICATION", attempt=1, first_pass=False)
        b = dict(conditions, arm="B", ordinal=2, session="fresh", method_sha256=protocol.seal("method"),
                 source="live", status="VERIFIED", attempt=1, first_pass=True)
        self.assertEqual(protocol.pair_issues(a, b, slot, b["method_sha256"]), [])
        for field, value in (
            ("model", "different"), ("model_sha256", protocol.seal("different")),
            ("options_sha256", protocol.seal("different")), ("session", "first"),
            ("prompt_sha256", protocol.seal("different")), ("source", "fixture"),
            ("status", "DEFERRED"), ("attempt", 2), ("ordinal", 1), ("first_pass", False),
            ("transport_complete", False), ("verifier_receipt_sha256", None),
            ("method_sha256", protocol.seal("wrong")),
        ):
            with self.subTest(field=field):
                self.assertTrue(protocol.pair_issues(a, dict(b, **{field: value}), slot, b["method_sha256"]))
        changed = protocol.seal("different case seal")
        self.assertIn("case_sha256", protocol.pair_issues(
            dict(a, case_sha256=changed), dict(b, case_sha256=changed), slot, b["method_sha256"],
        ))
        self.assertIn("model_sha256", protocol.pair_issues(
            dict(a, model_sha256=None), dict(b, model_sha256=None), slot, b["method_sha256"],
        ))

    def test_overlap_distinguishes_exact_and_long_shared_passages(self):
        training = {"train": "Une archive locale a quatre contrôles importants à exécuter aujourd’hui."}
        reserved = {"copy": "UNE archive locale A quatre contrôles importants à exécuter aujourd hui.",
                    "near": "Bilan : une archive locale a quatre contrôles importants à exécuter ensuite.",
                    "different": "Calcule la limite entière d’un compteur de débit."}
        findings = protocol.overlap_flags(training, reserved)
        self.assertEqual([(x["reserved"], x["kind"]) for x in findings],
                         [("copy", "exact"), ("near", "shared_passage")])

    def test_private_grader_keeps_key_out_of_public_output(self):
        case = {
            "id": "supplement/fixture", "prompt": "Synthetic practice fixture.",
            "required_fields": {"certain": "bool", "action": "str"},
            "expected_values": {"certain": False, "action": "ask"},
        }
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "private.json"
            path.write_text(json.dumps([case]), encoding="utf-8")
            self.assertEqual(cases.prompt(case["id"], private_path=path), case["prompt"])
            ok = cases.grade(case["id"], '{"certain":false,"action":"ask"}', private_path=path)
            bad = cases.grade(case["id"], '{"certain":true,"action":"guess"}', private_path=path)
        self.assertTrue(ok["ok"])
        self.assertFalse(bad["ok"])
        self.assertNotIn("ask", json.dumps(bad))

    def test_manifest_tests_require_equal_discovery_and_no_skips(self):
        source = "import unittest\nclass Test(unittest.TestCase):\n    def test_value(self): pass\n"
        for footer, count, label in (("OK (skipped=1)", 2, "reference"),
                                     ("FAILED (failures=1)", 1, "historical"),
                                     ("FAILED (unexpected successes=1)", 2, "historical")):
            reference = {"returncode": 0, "stderr": "\nRan 2 tests in 0s\n\nOK\n"}
            negative = {"returncode": 1, "stderr": "\nRan 2 tests in 0s\n\nFAILED (failures=1)\n"}
            altered = {"returncode": 0 if label == "reference" else 1,
                       "stderr": f"\nRan {count} tests in 0s\n\n{footer}\n"}
            outcomes = [altered, negative, negative] if label == "reference" else [reference, altered, negative]
            with self.subTest(label=label), patch.object(cases.learning_missions, "_sandbox", side_effect=outcomes):
                self.assertIn(label, cases.grade("test-repair/a", source)["failed"])

    def test_recall_in_fresh_index_keeps_unverified_knowledge_out(self):
        from scripts.agents.automation.context_engine import HybridMemoryIndex
        from scripts.agents.intelligence.memory import Entry, MemoryStore

        with tempfile.TemporaryDirectory() as root:
            memory = Path(root)
            store = MemoryStore(memory)
            for lesson, verified in (("method", True), ("unverified", False)):
                store.record(Entry(
                    id=lesson, project="academy-pilot", kind="procedure",
                    title="Numeric boundary validation", body="Check numeric bounds before conversion.",
                    tags=("numeric", "boundary"), source="authored-offline-fixture", author="verifier",
                    verified=verified, verified_by="fixture-oracle" if verified else None,
                ), actor="offline-tests")
            index = HybridMemoryIndex(memory)
            hits = index.search("academy-pilot", "numeric boundary", verified_only=True, include_common=False)
            self.assertEqual([row["id"] for row in hits], ["method"])
            self.assertEqual(index.search("other-pilot", "numeric boundary", include_common=False), [])

    def test_manifest_has_only_public_identifiers_and_seals(self):
        card = Path(cases.__file__).with_name("curriculum.md")
        manifest = protocol.manifest(card)
        self.assertEqual(len(manifest["reserved_cases"]), 20)
        self.assertEqual(set(manifest["reserved_cases"][0]), {"id", "prompt_sha256", "case_sha256"})
        self.assertEqual(manifest["private_supplements"], [])
        self.assertEqual({row["family"] for row in manifest["candidate_cards"]}, set(cases.FAMILIES))

    def test_code_grading_stays_closed_without_bubblewrap(self):
        unavailable = {"sandbox_unavailable": True, "sandbox_used": False, "returncode": None}
        sample = "def normalize(value):\n    return float(value)\n"
        with patch.object(cases.learning_missions.runner, "run_python_in_bwrap_sandbox", return_value=unavailable):
            with self.assertRaises(cases.learning_missions.EvidenceUnavailable):
                cases.grade("numeric/a", sample)
