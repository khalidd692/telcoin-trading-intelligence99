"""Offline unit tests for G5/G6 continuous learning & G8 bounded proactive council."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agents.automation import ide_coordination
from scripts.agents.automation.local_codex import exclusive
from scripts.agents.automation.continuous_learning_worker import ContinuousLearningWorker


class TestContinuousLearningAndProactiveG8(unittest.TestCase):
    def test_g8_concurrent_same_day_cycle_is_serialized_and_loser_does_not_overwrite_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            worker = ContinuousLearningWorker(td)
            snapshot = {
                "projects": [{"name": "TEL99", "status": "IN_PROGRESS", "missions_accepted": 1, "missions_total": 4}],
                "certification": {"endurance_latest": {"status": "FAILED"}},
                "groq_quotas": {"legacy_unattributed": False},
            }
            entered_execution = threading.Event()
            release_execution = threading.Event()
            original_execute = worker._execute_proactive_cycle_locked

            def paused_execute(**kwargs):
                entered_execution.set()
                if not release_execution.wait(timeout=5):
                    raise AssertionError("test did not release first G8 execution")
                return original_execute(**kwargs)

            worker._execute_proactive_cycle_locked = paused_execute  # type: ignore[method-assign]
            first_result: list[dict] = []
            first = threading.Thread(target=lambda: first_result.append(worker.run_proactive_cycle(
                authorized_snapshot=snapshot, daily_key="2026-11-26", probe_engines=False
            )))
            first.start()
            self.assertTrue(entered_execution.wait(timeout=5), "first cycle never acquired the lock")

            losing = worker.run_proactive_cycle(
                authorized_snapshot=snapshot, daily_key="2026-11-26", probe_engines=False
            )
            self.assertEqual(losing["status"], "DEFERRED")
            self.assertFalse(losing["state_persisted"])
            self.assertFalse(worker.proactive_state_path.exists())

            release_execution.set()
            first.join(timeout=5)
            self.assertFalse(first.is_alive())
            self.assertEqual(len(first_result), 1)
            self.assertIn(first_result[0]["status"], {"PROPOSAL", "DONE"})
            final_state = worker.load_proactive_state()
            self.assertEqual(final_state["daily_executed_keys"].count("2026-11-26"), 1)
            self.assertEqual(final_state["latest_brief"]["brief_id"], first_result[0]["brief_id"])

    def test_g8_rechecks_daily_dedup_after_waiting_for_owner_of_lock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            worker = ContinuousLearningWorker(td)
            state = worker.load_proactive_state()
            state["daily_executed_keys"] = ["2026-11-26"]
            worker.save_proactive_state(state)
            with exclusive(worker.learning_dir / "proactive.lock"):
                result = worker.run_proactive_cycle(
                    authorized_snapshot={}, daily_key="2026-11-26", probe_engines=False
                )
            self.assertEqual(result["status"], "DEFERRED")
            self.assertEqual(result["reason"], "proactive_lock_busy")
            self.assertFalse(result["state_persisted"])
            self.assertEqual(worker.load_proactive_state()["daily_executed_keys"], ["2026-11-26"])

    def test_pause_resume_and_owner_priority_yield(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            worker = ContinuousLearningWorker(td)
            ok, reason = worker.can_run_background(probe_engines=False)
            self.assertTrue(ok, reason)

            worker.pause()
            ok, reason = worker.can_run_background(probe_engines=False)
            self.assertFalse(ok)
            self.assertEqual(reason, "paused_by_owner")

            worker.resume()
            ok, reason = worker.can_run_background(probe_engines=False)
            self.assertTrue(ok)

            ide_coordination.set_owner_interactive_priority(td, job_id="job-test-1", ttl_seconds=60)
            try:
                ok, reason = worker.can_run_background(probe_engines=False)
                self.assertFalse(ok)
                self.assertEqual(reason, "yielded_to_owner_priority")
            finally:
                ide_coordination.clear_owner_interactive_priority(td, job_id="job-test-1")

    def test_full_g6_chain_error_fix_persist_reload_distinct_task(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            worker = ContinuousLearningWorker(td)
            calls: list[str] = []

            def fake_model(role: str, prompt: str) -> str:
                calls.append(prompt)
                if "strict_positive_amount" in prompt and "Previous attempt failed" not in prompt:
                    return (
                        "```python\n"
                        "import math\n"
                        "def strict_positive_amount(value):\n"
                        "    if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:\n"
                        "        raise ValueError('invalid')\n"
                        "    return float(value)\n"
                        "```"
                    )
                if "strict_positive_amount" in prompt and "Previous attempt failed" in prompt:
                    return (
                        "```python\n"
                        "import math\n"
                        "def strict_positive_amount(value):\n"
                        "    if isinstance(value, bool) or not isinstance(value, (int, float)):\n"
                        "        raise TypeError('invalid')\n"
                        "    if not math.isfinite(value) or value <= 0:\n"
                        "        raise ValueError('invalid')\n"
                        "    return float(value)\n"
                        "```"
                    )
                if "validate_order_quantity" in prompt and "isinstance(value, bool)" in prompt:
                    return (
                        "```python\n"
                        "def validate_order_quantity(qty):\n"
                        "    if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:\n"
                        "        raise ValueError('invalid')\n"
                        "    return qty\n"
                        "```"
                    )
                return "def broken(): pass"

            res = worker.run_verified_g6_chain(model_call=fake_model, probe_engines=False)
            self.assertTrue(res["ok"])
            self.assertFalse(res["task_a_initial_passed"])
            self.assertTrue(res["task_a_repaired"])
            self.assertTrue(res["lesson_recalled_after_reload"])
            self.assertTrue(res["task_b_passed"])
            self.assertTrue(res["g6_chain_proven"])
            self.assertEqual(len(calls), 3)

            st = worker.load_state()
            self.assertTrue(st["g6_chain_proven"])
            self.assertEqual(st["verified_lessons_promoted"], 1)
            self.assertFalse(st["lora_training_enabled"])

    def test_g8_proactive_cycle_deliverable_dedup_feedback_and_no_useful_task(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            worker = ContinuousLearningWorker(td)
            snap = {
                "projects": [
                    {"name": "TEL99_BUDGET_FAMILIAL_V2", "status": "IN_PROGRESS", "missions_accepted": 4, "missions_total": 7}
                ],
                "certification": {"endurance_latest": {"status": "FAILED"}},
                "groq_quotas": {"legacy_unattributed": False},
            }

            # 1. Owner priority yields proactive cycle immediately
            ide_coordination.set_owner_interactive_priority(td, job_id="job-owner-busy", ttl_seconds=60)
            try:
                yielded = worker.run_proactive_cycle(
                    authorized_snapshot=snap, trigger="scheduled_idle", daily_key="2026-11-26", probe_engines=False
                )
                self.assertFalse(yielded["ok"])
                self.assertEqual(yielded["status"], "YIELDED_TO_OWNER")
            finally:
                ide_coordination.clear_owner_interactive_priority(td, job_id="job-owner-busy")

            # 2. Scheduled cycle produces 1 bounded verifiable deliverable & morning brief (no auto-approval)
            res1 = worker.run_proactive_cycle(
                authorized_snapshot=snap, trigger="scheduled_idle", daily_key="2026-11-26", probe_engines=False
            )
            self.assertTrue(res1["ok"])
            self.assertEqual(res1["status"], "PROPOSAL")
            self.assertTrue(res1["requires_human_approval"])
            self.assertLessEqual(len(res1["council_roles"]), 3)
            deliverable = Path(td) / res1["deliverable_rel_path"]
            self.assertTrue(deliverable.is_file())
            self.assertNotIn("C:\\Users\\", deliverable.read_text(encoding="utf-8"))

            # 3. Same-day second cycle is deduplicated cleanly without repeating work
            res_dup = worker.run_proactive_cycle(
                authorized_snapshot=snap, trigger="scheduled_idle", daily_key="2026-11-26", probe_engines=False
            )
            self.assertTrue(res_dup["ok"])
            self.assertEqual(res_dup["status"], "NO_USEFUL_TASK")
            self.assertTrue(res_dup["deduplicated"])

            # 4. Owner feedback updates domain weight & persists to MemoryStore
            fb = worker.record_brief_feedback(res1["brief_id"], "useful", note="Bon diagnostic")
            self.assertTrue(fb["ok"])
            self.assertGreater(fb["domain_weight"], 1.0)

            # 5. Next day with NO actionable signals concludes NO_USEFUL_TASK honestly
            empty_snap = {
                "projects": [{"name": "AI_RADAR", "status": "COMPLETED", "missions_accepted": 5, "missions_total": 5}],
                "certification": {"endurance_latest": {"status": "PROVEN"}},
                "groq_quotas": {"legacy_unattributed": False},
                "suppress_beyond_tel99_opportunities": True,
            }
            res_empty = worker.run_proactive_cycle(
                authorized_snapshot=empty_snap, trigger="scheduled_idle", daily_key="2026-11-27", probe_engines=False
            )
            self.assertTrue(res_empty["ok"])
            self.assertEqual(res_empty["status"], "NO_USEFUL_TASK")

            # 6. Multi-role LLM council produces DONE deliverable with 3 distinct role contributions
            role_calls: list[str] = []

            def fake_council(role: str, prompt: str) -> str:
                role_calls.append(role)
                return f"Contribution vérifiée de {role} : analyse factuelle, risques et plan réversible."

            res_done = worker.run_proactive_cycle(
                authorized_snapshot={"projects": [], "certification": {}, "groq_quotas": {}},
                trigger="windows_task_scheduler",
                daily_key="2026-11-28",
                model_call=fake_council,
                probe_engines=False,
            )
            self.assertTrue(res_done["ok"])
            self.assertEqual(res_done["status"], "DONE")
            self.assertEqual(res_done["distinct_council_calls"], 3)
            self.assertEqual(len(role_calls), 3)

    def test_dynamic_queue_open_curiosity_evolution_and_idle_owner_priority(self) -> None:
        import json
        with tempfile.TemporaryDirectory() as tmp:
            worker = ContinuousLearningWorker(tmp, min_free_ram_mib=2500)
            q_add = worker.enqueue_mission(
                "Construire un module CLI d'export facture PME",
                domain="general_projects",
                objective="Outil Python stdlib hors trading avec tests unitaires.",
            )
            self.assertTrue(q_add["ok"])
            self.assertFalse(q_add["deduplicated"])
            q_list = worker.list_mission_queue()
            self.assertEqual(len(q_list["items"]), 1)

            # Empty static signals + open curiosity -> LLM dynamically proposes non-static initiative
            def _curious_council(role: str, prompt: str) -> str:
                if "Propose librement 2 initiatives" in prompt:
                    return json.dumps({
                        "initiatives": [{
                            "title": "Audit automatique de conformité RGPD locale pour PME",
                            "domain": "general_projects",
                            "question": "Comment vérifier sans fuite ni cloud les logs locaux d'une PME ?",
                            "hypothesis": "Un script Python stdlib détecte les champs PII non chiffrés.",
                            "prediction": "Rapport structuré actionnable sans accès externe.",
                            "risk": "Données d'entrée hétérogènes.",
                        }]
                    })
                return f"Analyse vérifiée ({role}) : faits, risques et plan réversible hors production."

            res_curious = worker.run_proactive_cycle(
                authorized_snapshot={
                    "projects": [], "certification": {}, "groq_quotas": {},
                    "enable_open_curiosity": True,
                },
                trigger="open_curiosity_test",
                daily_key="2026-11-29",
                model_call=_curious_council,
                probe_engines=False,
            )
            self.assertTrue(res_curious["ok"])
            self.assertEqual(res_curious["status"], "DONE")

            # Evolution runtime bridge (PTC + HALO + SkillOpt + Champion-Challenger)
            evo = worker.run_evolution_cycle(model_call=None, probe_engines=False)
            self.assertTrue(evo["ok"])
            self.assertTrue(evo["ptc"]["all_ok"])
            self.assertTrue(evo["halo"]["ok"])
            self.assertIn("skillopt", evo)
            self.assertIn("champion_challenger", evo)

            # Owner interactive priority blocks idle cycle cleanly
            ide_coordination.set_owner_interactive_priority(tmp, job_id="job-idle-yield", ttl_seconds=60)
            try:
                idle_yielded = worker.run_idle_cycle(
                    authorized_snapshot={"projects": [], "certification": {}, "groq_quotas": {}},
                    probe_engines=False,
                )
            finally:
                ide_coordination.clear_owner_interactive_priority(tmp, job_id="job-idle-yield")
            self.assertFalse(idle_yielded["ok"])
            self.assertEqual(idle_yielded["status"], "YIELDED_TO_OWNER")

    def test_session_persists_on_sigterm_and_queue_dedup(self) -> None:
        import json, os, signal
        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("TEL99_NO_DESKTOP_NOTIFY")
            os.environ["TEL99_NO_DESKTOP_NOTIFY"] = "1"
            try:
                worker = ContinuousLearningWorker(tmp, min_free_ram_mib=2500)
                add1 = worker.enqueue_mission("Outil CLI audit reseau local", domain="linux_ops")
                self.assertFalse(add1["deduplicated"])
                mid = add1["item"]["id"]
                worker._mark_queue_item_status(mid, "DONE")
                # Attempting to re-enqueue already-DONE mission must deduplicate (never add DONE+PENDING duplicate)
                add2 = worker.enqueue_mission("Outil CLI audit reseau local", domain="linux_ops")
                self.assertTrue(add2["deduplicated"])
                self.assertEqual(len(worker.list_mission_queue()["items"]), 1)

                # Interrupted session via SIGTERM must still persist session_summary.json cleanly
                def _sig_interrupt(_role: str, _prompt: str) -> str:
                    os.kill(os.getpid(), signal.SIGTERM)
                    return ""

                summary = worker.run_autonomous_session(
                    authorized_snapshot={"projects": []},
                    max_minutes=5,
                    max_initiatives=2,
                    trigger="sigterm_test",
                    model_call=_sig_interrupt,
                    probe_engines=False,
                )
                self.assertIn("interrupted_signal_", summary["stop_reason"])
                self.assertTrue((Path(tmp) / "learning" / "session_summary.json").is_file())
                saved = json.loads((Path(tmp) / "learning" / "session_summary.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["trigger"], "sigterm_test")

                # Verify G8 brief NEVER marks project_build items as DONE, and semantic duplicate detection works
                dup_sem = worker.enqueue_mission("Outil CLI pour un audit reseau local", domain="linux_ops")
                self.assertTrue(dup_sem["deduplicated"])
                pb = worker.enqueue_mission("Construire outil CLI benchmark local avec tests unitaires", domain="project_build")
                self.assertFalse(pb["deduplicated"])
                cands = worker._observe_authorized_signals({"projects": []})
                self.assertFalse(any(c.get("domain") == "project_build" for c in cands))
            finally:
                if old_env is None:
                    os.environ.pop("TEL99_NO_DESKTOP_NOTIFY", None)
                else:
                    os.environ["TEL99_NO_DESKTOP_NOTIFY"] = old_env

    def test_project_exception_isolates_mission_and_continues_to_next_mission_and_stops_on_critical(self) -> None:
        import json, os
        from unittest.mock import patch
        from scripts.agents.automation import autonomous_project_runner as runner

        with tempfile.TemporaryDirectory() as tmp:
            old_env = os.environ.get("TEL99_NO_DESKTOP_NOTIFY")
            os.environ["TEL99_NO_DESKTOP_NOTIFY"] = "1"
            try:
                worker = ContinuousLearningWorker(tmp, min_free_ram_mib=2500)
                st = worker.load_state()
                st["g6_chain_proven"] = True
                st["transfer_verified"] = True
                worker.save_state(st)

                bad = worker.enqueue_mission("Outil CSV défaillant test", domain="project_build")["item"]
                good = worker.enqueue_mission("Outil JSON comparateur test", domain="project_build")["item"]

                def _stub_project(*, goal_text, project_dir, **_kwargs):
                    if "défaillant" in goal_text or bad["id"] in str(project_dir):
                        raise RuntimeError("Coordinator failed to produce valid plan after 3 attempts: dependency cycle")
                    return {
                        "ok": True,
                        "status": "ACCEPTED",
                        "missions_accepted": 3,
                        "missions_total": 3,
                        "deliverables": [{"file": "app/main.py"}],
                    }

                with patch.object(runner, "run_autonomous_project", side_effect=_stub_project):
                    s1 = worker.run_autonomous_session(
                        authorized_snapshot={"projects": [], "enable_open_curiosity": False},
                        max_minutes=5,
                        max_initiatives=2,
                        trigger="resilience_test",
                        model_call=None,
                        probe_engines=False,
                        build_queued_projects=True,
                    )
                self.assertTrue(s1["ok"], s1)
                q1 = {it["id"]: it for it in worker.load_mission_queue()["items"]}
                # Failing project #1 was isolated (BLOCKED cycles=1), while project #2 continued and succeeded (DONE)
                self.assertEqual(q1[bad["id"]]["status"], "BLOCKED")
                self.assertEqual(q1[bad["id"]]["repair_cycles"], 1)
                self.assertEqual(q1[good["id"]]["status"], "DONE")
                self.assertTrue((Path(tmp) / "learning" / "failure_library.json").is_file())

                # Second failure on same mission marks BLOCKED_SKIPPED cleanly so queue is never blocked forever
                with patch.object(runner, "run_autonomous_project", side_effect=_stub_project):
                    s2 = worker.run_autonomous_session(
                        authorized_snapshot={"projects": [], "enable_open_curiosity": False},
                        max_minutes=5,
                        max_initiatives=2,
                        trigger="resilience_test_2",
                        model_call=None,
                        probe_engines=False,
                        build_queued_projects=True,
                    )
                self.assertTrue(s2["ok"], s2)
                q2 = {it["id"]: it for it in worker.load_mission_queue()["items"]}
                self.assertEqual(q2[bad["id"]]["status"], "BLOCKED_SKIPPED")
                self.assertEqual(q2[bad["id"]]["repair_cycles"], 2)

                # Critical security violation MUST still halt the session immediately
                worker.enqueue_mission("Outil sécurité critique test", domain="project_build")

                def _stub_critical(**_kwargs):
                    raise RuntimeError("security violation: prompt_injection detected")

                with patch.object(runner, "run_autonomous_project", side_effect=_stub_critical):
                    s_crit = worker.run_autonomous_session(
                        authorized_snapshot={"projects": [], "enable_open_curiosity": False},
                        max_minutes=5,
                        max_initiatives=3,
                        trigger="critical_stop_test",
                        model_call=None,
                        probe_engines=False,
                        build_queued_projects=True,
                    )
                self.assertFalse(s_crit["ok"])
                self.assertEqual(s_crit["stop_reason"], "critical_stop:RuntimeError")
            finally:
                if old_env is None:
                    os.environ.pop("TEL99_NO_DESKTOP_NOTIFY", None)
                else:
                    os.environ["TEL99_NO_DESKTOP_NOTIFY"] = old_env


if __name__ == "__main__":
    unittest.main()
