"""Recette indépendante TEL99 sur une copie de la livraison Linux."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agents.automation import agent_cli, autonomous_project_runner, ide_coordination
from scripts.agents.automation.continuous_learning_worker import ContinuousLearningWorker


class OperatorRegressions(unittest.TestCase):
    def test_project_operator_parser_constructs(self):
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as result:
            autonomous_project_runner.main(["--help"])
        self.assertEqual(result.exception.code, 0)

    def background_ollama_rc(self, state: Path) -> int:
        # A separate PID exercises inter-process exclusions using only a temporary CAS.
        code = """
from pathlib import Path
import sys
from scripts.agents.automation import ide_coordination as coord

try:
    with coord.local_inference_lease(
        'ollama', state_root=Path(sys.argv[1]), wait_timeout=0, probe_engines=False,
    ):
        raise SystemExit(2)
except coord.ResourceBusyError:
    raise SystemExit(0)
"""
        return subprocess.run(
            [sys.executable, "-B", "-c", code, str(state)], cwd=ROOT, timeout=10, check=False,
        ).returncode

    def test_same_engine_cannot_replace_active_inference_lease(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with ide_coordination.local_inference_lease(
                "ollama", state_root=root, wait_timeout=0, probe_engines=False,
            ) as first:
                rc = self.background_ollama_rc(root)
                self.assertEqual(rc, 0, "second Ollama request entered the inference lease")
                self.assertEqual(ide_coordination.active_leases(root)["active"], [first["lease"]])
            self.assertEqual(ide_coordination.active_leases(root)["active"], [])

    def test_background_with_no_wait_cannot_ignore_owner_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ide_coordination.set_owner_interactive_priority(root, job_id="owner")
            self.assertEqual(self.background_ollama_rc(root), 0, "background request ignored the owner signal")
            with ide_coordination.local_inference_lease(
                "ollama", state_root=root, wait_timeout=0, probe_engines=False, priority="owner",
            ):
                self.assertIsNotNone(ide_coordination.owner_interactive_priority_active(root))

    def test_g8_yields_to_shared_owner_priority_even_with_separate_learning_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shared = root / "shared"
            worker = ContinuousLearningWorker(root / "learning-state")
            with patch.dict(os.environ, {"TEL99_COORDINATION_STATE": str(shared)}):
                ide_coordination.set_owner_interactive_priority(job_id="shared-owner")
                result = worker.run_proactive_cycle(
                    authorized_snapshot={}, daily_key="2026-11-30", probe_engines=False,
                    model_call=lambda *_: self.fail("G8 entered the model callback before yielding"),
                )
            self.assertEqual(result["status"], "YIELDED_TO_OWNER")
            self.assertEqual(worker.load_proactive_state()["daily_executed_keys"], [])

    def test_g8_control_writer_does_not_erase_concurrent_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = ContinuousLearningWorker(tmp)
            before_write = threading.Event()
            finish_write = threading.Event()
            original_save = worker.save_proactive_state

            def paced_save(state):
                if not state.get("enabled", True):
                    before_write.set()
                    if not finish_write.wait(5):
                        raise TimeoutError("test could not release control writer")
                original_save(state)

            errors = []

            def disable():
                try:
                    worker.set_proactive_enabled(False)
                except Exception as exc:
                    errors.append(exc)

            with patch.object(worker, "save_proactive_state", side_effect=paced_save):
                control = threading.Thread(target=disable)
                control.start()
                try:
                    self.assertTrue(before_write.wait(5))
                    with patch.object(worker, "_observe_authorized_signals", return_value=[]):
                        result = worker.run_proactive_cycle(
                            authorized_snapshot={}, daily_key="2026-11-30", probe_engines=False,
                        )
                finally:
                    finish_write.set()
                    control.join(5)
                self.assertFalse(control.is_alive())
            self.assertEqual(errors, [])
            state = worker.load_proactive_state()
            # A serialized writer may defer the cycle. A successful cycle stays recorded.
            self.assertFalse(state["enabled"])
            if result.get("ok"):
                self.assertEqual(state["daily_executed_keys"], ["2026-11-30"])

    def test_reviewed_dry_run_does_not_enter_live_route(self):
        if not hasattr(agent_cli, "run_reviewed_task"):
            self.skipTest("the reviewed route is absent from this version")
        with patch.object(agent_cli, "run_reviewed_task", return_value={"ok": True}) as reviewed:
            with redirect_stdout(io.StringIO()), patch.dict(os.environ, {"TEL99_LINUX_LOCAL": "0"}):
                try:
                    agent_cli.main(["--task", "Documenter une tâche", "--critique", "--dry-run"])
                except SystemExit as exc:
                    self.assertEqual(exc.code, 2)
        reviewed.assert_not_called()

    def test_team_status_does_not_seed_canonical_memory(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as out:
            root = Path(tmp)
            shared = root / "shared"
            with patch.dict(os.environ, {"TEL99_COORDINATION_STATE": str(shared), "TEL99_LINUX_LOCAL": "0"}):
                with patch.object(agent_cli, "DEFAULT_MEM_DIR", root / "no-legacy-memory"):
                    self.assertEqual(agent_cli.main(["--team"]), 0)
            result = json.loads(out.getvalue())
            self.assertEqual(result["total_agents"], 12)
            self.assertFalse(shared.exists())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("existing", "regressions"))
    args = parser.parse_args(argv)
    loader = unittest.defaultTestLoader
    with tempfile.TemporaryDirectory(prefix="tel99-acceptance-") as tmp:
        with patch.dict(os.environ, {
            "TEL99_COORDINATION_STATE": str(Path(tmp) / "shared"),
            "TEL99_LINUX_LOCAL": "0", "PYTHONDONTWRITEBYTECODE": "1",
        }):
            if args.group == "regressions":
                suite = loader.loadTestsFromTestCase(OperatorRegressions)
            else:
                suite = loader.loadTestsFromNames([
                    "tests.test_continuous_learning_worker",
                    "tests.test_cross_engine_coordination",
                    "tests.test_autonomous_project_runner",
                    "tests.test_autonomy_runtime",
                    "tests.test_enterprise_evolution",
                    "tests.test_ultimate_evolution",
                ])
            with patch.object(socket.socket, "connect", side_effect=AssertionError("unexpected network in offline test")):
                result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
