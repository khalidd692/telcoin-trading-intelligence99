"""CPU-only tests for the opt-in Academy productivity pilot."""
import json
import os
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

from scripts.agents.automation import academy_direct as direct, codex_academy as academy
from scripts.agents.automation import codex_station as station


class AcademyDirectTests(unittest.TestCase):
    def test_pilot_disabled_does_not_discover_or_load(self):
        with patch.dict(os.environ, {"TEL99_ACADEMY_DIRECT": "0"}), patch.object(direct.fleet, "qualified_profiles") as discover:
            self.assertIsNone(direct.dispatch("role", "prompt", root=Path("/tmp"), reservation={},
                                             excluded=set(), flash=None, model=None, budgets={}))
            discover.assert_not_called()

    def test_unconfirmed_parent_refuses_before_provider(self):
        with patch.object(direct.cas, "active_leases", return_value={"active": []}), patch.object(direct.native, "OllamaNativeProvider") as provider:
            with self.assertRaises(station.StationBlocked):
                direct.native_request({"root": "/tmp", "lease_id": "not-owned"})
            provider.assert_not_called()

    def test_reply_must_be_complete_and_attested(self):
        good = {"answer": "solution", "done_reason": "stop",
                "settings_sha256": "a" * 64, "thinking_incomplete": False}
        self.assertEqual(direct._verified_reply(json.dumps(good)), good)
        for update in ({"done_reason": "length"}, {"done_reason": "unknown"}, {"answer": ""},
                       {"settings_sha256": "guess"}, {"thinking_incomplete": True}):
            with self.subTest(update=update), self.assertRaises(station.StationBlocked):
                direct._verified_reply(json.dumps({**good, **update}))

    def test_native_dispatch_uses_existing_guard_and_preserves_model(self):
        p = station.Profile("local/test", "llama.cpp", "test.gguf", 32768)
        candidate = SimpleNamespace(identity="qualified-proof")
        budget = dict(timeout=120, max_tokens=1024, num_thread=8, task_profile="agent_text",
                      think=True, response_format=None)
        reply = json.dumps({"answer": "ok", "done_reason": "stop",
                            "settings_sha256": "b" * 64, "thinking_incomplete": False})
        lease = {"lease": {"lease_id": "lease"}}
        with patch.dict(os.environ, {"TEL99_ACADEMY_DIRECT": "1"}), patch.object(
            direct, "allowed", return_value=True
        ), patch.object(
            direct.fleet, "qualified_profiles", return_value=[(p, candidate, {"seconds": 1})]
        ), patch.object(station, "task_profile"), patch.object(
            station, "plan", return_value=(None, [p])
        ), patch.object(direct.native, "strip_academy_prompt_wrappers", return_value={"primary_prompt": "x"}), patch.object(
            direct.native, "plan_academy_inference_budget", return_value=budget
        ) as plan, patch.object(
            direct.fleet, "activate", return_value=nullcontext(replace(p, resident=True))
        ) as activate, patch.object(station, "execute", return_value=(0, reply)) as execute:
            cache = {}
            kwargs = dict(root=Path("/tmp"), reservation=lease, excluded=set(), flash=None,
                          model=p.model, budgets=cache)
            first = direct.dispatch("role", "control", **kwargs)
            second = direct.dispatch("role", "assisted", **kwargs)
            self.assertEqual(first["direct_settings_sha256"], second["direct_settings_sha256"])
            self.assertEqual(first["attempt"]["binding"][1], p.model)
            self.assertEqual(activate.call_count, 2)
            plan.assert_called_once()
            self.assertTrue(execute.call_args.kwargs["background"])
            execute.return_value = (1, "")
            with self.assertRaises(station.StationBlocked):
                direct.dispatch("role", "control", **kwargs)

    def test_flash_and_unproven_catalog_models_are_refused(self):
        self.assertFalse(direct.allowed(station.Profile(station.FLASH_ID, "llama.cpp", "flash", 32768)))
        self.assertFalse(direct.allowed(station.Profile("nonexistent-model", "ollama", "unknown", 32768)))


class AcademyBatchTests(unittest.TestCase):
    def test_batch_is_bounded_and_stops_on_defer(self):
        with patch.object(academy, "run_tick", side_effect=[
            {"ok": True, "status": "practice"},
            {"ok": True, "status": "deferred", "reason": "GPU busy"},
        ]) as tick:
            result = academy.run_session(object(), max_turns=4)
            self.assertEqual(result["status"], "batch_stopped")
            self.assertEqual(tick.call_count, 2)

    def test_batch_stops_before_new_turn_without_time(self):
        with patch.object(academy.local_deterministic_tools, "bounded_timeout", return_value=15), patch.object(academy, "run_tick") as tick:
            result = academy.run_session(object(), max_turns=4)
            self.assertEqual(result["status"], "batch_budget")
            tick.assert_not_called()

    def test_batch_has_hard_turn_limit(self):
        with patch.object(academy, "run_tick", return_value={"ok": True, "status": "practice"}) as tick:
            self.assertEqual(academy.run_session(object(), max_turns=4)["status"], "batch_completed")
            self.assertEqual(tick.call_count, 4)
        with self.assertRaises(ValueError):
            academy.run_session(object(), max_turns=5)

    def test_default_preserves_single_turn_shape(self):
        expected = {"ok": True, "status": "practice"}
        with patch.object(academy, "run_tick", return_value=expected) as tick:
            self.assertEqual(academy.run_session(object()), expected)
            tick.assert_called_once()

    def test_metrics_refuse_missing_naive_future_and_stale_dates(self):
        now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        self.assertTrue(academy._recent_receipt({"at": "2026-12-11T11:00:00Z"}, now))
        for value in (None, "bad", "2026-12-11T11:00:00", "2026-12-12T11:00:00Z", "2026-12-09T12:00:00Z"):
            self.assertFalse(academy._recent_receipt({"at": value}, now))


class AcademyPracticeTests(unittest.TestCase):
    def test_select_least_used_practice_for_same_role_and_family(self):
        import hashlib
        import tempfile
        from scripts.agents.automation.continuous_learning_worker import _select_practice_item

        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "cycles.jsonl"
            def receipt(role, family, text):
                return json.dumps({
                    "role": role, "family": family,
                    "practice_prompt_sha256": hashlib.sha256(text.encode()).hexdigest(),
                })
            p.write_text("\n".join([
                receipt("tel99-mobile", "plan", "a"),
                receipt("tel99-mobile", "plan", "a"),
                receipt("tel99-dev", "plan", "b"),
                receipt("tel99-mobile", "audit", "b"),
                "{bad json",
            ]), encoding="utf-8")
            self.assertEqual(_select_practice_item(
                ["a", "b"], p, role="tel99-mobile", family="plan", offset=0,
            ), "b")
            self.assertEqual(_select_practice_item(
                ["a", "a"], p, role="tel99-mobile", family="plan", offset=10,
            ), "a")

    def test_missing_history_uses_existing_rotation(self):
        import tempfile
        from scripts.agents.automation.continuous_learning_worker import _select_practice_item
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(_select_practice_item(
                ["a", "b"], Path(folder) / "missing", role="role", family="plan", offset=1,
            ), "b")

    def test_dashboard_distinguishes_new_reviews_from_legacy_attempts(self):
        import tempfile
        from scripts.agents.automation.continuous_learning_worker import ContinuousLearningWorker
        with tempfile.TemporaryDirectory() as folder:
            worker = ContinuousLearningWorker(Path(folder))
            p = worker.learning_dir / "pedagogical_cycles.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            rows = [
                {"practice_ok": False},
                {"practice_ok": False, "practice_review_status": "invalid_or_missing_review"},
                {"practice_ok": True, "practice_review_status": "independence_unconfirmed"},
                {"practice_ok": True, "practice_review_status": "pass", "model_diversity_achieved": True},
            ]
            p.write_text("\n".join(json.dumps({"role": "tel99-mobile", **row}) for row in rows), encoding="utf-8")
            result = academy.dashboard(worker)["roles"]["tel99-mobile"]
            self.assertEqual(result["practice_attempts"], 4)
            self.assertEqual(result["practice_independent_passes"], 1)
            self.assertEqual(result["practice_review_outcomes"]["legacy_unclassified"], 1)
            self.assertEqual(result["practice_review_outcomes"]["invalid_or_missing_review"], 1)


class AcademySchedulingTests(unittest.TestCase):
    @staticmethod
    def receipt(role, family, case, *, control=False, assisted=False):
        return {
            "role": role, "family": family, "case_id": case, "at": "2026-12-11T11:00:00Z",
            "comparable_pair": True, "request_parity": "matched", "difficulty_level": 1,
            "control": {"ok": control}, "assisted": {"ok": assisted},
            "regression": control and not assisted, "observed_gain": assisted and not control,
        }

    def test_duplicate_does_not_accelerate_mastery(self):
        from scripts.agents.automation import intellectual_evaluation as ie
        row = self.receipt("tel99-dev", ie.FAMILIES[0], "same", control=True, assisted=True)
        result = ie.adaptive_schedule([row, row])
        summary = result["mastery_summary"]["tel99-dev:" + ie.FAMILIES[0]]
        self.assertEqual(summary["attempts"], 1)
        self.assertEqual(summary["level"], 1)

    def test_stalled_slot_yields_to_an_unexplored_slot(self):
        from scripts.agents.automation import intellectual_evaluation as ie
        rows = [self.receipt("tel99-dev", ie.FAMILIES[0], str(i)) for i in range(3)]
        target = ie.adaptive_schedule(rows, target_role="tel99-dev")
        self.assertNotEqual(target["family"], ie.FAMILIES[0])

    def test_old_regression_no_longer_dominates_other_slots(self):
        from scripts.agents.automation import intellectual_evaluation as ie
        family = ie.FAMILIES[0]
        rows = [self.receipt("tel99-dev", family, "old", control=True)]
        rows += [self.receipt("tel99-dev", family, str(i)) for i in range(4)]
        target = ie.adaptive_schedule(rows, target_role="tel99-dev")
        self.assertNotEqual(target["family"], family)

    def test_dashboard_counts_distinct_regressions_once(self):
        import tempfile
        from scripts.agents.automation import intellectual_evaluation as ie
        from scripts.agents.automation.continuous_learning_worker import ContinuousLearningWorker
        row = self.receipt("tel99-dev", ie.FAMILIES[0], "same", control=True)
        with tempfile.TemporaryDirectory() as folder:
            worker = ContinuousLearningWorker(Path(folder))
            with patch.object(worker, "_load_comparable_reserved_receipts", return_value=[row, row]):
                result = academy.dashboard(worker)["roles"]["tel99-dev"]
            self.assertEqual(result["paired"], 1)
            self.assertEqual(result["regressions"], 1)
            self.assertEqual(result["recent_regressions"], 1)


if __name__ == "__main__":
    unittest.main()
