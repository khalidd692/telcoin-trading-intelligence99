"""Simulated model outputs and real local files/CAS. No GPU validation."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.agents.automation import codex_collaboration as team, codex_station as station
from scripts.agents.intelligence.memory import MemoryStore
from tests.test_codex_station import P32, P64, events


def result(model_id, engine, answer):
    return {"status": "completed", "answer": answer, "mission": model_id.split("/")[-1],
            "attempt": {"binding": [engine, model_id, 32768], "decision": {"chosen": model_id}}}


class CollaborationTests(unittest.TestCase):
    def test_admit_128k_from_live_tag_configuration(self):
        alias = "tel99-codex-qwen4:128k"
        responses = {
            "/api/ps": {"models": [{"name": alias, "context_length": 131072}]},
            "/api/tags": {"models": [{"name": alias}]},
            "/api/show": {"capabilities": ["tools"], "parameters": "num_ctx 131072"},
        }
        with patch.object(station, "HTTP", side_effect=lambda _, url, **kw: responses[url]), patch.object(
            station, "_listening", return_value=False
        ):
            profiles = station.inventory()
            self.assertEqual(profiles[0].window, 131072)
            _, chosen = station.plan(station.task_profile("a" * 55000), profiles)
            self.assertEqual(chosen, profiles)

    def test_flash_exact_alias_and_slot_bounds(self):
        responses = {"/api/ps": {"models": []}, "/health": {"status": "ok"},
                     "/slots": [{"is_processing": False, "n_ctx": 65536}],
                     "/v1/models": {"data": [{"id": "flash-active"}]}}
        with patch.object(station, "HTTP", side_effect=lambda _, url: responses[url]), patch.object(
            station, "_listening", side_effect=lambda port: port == 8080
        ), patch.dict(os.environ, {"TEL99_CODEX_FLASH_ALIAS": "flash-active"}):
            self.assertEqual(station.inventory()[0].id, station.FLASH_ID)
            responses["/v1/models"]["data"][0]["id"] = "different"
            self.assertEqual(station.inventory(), [])

    def test_refuse_resident_ollama_before_switch(self):
        with patch.object(station, "HTTP", return_value={"models": [{"name": "m2"}]}), patch.object(
            station, "_gpu_idle"
        ) as gpu:
            with self.assertRaises(station.StationBlocked):
                team._idle()
            gpu.assert_not_called()

    def test_no_production_outside_private_workspace(self):
        with self.assertRaises(station.StationBlocked):
            station.run("draft", cwd=Path("/project"), root=Path("/state"), write=True)

    def test_stage_handoff_and_reviewer_exclusion(self):
        identifier = "a" * 32
        job = {"mission": "draft", "write": True, "phases": [
            {"role": "production", "task": "make draft"},
            {"role": "delegation", "task": "analyse"},
            {"role": "verification", "task": "inspect"},
        ]}
        generated = [
            result("local/station-qwen4", "ollama", "proof-a"),
            result("local/station-gemma4", "ollama", "proof-b"),
            result(station.FLASH_ID, "llama.cpp", "verified\nTEL99_VERDICT: PASS"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(team, "_owner_idle"), patch.object(team, "_dispatch", side_effect=generated) as call:
                state = team.collaborate(root, identifier, job)
            self.assertEqual(state["status"], "completed")
            self.assertEqual(call.call_args_list[1].kwargs["excluded"], {"qwen4"})
            self.assertEqual(call.call_args_list[2].kwargs["excluded"], {"qwen4", "gemma4"})
            self.assertTrue(call.call_args_list[0].kwargs["write"])
            self.assertFalse(call.call_args_list[2].kwargs["write"])
            self.assertIn("proof-a", call.call_args_list[2].args[0])
            self.assertFalse(team.cas.active_leases(root)["active"])
            memory = MemoryStore(root / "codex-private" / "handoffs")
            self.assertEqual(memory.get(identifier, "phase-0").body, "proof-a")
            self.assertFalse(memory.get(identifier, "phase-0").verified)
            with patch.object(team, "_dispatch") as launch:
                self.assertEqual(team.collaborate(root, identifier), state)
                launch.assert_not_called()

    def test_pressure_continues_from_private_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(station, "inventory", return_value=[P32, P64]), patch.object(
                station, "_revalidate"
            ), patch.object(
                station, "execute",
                side_effect=[(0, events(text="artifact markers", input_tokens=25500)), (0, events())],
            ) as launch:
                first = station.run("analyse", cwd=root, root=root)
                second = station.run("continue", cwd=root, root=root, resume=first["mission"])
            self.assertTrue(second["attempt"]["carried"])
            self.assertNotIn("resume", launch.call_args.args[0])
            self.assertIn("artifact markers", launch.call_args.args[1])
            self.assertEqual(first["mission"], second["mission"])

    def test_flash_profile_cannot_set_network_or_remote_model(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"TEL99_CODEX_FLASH_ALIAS": "flash"}):
            root = Path(tmp)
            binary = root / "llama-server"
            binary.touch(mode=0o700)
            path = root / "Flash-Next-Q2_0-00001-of-00002.gguf"
            path.touch()
            profile = root / "profile.json"
            profile.write_text(team.json.dumps({"binary": str(binary), "model": str(path),
                                                 "options": {"--host": "0.0.0.0"}}))
            with self.assertRaises(station.StationBlocked):
                team.flash_command(profile)

    def test_smoke_does_not_unload_if_admission_failed_before_launch(self):
        from contextlib import nullcontext
        from tests.test_codex_station import P32

        with patch.object(team.cas, "local_inference_lease", return_value=nullcontext({})), patch.object(
            team, "_owner_idle"
        ), patch.object(
            station, "inventory", return_value=[P32]
        ), patch.object(
            station, "run", side_effect=station.StationBlocked("Station changed before launch")
        ), patch.object(station, "_retire_failed_load") as unload:
            with self.assertRaises(station.StationBlocked):
                team.smoke(Path("/station"), 32768)
        unload.assert_not_called()
