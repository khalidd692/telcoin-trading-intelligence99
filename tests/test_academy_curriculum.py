import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.agents.automation import academy_curriculum as curriculum, codex_academy, intellectual_evaluation as ie
from scripts.agents.automation.continuous_learning_worker import ContinuousLearningWorker, _OllamaReply
from scripts.agents.intelligence.memory import COMMON_PROJECT, MemoryStore

SPEC = {"domain": "service-delivery", "competency": "dependency-planning",
        "oracle": "dependency-planning", "method": "Énumérer les options admissibles et vérifier les contraintes indépendamment."}
MENTORS = ("local/station-qwen4", "local/station-gemma4")


def receipt(case, ok=False, *, level=5, regression=False):
    return {"case_id": case, "comparable_pair": True, "request_parity": "matched",
            "control": {"ok": ok}, "difficulty_level": level, "regression": regression}


class CurriculumTests(unittest.TestCase):
    def test_diagnostics_detect_stagnation_and_count_each_trial_once(self):
        rows = [receipt("a"), receipt("a"), receipt("b"), receipt("c", regression=True)]
        status = curriculum.diagnostics(rows)
        self.assertTrue(status["stagnation"])
        self.assertTrue(status["unproductive_repetition"])
        self.assertEqual(status["repetitions"], 1)
        self.assertEqual(status["regressions"], 1)
        self.assertTrue(status["missing_competency"])

    def test_mastery_beyond_legacy_ceiling(self):
        status = curriculum.diagnostics([receipt("a", True, level=8), receipt("b", True, level=8)])
        self.assertTrue(status["mastery"])
        self.assertTrue(status["ceiling"])
        self.assertEqual(status["next_level"], 9)

    def test_declarative_oracles_are_seeded_and_reject_wrong_answers(self):
        for oracle in curriculum.ORACLES:
            spec = {**SPEC, "oracle": oracle}
            low = curriculum._case("curriculum-example", spec, 5, 42)
            fresh = curriculum._case("curriculum-example", spec, 8, 41)
            self.assertNotEqual(low["prompt"], fresh["prompt"])
            self.assertEqual(ie.check_answer(fresh, fresh["expected"]), [])
            self.assertTrue(ie.check_answer(fresh, {}))
            self.assertTrue(ie.check_answer(fresh, {**fresh["expected"], "extra": True}))
            self.assertEqual(curriculum._case("curriculum-example", spec, 8, 41)["prompt"], fresh["prompt"])
        self.assertIsNone(curriculum.parse_program({**SPEC, "expected": {"answer": "forge"}}))

    def test_cross_family_review_and_real_reserved_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = ContinuousLearningWorker(Path(tmp))
            memory = MemoryStore(worker.memory_root)
            calls = []

            def call(role, prompt, *, model=None):
                calls.append(model)
                if model == MENTORS[0]:
                    return _OllamaReply(json.dumps(SPEC), "producer")
                if model == MENTORS[1]:
                    return _OllamaReply('{"approved":true}', "reviewer")
                raise AssertionError("reserved invocation handled by existing oracle fixture")

            def trial(case, role, model_call, *, phase, **kwargs):
                assisted = phase == "reserved_assisted"
                return {"model": "student", "status": "VERIFIED" if assisted else "FAILED_VERIFICATION",
                        "ok": assisted, "request_settings_sha256": "a" * 64, "failed_checks": []}

            with patch.object(ie, "run_case", side_effect=trial):
                result = curriculum.renew(worker, memory, call, role="tel99-dev",
                                          mentors=MENTORS, health=curriculum.diagnostics([]), counter=0)
            self.assertEqual(calls, list(MENTORS))
            self.assertTrue(result["observed_gain"])
            self.assertEqual(result["level"], 5)
            self.assertTrue(memory.get(curriculum.PROJECT, result["program"]).verified)
            self.assertTrue(memory.get(COMMON_PROJECT, result["program"]).verified)
            self.assertFalse(worker.load_state().get("reserved_eval_cursor"))
            rows = worker._load_comparable_reserved_receipts()
            self.assertEqual(rows[0]["family"], result["program"])
            self.assertEqual(rows[0]["difficulty_level"], 5)
            self.assertEqual(len(json.loads((worker.learning_dir / "retention_schedule.json").read_text())["items"]), 2)
            self.assertEqual(codex_academy.dashboard(worker)["roles"]["tel99-dev"]["curriculum_trials"], 1)

    def test_proposer_cannot_approve_with_the_same_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = ContinuousLearningWorker(Path(tmp))
            memory = MemoryStore(worker.memory_root)
            replies = iter((_OllamaReply(json.dumps(SPEC), "same"), _OllamaReply('{"approved":true}', "same")))
            self.assertIsNone(curriculum.renew(
                worker, memory, lambda *args, **kw: next(replies), role="tel99-dev",
                mentors=MENTORS, health=curriculum.diagnostics([]), counter=0,
            ))
            self.assertFalse(memory.all_entries(curriculum.PROJECT, include_common=False))

    def test_retention_rebuilds_an_unseen_advanced_case_and_generalizes(self):
        from scripts.agents.intelligence.memory import Entry
        with tempfile.TemporaryDirectory() as tmp:
            worker = ContinuousLearningWorker(Path(tmp))
            memory = MemoryStore(worker.memory_root)
            key = "curriculum-retention-test"
            memory.record(Entry(key, curriculum.PROJECT, "procedure", "Planification",
                                json.dumps(SPEC), verified=True, verified_by="reviewer"))
            worker._schedule_retention_checks(
                role="tel99-dev", family=key, method_version=key, method_sha256=None,
                base_seed=5, difficulty_level=7, promoted_memory_id=key, evaluated_model="student",
            )
            schedule_path = worker.learning_dir / "retention_schedule.json"
            schedule = json.loads(schedule_path.read_text())
            self.assertEqual(schedule["items"][0]["difficulty_level"], 7)
            schedule["items"][0]["due_at_ts"] = 0
            schedule_path.write_text(json.dumps(schedule))
            seen = []

            def trial(case, role, model_call, **kwargs):
                seen.append(case["id"])
                model_call(role, "assessment")
                return {"model": "student", "status": "VERIFIED", "ok": True}

            with patch.object(ie, "run_case", side_effect=trial):
                report = worker._run_due_retention_check(
                    model_call=lambda *_: self.fail("student must be pinned"),
                    pinned_model_call=lambda *args, **kw: self.assertEqual(kw["model"], "student"),
                    test_generalization=True,
                )
            self.assertEqual(len(seen), 2)
            self.assertTrue(seen[0].startswith(f"{key}-7-"))
            self.assertTrue(seen[1].startswith(f"{key}-8-"))
            self.assertTrue(report["retention_check"]["zero_hint_generalization_ok"])
