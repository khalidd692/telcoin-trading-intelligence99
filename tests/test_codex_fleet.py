"""Station fleet with simulated engines and real dispatcher, filesystem and CAS."""

from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from scripts.agents.automation import codex_fleet as fleet
from scripts.agents.automation import codex_station as station
from scripts.agents.intelligence import catalog, router
from tests.test_codex_station import P32, events


class FleetTests(unittest.TestCase):
    def test_external_flash_port_blocks_before_gpu_check(self):
        with patch.object(station, "HTTP", return_value={"models": []}), patch.object(
            station, "_listening", side_effect=lambda port: port == 18090
        ), patch.object(fleet.team.subprocess, "run", return_value=SimpleNamespace(stdout="")), patch.object(
            station, "_gpu_idle"
        ) as gpu:
            with self.assertRaises(station.StationBlocked):
                fleet.team._idle()
            gpu.assert_not_called()

    def test_other_llama_port_is_detected(self):
        with patch.object(station, "HTTP", return_value={"models": []}), patch.object(
            fleet.team.subprocess, "run", return_value=SimpleNamespace(stdout="llama-server")
        ), patch.object(station, "_listening", return_value=False):
            with self.assertRaises(station.StationBlocked):
                fleet.team._idle()

    def test_only_real_successful_tool_stdout_admits_marker(self):
        marker = "TEL99_abc"
        message = {"type": "item.completed", "item": {
            "type": "command_execution", "exit_code": 0, "aggregated_output": marker + "\n",
        }}
        payload = json.dumps(message) + "\n" + events(text=marker)
        self.assertTrue(station.observe(payload, 0, marker=marker)[1]["tool_marker"])
        self.assertFalse(station.observe(events(text=marker), 0, marker=marker)[1]["tool_marker"])

    def test_candidates_require_current_proof_and_dispatch_across_families(self):
        flash = station.Profile(station.FLASH_ID, "llama.cpp", "flash", 65536)
        inkling = station.Profile("local/station-inkling2-llamacpp", "llama.cpp", "inkling", 32768)
        qualified = fleet.Candidate(flash, "flash-proof", ("llama-server",))
        unqualified = fleet.Candidate(inkling, "new-artifact", ("llama-server",))
        ollama = fleet.Candidate(P32, "ollama-proof", ollama_digest="a")
        actions = []

        @contextmanager
        def activated(candidate, *args):
            actions.append(("start", candidate.profile.model))
            yield candidate.profile
            actions.append(("stop", candidate.profile.model))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = fleet._registry(root)
            for candidate in (qualified, ollama):
                registry.put("responses/" + candidate.identity,
                             {"status": "qualified", "window": candidate.profile.window, "seconds": 1})
            registry.put("responses/old-artifact", {"status": "qualified", "window": 32768, "seconds": 1})
            with patch.object(fleet.team, "_owner_idle"), patch.object(
                fleet, "discover", return_value=[qualified, unqualified, ollama]
            ), patch.object(fleet, "activate", side_effect=activated), patch.object(
                station, "run", return_value={"status": "completed"}
            ):
                options = {"root": root, "cwd": root, "reservation": {}, "flash": None, "write": False}
                fleet.dispatch("test", {}, excluded=set(), **options)
                fleet.dispatch("test", {}, excluded={"qwen4"}, **options)
        self.assertEqual(actions, [("start", P32.model), ("stop", P32.model),
                                   ("start", "flash"), ("stop", "flash")])

    def test_flash_prefill_penalty_applies_even_with_good_quality(self):
        task = station.task_profile("compare")
        flash = station.Profile(station.FLASH_ID, "llama.cpp", "flash", 65536)
        with patch.object(station.provider_router, "load_linux_championship_quality",
                          return_value={flash.id: 1.0, P32.id: 0.92}):
            _, choices = station.plan(task, [flash, P32])
        self.assertEqual(choices[0], P32)
        spec = catalog.by_id(flash.id)
        slow = router.ModelEvidence(prompt_tokens_per_second=7352 / 480)
        fast = router.ModelEvidence(prompt_tokens_per_second=100)
        self.assertGreater(router._rank_key(spec, task, {}, slow), router._rank_key(spec, task, {}, fast))

    def test_flash_transport_allows_slow_prefill_without_replay(self):
        profile = station.Profile(station.FLASH_ID, "llama.cpp", "flash", 65536)
        args = station.codex_command(profile, Path("/repo"))
        timeout = next(arg for arg in args if ".stream_idle_timeout_ms=" in arg)
        self.assertGreater(int(timeout.partition("=")[2]), 480_000)
        self.assertIn("model_providers.tel99_station.stream_max_retries=0", args)

    def test_fingerprint_covers_later_model_shards(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "model-00001-of-00002.gguf"
            second = Path(tmp) / "model-00002-of-00002.gguf"
            first.write_bytes(b"GGUF")
            second.write_bytes(b"GGUF")
            initial = fleet.signature(fleet.gguf_stamp(first))
            second.write_bytes(b"GGUF replacement")
            self.assertNotEqual(initial, fleet.signature(fleet.gguf_stamp(first)))

    def test_failed_capability_does_not_leave_qualified_record(self):
        candidate = fleet.Candidate(P32, "profile")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(fleet, "_lease", return_value=nullcontext({})), patch.object(
                fleet.team, "_owner_idle"
            ), patch.object(fleet, "discover", return_value=[candidate]), patch.object(
                fleet, "activate", return_value=nullcontext(P32)
            ), patch.object(station, "run", return_value={"status": "completed", "tool_marker": False}):
                rows = fleet.qualify(root, None, [])
            self.assertEqual(rows[0]["status"], "rejected")
            self.assertEqual(fleet._registry(root).read("responses/profile")["status"], "rejected")
