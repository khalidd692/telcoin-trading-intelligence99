"""Exercise the real reserved evaluator with a replaced transport, never Ollama."""

import io
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.agents.automation import continuous_learning_worker as worker
from scripts.agents.automation import intellectual_evaluation as evaluation
from scripts.agents.automation import local_deterministic_tools, ollama_native


class ReservedRequestIsolationTests(unittest.TestCase):
    def run_pair(self, family, *, order="AB", settings=("a" * 64, "a" * 64)):
        seed = 421
        case = evaluation.build_cases(seed)[family]
        if "expected" in case:
            reply = json.dumps({"answer": case["expected"], "confidence": 0.5})
        else:
            reply = "def fixture(): pass"

        def call(role, prompt, *, model="offline-stub"):
            return worker._ollama_model_call(role, prompt, model=model)

        with TemporaryDirectory() as root:
            target = worker.ContinuousLearningWorker(root)
            if order == "BA":
                target.save_state({"reserved_eval_cursor": {"slot_index": 1}})
            with (
                patch.object(worker, "_recall_verified_methods", return_value="private fixture") as recall,
                patch.object(worker.ollama_native, "OllamaNativeProvider") as provider,
                patch.object(evaluation.missions.runner, "check_bwrap_sandbox_ready", return_value=(True, "mock")),
                patch.object(evaluation, "_grade_code", return_value=[]),
            ):
                mock_call = provider.return_value.complete
                options = iter(settings)

                def complete(**kwargs):
                    provider.return_value.last_metadata = {"done_reason": "stop"}
                    provider.return_value.last_request_settings_sha256 = next(options)
                    return reply

                mock_call.side_effect = complete
                result = target.run_reserved_intellectual_slot(
                    model_call=call, pinned_model_call=call, override_family=family,
                    override_seed=seed, method_override="Réponds STRICTEMENT en JSON, max 160 mots.",
                    advance_cursor=False,
                )
                systems = [c.kwargs["system"] for c in mock_call.call_args_list]
                prompts = [c.kwargs["prompt"] for c in mock_call.call_args_list]
                profiles = [c.kwargs["task_profile"] for c in provider.call_args_list]
                recall.assert_not_called()
            self.assertEqual(len(systems), 2)
            self.assertEqual(systems[0], systems[1])
            self.assertNotIn("private fixture", systems[0])
            a, b = [prompts[order.index(arm)] for arm in "AB"]
            self.assertEqual(b, a + "\n\nProcédure à appliquer : Réponds STRICTEMENT en JSON, max 160 mots.")
            return result["receipt"], profiles

    def test_control_and_assisted_have_no_implicit_recall_in_both_orders(self):
        for family in evaluation.FAMILIES:
            for order in ("AB", "BA"):
                with self.subTest(family=family, order=order):
                    receipt, profiles = self.run_pair(family, order=order)
                    profile = "module" if family in ("transfer", "test_repair") else "agent_text"
                    self.assertEqual(profiles, [profile, profile])
                    self.assertTrue(receipt["comparable_pair"])
                    self.assertEqual(receipt["request_parity"], "matched")

    def test_same_tag_with_different_request_settings_is_inadmissible(self):
        receipt, _ = self.run_pair("plan", settings=("a" * 64, "b" * 64))
        self.assertTrue(receipt["paired_model"])
        self.assertFalse(receipt["comparable_pair"])
        self.assertEqual(receipt["request_parity"], "mismatched")
        self.assertFalse(receipt["observed_gain"])

    def test_native_missing_settings_are_inadmissible(self):
        receipt, _ = self.run_pair("plan", settings=(None, None))
        self.assertFalse(receipt["comparable_pair"])
        self.assertEqual(receipt["request_parity"], "mismatched")

    def test_old_receipts_are_preserved_but_excluded_from_comparison(self):
        with TemporaryDirectory() as root:
            target = worker.ContinuousLearningWorker(root)
            leg = {"comparable_pair": True, "transport_errors": 0}
            arm = {"request_settings_sha256": "a" * 64}
            attested = {**leg, "request_parity": "matched", "control": arm, "assisted": arm}
            conflicting = {**attested, "assisted": {"request_settings_sha256": "b" * 64}}
            serialized = "\n".join(json.dumps(row) for row in (leg, conflicting, attested)) + "\n"
            ledger = target.learning_dir / "reserved_eval_receipts.jsonl"
            ledger.write_text(serialized, encoding="utf-8")
            self.assertEqual(target._load_comparable_reserved_receipts(), [attested])
            self.assertEqual(ledger.read_text(encoding="utf-8"), serialized)

    def test_control_rejects_an_explicit_method_before_calling_any_model(self):
        case = evaluation.build_cases(421)["plan"]
        with self.assertRaises(ValueError):
            evaluation.run_case(case, "tel99-dev", lambda *_: self.fail("unexpected model call"),
                                phase="reserved_control", method_context="method")

    def test_interruption_restores_context_and_persists_a_partial_receipt(self):
        with TemporaryDirectory() as root:
            target = worker.ContinuousLearningWorker(root)

            def cancel(*_args):
                self.assertEqual(evaluation.RESERVED_FAMILY.get(), "plan")
                raise local_deterministic_tools.SessionDeadlineReached()

            with self.assertRaises(local_deterministic_tools.SessionDeadlineReached):
                target.run_reserved_intellectual_slot(model_call=cancel, override_family="plan")
            self.assertIsNone(evaluation.RESERVED_FAMILY.get())
            receipt = json.loads((target.learning_dir / "reserved_eval_receipts.jsonl").read_text())
            self.assertEqual(receipt["control"]["status"], "INTERRUPTED")
            self.assertFalse(receipt["comparable_pair"])
            self.assertIsNone(receipt["assisted"])

    def test_transport_hashes_actual_settings_while_excluding_user_prompt(self):
        class FakeResponse(io.BytesIO):
            status = 200

        class FakeTransport:
            def open(self, request, timeout):
                payload = json.loads(request.data)
                output = {"model": payload["model"], "response": "plain answer", "done_reason": "stop"}
                return FakeResponse(json.dumps(output).encode())

        provider = ollama_native.OllamaNativeProvider(
            model="gemma4:e4b-tel99-8k", priority="interactive", use_coordination_lease=False,
        )
        with patch.object(ollama_native, "build_opener", return_value=FakeTransport()):
            provider.complete(system="same", prompt="control")
            control = provider.last_request_settings_sha256
            provider.complete(system="same", prompt="assisted")
            self.assertEqual(provider.last_request_settings_sha256, control)
            provider.complete(system="same", prompt="assisted", response_format="json")
            self.assertNotEqual(provider.last_request_settings_sha256, control)
            provider.complete(system="different", prompt="control")
            self.assertNotEqual(provider.last_request_settings_sha256, control)
