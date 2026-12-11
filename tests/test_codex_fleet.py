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

    def test_qualify_successive_families_after_ollama_and_gpu_release(self):
        from dataclasses import replace
        from scripts.agents.automation import ide_coordination as cas

        gemma = replace(P32, id="local/station-gemma4", model="gemma4:26b-a4b-it-qat")
        candidates = [fleet.Candidate(p, p.id, ollama_digest="digest") for p in (P32, gemma)]
        state = {"loaded": None, "pending_release": 0}
        timeline = []

        def http(_port, path, *, payload=None, **_kw):
            if path == "/api/generate":
                self.assertIsNone(state["loaded"])
                self.assertEqual(state["pending_release"], 0)
                state["loaded"] = payload["model"]
                timeline.append(("load", state["loaded"]))
                return {"done": True}
            self.assertEqual(path, "/api/ps")
            name = state["loaded"] if state["pending_release"] != 1 else None
            return {"models": [{"name": name, "digest": "digest", "context_length": 32768}] if name else []}

        def unload(models, *, options):
            self.assertEqual(models, [state["loaded"]])
            self.assertEqual(options, {"num_ctx": 32768})
            timeline.append(("unload-request", state["loaded"]))
            state["pending_release"] = 2
            return models

        def progress(_delay):
            if state["pending_release"]:
                state["pending_release"] -= 1
                if not state["pending_release"]:
                    timeline.append(("gpu-free", state["loaded"]))
                    state["loaded"] = None

        def accepted(prompt, **kwargs):
            marker = kwargs["qualify_marker"]
            return {"status": "completed", "tool_marker": True, "answer": marker,
                    "attempt": {"observation": {"tokens": 12}}}

        def ready(_root):
            self.assertIsNone(state["loaded"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lease = {"lease_id": "test", "actor": "engine:codex-collaboration"}
            with patch.object(fleet, "_lease", return_value=nullcontext({"lease": lease})), patch.object(
                fleet, "discover", return_value=candidates
            ), patch.object(
                fleet.team, "_owner_idle", side_effect=ready
            ), patch.object(fleet.team, "_station_released", side_effect=lambda: state["pending_release"] == 0), patch.object(
                station, "HTTP", side_effect=http
            ), patch.object(fleet, "_ollama_tags", return_value={p.model: "digest" for p in (P32, gemma)}), patch.object(
                fleet.local_model_routing, "available_memory_mib", return_value=4096
            ), patch.object(fleet.ollama_native, "_wait_for_thermal_headroom"), patch.object(
                cas, "unload_ollama_models", side_effect=unload
            ), patch.object(cas, "renew_lease") as renew, patch.object(
                cas.time, "sleep", side_effect=progress
            ), patch.object(station, "run", side_effect=accepted):
                rows = fleet.qualify(root, None, [])
            self.assertGreaterEqual(renew.call_count, 4)
        self.assertEqual([row["status"] for row in rows], ["qualified", "qualified"])
        self.assertEqual(timeline, [
            ("load", P32.model), ("unload-request", P32.model), ("gpu-free", P32.model),
            ("load", gemma.model), ("unload-request", gemma.model), ("gpu-free", gemma.model),
        ])

    def test_release_timeout_keeps_successful_proof_and_stops_batch(self):
        from dataclasses import replace
        from scripts.agents.automation import ide_coordination as cas

        first = fleet.Candidate(P32, "first")
        second = fleet.Candidate(replace(P32, model="next"), "second")

        @contextmanager
        def delayed(*_args):
            yield P32
            raise cas.InferenceReleaseTimeout("GPU still occupied")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(fleet, "_lease", return_value=nullcontext({})), patch.object(
                fleet, "discover", return_value=[first, second]
            ), patch.object(fleet.team, "_owner_idle"), patch.object(
                fleet, "activate", side_effect=delayed
            ) as activate, patch.object(
                station, "run", side_effect=lambda prompt, qualify_marker, **kw: {
                    "status": "completed", "tool_marker": True, "answer": qualify_marker,
                    "attempt": {"observation": {"tokens": 12}},
                }
            ):
                rows = fleet.qualify(root, None, [])
            self.assertEqual(rows[0]["status"], "blocked_release")
            activate.assert_called_once()
            registry = fleet._registry(root)
            self.assertEqual(registry.read("responses/first")["status"], "qualified")
            self.assertIsNone(registry.read("responses/second"))

    def test_existing_fingerprint_is_reused_without_model_launch(self):
        candidate = fleet.Candidate(P32, "existing")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = fleet._registry(root)
            proof = {"status": "qualified", "window": 32768, "model": P32.model, "seconds": 23.324}
            registry.put("responses/existing", proof)
            with patch.object(fleet, "_lease", return_value=nullcontext({})), patch.object(
                fleet.team, "_owner_idle"
            ), patch.object(fleet, "discover", return_value=[candidate]), patch.object(fleet, "activate") as activate:
                rows = fleet.qualify(root, None, [])
            activate.assert_not_called()
            self.assertEqual(rows, [{**proof, "reused": True}])
            self.assertEqual(registry.read("responses/existing"), proof)

    def test_release_does_not_unload_an_external_ollama_model(self):
        from scripts.agents.automation import ide_coordination as cas

        lease = {"lease_id": "test", "actor": "engine:codex-collaboration"}
        with patch.object(cas, "wait_for_inference_release", side_effect=lambda _root, _lease, probe: probe()), patch.object(
            station, "HTTP", return_value={"models": [{"name": "external"}]}
        ), patch.object(cas, "unload_ollama_models") as unload:
            station._retire_failed_load(P32, root=Path("/state"), reservation={"lease": lease})
        unload.assert_not_called()

    def test_managed_llama_waits_for_gpu_after_owned_process_exits(self):
        from unittest.mock import MagicMock
        from scripts.agents.automation import ide_coordination as cas

        server = MagicMock(pid=321)
        server.__enter__.return_value = server
        server.poll.return_value = None
        release_observations = []
        profile = station.Profile(station.FLASH_ID, "llama.cpp", "flash", 65536, True)

        def available():
            server.wait.assert_called_once_with(timeout=15)
            release_observations.append("probe")
            return len(release_observations) == 2

        lease = {"lease_id": "test", "actor": "engine:codex-collaboration"}
        with patch.object(fleet.team, "_owner_idle"), patch.object(
            fleet.team, "_served", return_value=True
        ), patch.object(
            fleet.team.subprocess, "Popen", return_value=server
        ), patch.object(
            fleet.team.subprocess, "run",
            return_value=SimpleNamespace(stdout='LISTEN 127.0.0.1:8080 users:(("llama-server",pid=321,fd=5))'),
        ), patch.object(cas, "owner_interactive_priority_active", return_value=None), patch.object(
            cas, "renew_lease"
        ), patch.object(cas.time, "sleep"), patch.object(fleet.team, "_station_released", side_effect=available):
            with fleet.team.managed_llama(["llama-server"], profile, Path("/state"), {"lease": lease}):
                server.terminate.assert_not_called()
        server.terminate.assert_called_once()
        server.kill.assert_not_called()
        self.assertEqual(len(release_observations), 2)

    def test_release_wait_expires_under_same_cas_lease(self):
        from scripts.agents.automation import ide_coordination as cas

        lease = {"lease_id": "test", "actor": "engine:codex-collaboration"}
        with patch.object(cas, "renew_lease") as renew, patch.object(
            cas.time, "monotonic", side_effect=[0, 0, 0.5]
        ), patch.object(cas.time, "sleep"):
            with self.assertRaises(cas.InferenceReleaseTimeout):
                cas.wait_for_inference_release(Path("/state"), lease, lambda: False, timeout=0.5)
        renew.assert_called_once_with(Path("/state"), "test", actor=lease["actor"])

    def test_cleanup_only_launcher_remains_compatible_with_station_proofs(self):
        launcher_hash = fleet.signature(Path(station.__file__).read_text(encoding="utf-8"))
        self.assertEqual(
            fleet.CLEANUP_COMPATIBLE_FINGERPRINTS[launcher_hash],
            "493da5914daaecfd11c01d8616759d57b6be6fdca4c7301c3e877fc34bb90b56",
        )
