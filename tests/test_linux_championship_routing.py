"""Offline regression tests for the Linux championship handoff."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.agents.automation import provider_router
from scripts.agents.intelligence.router import TaskProfile


MIMO = "local/ollama-mimo-v2.6-9b"
GEMMA = "local/ollama-gemma4-12b-qat"
INVENTORY = {
    "available": True,
    "models": [
        {"id": MIMO, "served_model": "mimo-v2.6:9b-q4_K_M"},
        {"id": GEMMA, "served_model": "gemma4:12b-it-qat"},
    ],
}


class LinuxChampionshipRoutingTests(unittest.TestCase):
    def route(self, rates, *, exclude=()):
        with (
            patch.object(provider_router, "_probe_ollama", return_value=INVENTORY),
            patch.object(provider_router, "load_linux_championship_quality", return_value=rates),
        ):
            return provider_router.route_local_agent(
                TaskProfile(kind="code", needs_tools=False),
                role="development",
                quota_remaining=1,
                exclude=exclude,
            )

    def test_role_preference_cannot_displace_a_qualified_measured_model_without_evidence(self):
        result = self.route({MIMO: 56 / 60})
        self.assertEqual(result["chosen"], MIMO)
        self.assertEqual(result["role_preference"], GEMMA)

    def test_role_preference_can_choose_a_qualified_measured_model(self):
        result = self.route({MIMO: 56 / 60, GEMMA: 48 / 60})
        self.assertEqual(result["chosen"], GEMMA)

    def test_measurement_from_an_excluded_model_does_not_calibrate_a_choice(self):
        result = self.route({MIMO: 56 / 60}, exclude=(MIMO,))
        self.assertEqual(result["chosen"], GEMMA)
        self.assertEqual(result["preference_basis"], "provisional role assignment; not measured success")

    def test_malformed_valid_json_does_not_crash_or_replace_live_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            memory = root / "memory"
            memory.mkdir()
            state = root / "state"
            (state / "learning").mkdir(parents=True)
            (state / "learning" / "measured_quality.json").write_text(
                json.dumps({MIMO: {"success_rate": 0.8}}), encoding="utf-8"
            )
            with (
                patch.object(provider_router, "ROOT", root),
                patch.object(provider_router.ide_coordination, "default_coordination_state_root", return_value=state),
            ):
                for payload in ([], {"models": [1]}, {"models": "invalid"}):
                    with self.subTest(payload=payload):
                        (memory / "linux_championship_measured_quality.json").write_text(
                            json.dumps(payload), encoding="utf-8"
                        )
                        self.assertEqual(provider_router.load_linux_championship_quality(), {MIMO: 0.8})
