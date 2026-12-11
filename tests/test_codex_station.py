"""Station protocol fixtures. No local model or GPU is called by these tests."""

import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts.agents.automation import codex_station as station, ide_coordination as cas
from scripts.agents.protocol.store import FileStore

P32 = station.Profile("local/station-qwen4", "ollama", "tel99-codex-qwen4:32k", 32768)
P64 = station.Profile("local/station-qwen4", "ollama", "tel99-codex-qwen4:64k", 65536)


def events(*, text="TEL99 ok", tokens=3, tool=False, input_tokens=100):
    rows = [{"type": "thread.started", "thread_id": "thread-id"}]
    if tool:
        rows.append({"type": "item.started", "item": {"type": "command_execution"}})
    return "\n".join(map(json.dumps, [*rows,
        {"type": "item.completed", "item": {"type": "agent_message", "text": text}},
        {"type": "turn.completed", "usage": {"input_tokens": input_tokens,
         "cached_input_tokens": 0, "output_tokens": tokens}},
    ]))


class StationTests(unittest.TestCase):
    def test_select_context_and_refuse_overflow(self):
        for size, expected in ((10, [P32]), (22000, [P64]), (60000, [])):
            with self.subTest(size=size):
                _, options = station.plan(station.task_profile("a" * size), [P64, P32])
                self.assertEqual(options, expected)

    def test_router_uses_championship_and_existing_fallback(self):
        gemma = station.Profile("local/station-gemma4", "ollama", "gemma4:26b-a4b-it-qat", 32768)
        decision, options = station.plan(station.task_profile("corrige test.py"), [gemma, P32])
        self.assertEqual(options, [P32, gemma])
        self.assertEqual(decision.chosen.id, P32.id)

    def test_inventory_uses_served_context_and_protects_resident_model(self):
        def probe(_port, endpoint, **kwargs):
            if endpoint == "/api/ps":
                return {"models": [{"name": P64.model}]}
            if endpoint == "/api/tags":
                return {"models": [{"name": P64.model}, {"name": P32.model}]}
            self.assertEqual(kwargs["payload"]["model"], P64.model)
            return {"capabilities": ["tools"], "parameters": "num_ctx 32768"}
        with patch.object(station, "HTTP", side_effect=probe), patch.object(station, "_listening", return_value=False):
            self.assertEqual(station.inventory(), [station.replace(P64, window=32768, resident=True)])

    def test_remote_alias_excluded(self):
        with patch.object(station, "HTTP", return_value={"capabilities": ["tools"], "parameters": "num_ctx 32768",
                                                       "remote_model": "cloud-model"}):
            self.assertIsNone(station._ollama_context(P32.model))

    def test_llama_requires_idle_slots_and_conservative_window(self):
        data = {
            "/api/ps": {"models": []},
            "/health": {"status": "ok"},
            "/slots": [{"is_processing": False, "n_ctx": 65536}],
            "/v1/models": {"data": [{"id": "Ternary-Bonsai-2.5-27B-Q2_0.gguf"}]},
        }
        with patch.object(station, "HTTP", side_effect=lambda _, url: data[url]), patch.object(
            station, "_listening", side_effect=lambda port: port == 8080
        ):
            self.assertEqual(station.inventory()[0].window, 32768)
            data["/slots"][0]["is_processing"] = True
            with self.assertRaises(station.StationBlocked):
                station.inventory()

    def test_observe_empty_single_token_context_and_generic_errors(self):
        self.assertEqual(station.observe(events(text=""), 0)[0], "empty_or_one_token")
        self.assertEqual(station.observe(events(tokens=1), 0)[0], "empty_or_one_token")
        self.assertEqual(station.observe(events(tokens=1, tool=True), 0)[0], "empty_after_tool")
        self.assertEqual(station.observe(events(), 1)[0], "api_or_cli_error")
        fail = json.dumps({"type": "turn.failed", "error": {"message": "context_length_exceeded"}})
        self.assertEqual(station.observe(fail, 1)[0], "context_exceeded")
        tool = json.dumps({"type": "item.started", "item": {"type": "command_execution"}})
        self.assertEqual(station.observe(tool + "\n" + fail, 1)[0], "context_after_tool")

    def test_provider_and_sandbox_args(self):
        argv = station.codex_command(P64, Path("/repo"), "thread-id")
        self.assertEqual(argv[-5:], ["resume", "--json", "--ignore-user-config", "thread-id", "-"])
        self.assertIn("read-only", argv)
        self.assertIn('model_providers.tel99_station.base_url="http://127.0.0.1:11434/v1"', argv)
        self.assertIn('model_providers.tel99_station.wire_api="responses"', argv)
        self.assertIn("model_auto_compact_token_limit=57344", argv)
        self.assertIn("--ignore-user-config", argv)
        self.assertIn('projects={ "/repo" = { trust_level = "untrusted" } }', argv)
        self.assertNotIn("--ignore-rules", argv)
        self.assertEqual(argv[-1], "-")

    def test_gpu_conflict_prevents_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cas.acquire_lease(root, actor="engine:llama.cpp", resource_id=cas.LOCAL_INFERENCE_RESOURCE)
            with patch.object(station, "inventory", return_value=[P32]), patch.object(station, "execute") as launch:
                with self.assertRaises(cas.ResourceBusyError):
                    station.run("analyse", cwd=root, root=root)
                launch.assert_not_called()

    def test_controlled_context_retry_and_resume(self):
        contexts = json.dumps({"type": "error", "message": "maximum context"})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(station, "inventory", return_value=[P32, P64]), patch.object(station, "_revalidate"), patch.object(
                station, "_retire_failed_load"
            ) as unload, patch.object(
                station, "execute", side_effect=[(1, contexts), (0, events()), (0, events())]
            ) as launch:
                result = station.run("analyse", cwd=root, root=root)
                unload.assert_called_once()
                self.assertEqual(unload.call_args.args, (P32,))
                self.assertEqual(unload.call_args.kwargs["root"], root)
                self.assertEqual(result["attempt"]["binding"][-1], 65536)
                continued = station.run("continue", cwd=root, root=root, resume=result["mission"])
                self.assertEqual(continued["mission"], result["mission"])
                self.assertIn("thread-id", launch.call_args.args[0])
            saved = FileStore(root / "codex-private").read("codex-station/" + result["mission"])
            self.assertEqual([x["status"] for x in saved["attempts"]],
                             ["context_exceeded", "completed", "completed"])
            self.assertFalse(cas.active_leases(root)["active"])

    def test_interruption_checkpoints_and_releases_without_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(station, "inventory", return_value=[P32, P64]), patch.object(
                station, "_revalidate"
            ), patch.object(station, "execute", side_effect=KeyboardInterrupt) as launch:
                result = station.run("analyse", cwd=root, root=root)
                self.assertEqual(result["status"], "interrupted")
                launch.assert_called_once()
            self.assertFalse(cas.active_leases(root)["active"])
            with self.assertRaises(station.StationBlocked):
                station.run("continue", cwd=root, root=root, resume=result["mission"])

    def test_renewal_preserves_lease_and_rejects_expired_or_foreign_pid(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            actor = "engine:ollama"
            resource = cas.LOCAL_INFERENCE_RESOURCE
            expired = cas.acquire_lease(root, actor=actor, resource_id=resource,
                                        ttl_seconds=1, now=time.time() - 3)
            with self.assertRaises(cas.LeaseConflict):
                cas.renew_lease(root, expired["lease_id"], actor=actor)
            foreign = cas.acquire_lease(root, actor=actor, resource_id=resource, pid=os.getpid() + 1)
            with self.assertRaises(cas.LeaseConflict):
                cas.renew_lease(root, foreign["lease_id"], actor=actor)
            cas.release_lease(root, foreign["lease_id"], actor=actor)
            owned = cas.acquire_lease(root, actor=actor, resource_id=resource, ttl_seconds=10)
            lease = cas.renew_lease(root, owned["lease_id"], actor=actor)
            self.assertEqual(lease["lease_id"], owned["lease_id"])
            self.assertGreater(lease["expires_at"], owned["expires_at"])
