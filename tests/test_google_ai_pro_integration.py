"""Comprehensive unit, integration, and security recette tests for Google AI Pro integration."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.agents.automation import (
    agent_cli,
    competency_matrix,
    google_ai_pro as gap,
    provider_router as pr,
)


class _FakeLockedKeyring:
    def get_keyring(self):
        class FailKeyring:
            pass
        return FailKeyring()


class _FakeSecretServiceKeyring:
    def __init__(self, initial=None):
        self._data = dict(initial or {})

    def get_keyring(self):
        class SecretServiceKeyring:
            pass
        return SecretServiceKeyring()

    def get_password(self, service, account):
        return self._data.get((service, account))

    def set_password(self, service, account, password):
        self._data[(service, account)] = password


class GoogleAIProIntegrationTests(unittest.TestCase):
    def test_hardware_profiles_gpu_tpu_disabled_by_default_and_503_cooldown(self):
        for name in ("gpu-t4", "gpu-l4", "gpu-a100", "gpu-h100", "gpu-g4", "tpu-v5e1", "tpu-v6e1"):
            self.assertIn(name, gap.COLAB_HARDWARE_PROFILES)
            self.assertFalse(gap.COLAB_HARDWARE_PROFILES[name].enabled)

        sel_gpu = gap.select_colab_hardware(required_vram_gb=16.0, allow_gpu=False)
        self.assertFalse(sel_gpu["ok"])

        sel_cpu = gap.select_colab_hardware(required_ram_gb=10.0)
        self.assertTrue(sel_cpu["ok"])
        self.assertEqual(sel_cpu["selected"]["name"], "cpu-standard")

        sel_hi = gap.select_colab_hardware(required_ram_gb=32.0)
        self.assertTrue(sel_hi["ok"])
        self.assertEqual(sel_hi["selected"]["name"], "cpu-highmem")

        with tempfile.TemporaryDirectory() as td:
            cd = gap.AcceleratorCooldownStore(Path(td) / "cooldown.json")
            cd.record_503("cpu-standard", cooldown_seconds=600, reason="HTTP 503")
            cooling, msg = cd.is_in_cooldown("cpu-standard")
            self.assertTrue(cooling)
            self.assertIn("503", msg)
            sel_after = gap.select_colab_hardware(preferred_profile="cpu-standard", cooldown_store=cd)
            self.assertTrue(sel_after["ok"])
            self.assertEqual(sel_after["selected"]["name"], "cpu-highmem")

    def test_colab_oauth_workaround_scoped_only_to_subprocess(self):
        had_var = "OAUTHLIB_RELAX_TOKEN_SCOPE" in os.environ
        env = gap.colab_subprocess_env({"HOME": "/home/khalid", "OPENAI_API_KEY": "sk-secret123"})
        self.assertEqual(env.get("OAUTHLIB_RELAX_TOKEN_SCOPE"), "1")
        self.assertNotIn("OPENAI_API_KEY", env)
        if not had_var:
            self.assertNotIn("OAUTHLIB_RELAX_TOKEN_SCOPE", os.environ)

    def test_colab_probe_parses_quota_sessions_and_fails_closed_if_keyring_locked(self):
        locked = gap.probe_colab(keyring_check=lambda: (False, "Keyring locked"))
        self.assertFalse(locked["available"])
        self.assertEqual(locked["quota_status"], "KEYRING_LOCKED")

        def fake_runner(cmd, **_kw):
            if "usage" in cmd:
                return subprocess.CompletedProcess(
                    cmd, 0, stdout="Current balance: 181.82 compute units\nUsage rate: 0.08/hr\nActive assignments: 1\n", stderr=""
                )
            return subprocess.CompletedProcess(
                cmd, 0, stdout="[?] m-s-euw4b6-asawxp45g726 | Hardware: CPU | Shape: Standard | Variant: DEFAULT\n", stderr=""
            )

        with patch.object(gap, "resolve_colab_cli", return_value="/home/khalid/.local/bin/colab"):
            res = gap.probe_colab(runner=fake_runner, keyring_check=lambda: (True, "SecretService.Keyring"))
        self.assertTrue(res["available"])
        self.assertEqual(res["compute_units_balance"], 181.82)
        self.assertEqual(len(res["active_sessions"]), 1)
        self.assertEqual(res["active_sessions"][0]["owned_by_tel99"], "False")
        self.assertFalse(res["google_colab_ai_headless"])

    def test_colab_adapter_blocks_secrets_handles_503_and_never_stops_foreign_sessions(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            script = td_path / "job.py"
            script.write_text("print('ok')\n", encoding="utf-8")
            bad_script = td_path / "bad.py"
            bad_script.write_text("API_KEY = 'sk-secret1234567890abcdef'\n", encoding="utf-8")

            tracker = gap.ColabSessionTracker(td_path / "owned.json")
            cd = gap.AcceleratorCooldownStore(td_path / "cd.json")
            calls = []

            def fake_runner_ok(cmd, **_kw):
                calls.append(cmd)
                if "download" in cmd:
                    Path(cmd[-1]).write_text('{"status": "ok"}', encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout="OK", stderr="")

            with patch.object(gap, "resolve_colab_cli", return_value="/home/khalid/.local/bin/colab"):
                adapter = gap.ColabAdapter(
                    confidential=False, tracker=tracker, cooldown_store=cd,
                    runner=fake_runner_ok, log_path=td_path / "runs.jsonl",
                )
                with self.assertRaises(PermissionError):
                    adapter.run_python_mission(script_path=bad_script)

                out = adapter.run_python_mission(script_path=script, output_local_path=td_path / "out.json")
                self.assertTrue(out["ok"])
                self.assertEqual(tracker.active_owned_sessions(), [])
                self.assertTrue((td_path / "runs.jsonl").is_file())

            # Foreign session ID must be refused by tracker
            with self.assertRaises(ValueError):
                tracker.register("m-s-euw4b6-asawxp45g726", hardware_profile="cpu-standard")

            # Interruption reconciliation stops ONLY owned sessions
            tracker.register("tel99-mission-orphaned-1", hardware_profile="cpu-standard")
            stop_cmds = []

            def fake_stop_runner(cmd, **_kw):
                stop_cmds.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="Stopped", stderr="")

            with patch.object(gap, "resolve_colab_cli", return_value="/home/khalid/.local/bin/colab"):
                rec = gap.reconcile_colab_sessions(tracker=tracker, runner=fake_stop_runner)
            self.assertEqual(rec["reconciled"], ["tel99-mission-orphaned-1"])
            self.assertEqual(tracker.active_owned_sessions(), [])
            self.assertTrue(all("m-s-euw4b6-asawxp45g726" not in c for c in stop_cmds))

            # 503 triggers cooldown without retry loop
            def fake_503_runner(cmd, **_kw):
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="503 Service Unavailable")

            with patch.object(gap, "resolve_colab_cli", return_value="/home/khalid/.local/bin/colab"):
                adapter_503 = gap.ColabAdapter(
                    confidential=False, tracker=tracker, cooldown_store=cd,
                    runner=fake_503_runner, log_path=td_path / "runs.jsonl",
                )
                with self.assertRaises(RuntimeError):
                    adapter_503.run_python_mission(script_path=script)
                self.assertTrue(cd.is_in_cooldown("cpu-standard")[0])

    def test_gemini_keyring_fail_closed_and_simulation_budget_fallback(self):
        locked_store = gap.GeminiKeyringStore(_FakeLockedKeyring())
        with self.assertRaises(gap.GeminiKeyringError):
            locked_store.get_key()
        with self.assertRaises(gap.GeminiKeyringError):
            locked_store.set_key("AIzaTestKey1234567890123456")

        probe_locked = gap.probe_gemini_api(keyring_store=locked_store)
        self.assertFalse(probe_locked["available"])
        self.assertEqual(probe_locked["quota_status"], "KEYRING_LOCKED")

        ok_store = gap.GeminiKeyringStore(_FakeSecretServiceKeyring())
        ok_store.set_key("AIzaTestKey1234567890123456")
        self.assertEqual(ok_store.get_key(), "AIzaTestKey1234567890123456")

        # Paid live API must be refused even when key is present
        with self.assertRaises(PermissionError):
            gap.GeminiAPIAdapter(
                model="google/gemini-3.5-flash-lite",
                confidential=False,
                simulation_mode=False,
                allow_paid_api=False,
                keyring_store=ok_store,
            )

        # Neon cannot be used for ordinary (non-hard) tasks
        with tempfile.TemporaryDirectory() as td:
            ledger = pr.CloudBudgetLedger(
                Path(td) / "budget.json",
                budgets={"gemini_api": {"max_requests_per_day": 10, "max_tokens_per_day": 50_000}},
            )
            neon = gap.GeminiAPIAdapter(
                model="google/gemini-4-neon", confidential=False, simulation_mode=True,
                budget_ledger=ledger, keyring_store=ok_store,
            )
            with self.assertRaises(PermissionError):
                neon.chat("sys", "hello", difficulty="medium")

            # Simulation works for flash-lite, tracks budget, and falls back to Ollama on 503
            flash = gap.GeminiAPIAdapter(
                model="google/gemini-3.5-flash-lite", confidential=False, simulation_mode=True,
                budget_ledger=ledger, keyring_store=ok_store,
                simulated_responder=lambda _s, p: f"SIM:{p}",
            )
            sim_res = flash.chat("sys", "analyze telcoin", difficulty="medium")
            self.assertTrue(sim_res["ok"])
            self.assertTrue(sim_res["simulation"])
            self.assertGreater(sim_res["estimated_cost_eur"], 0.0)

            with patch.object(pr.OllamaAdapter, "complete", return_value="LOCAL_OLLAMA_FALLBACK"):
                fb_res = flash.chat("sys", "analyze telcoin", difficulty="medium", force_error="503")
            self.assertTrue(fb_res["ok"])
            self.assertEqual(fb_res["provider"], "ollama")
            self.assertEqual(fb_res["fallback_from"], "gemini_api")

    def test_router_never_selects_paid_gemini_api_and_12_agents_intact(self):
        inv = pr.probe_all_providers(probes={
            "ollama": lambda: {
                "provider": "ollama", "installed": True, "available": True,
                "billing_class": pr.BILLING_LOCAL_FREE, "quota_status": "READY",
                "models": [{
                    "id": "local/ollama-gemma4-e4b", "served_model": "gemma4:e4b-tel99-8k",
                    "provider": "ollama", "quality_prior": 0.70, "latency_tier": "medium",
                    "supports_tools": False, "context_tokens": 8192, "confidential_ok": True,
                }],
            },
            "groq": lambda: {"provider": "groq", "installed": False, "available": False, "billing_class": pr.BILLING_NOT_INSTALLED, "models": []},
            "openrouter": lambda: {"provider": "openrouter", "installed": False, "available": False, "billing_class": pr.BILLING_NOT_INSTALLED, "models": []},
            "codex": lambda: {"provider": "codex", "installed": False, "available": False, "billing_class": pr.BILLING_NOT_INSTALLED, "models": []},
            "agy": lambda: {"provider": "agy", "installed": False, "available": False, "billing_class": pr.BILLING_NOT_INSTALLED, "models": []},
            "colab": lambda: {"provider": "colab", "installed": True, "available": True, "billing_class": pr.BILLING_SUBSCRIPTION_OPT_IN, "models": []},
            "gemini_api": lambda: gap.probe_gemini_api(keyring_store=gap.GeminiKeyringStore(_FakeSecretServiceKeyring())),
        })
        sel = pr.select_executor("code", difficulty="hard", confidential=False, allow_subscription_cli=True, inventory=inv)
        self.assertTrue(sel["ok"])
        self.assertEqual(sel["chosen"]["provider"], "ollama")
        rejected_providers = {r["provider"] for r in sel["rejected"]}
        self.assertIn("gemini_api", rejected_providers)

        team = agent_cli.get_team_overview()
        self.assertEqual(team["total_agents"], 12)

    def test_championship_10_dimensions_never_fabricates_metrics(self):
        comp = competency_matrix.build_hybrid_provider_comparison(
            run_records=[
                {"provider": "ollama", "dimension": "reasoning", "ok": True, "seconds": 1.5, "cost_eur": 0.0},
            ]
        )
        self.assertEqual(len(comp["dimensions"]), 10)
        self.assertFalse(comp["lora_training_triggered"])
        self.assertEqual(comp["matrix"]["ollama"]["reasoning"]["status"], "VERIFIED")
        self.assertEqual(comp["matrix"]["colab"]["reasoning"]["status"], "PENDING")
        self.assertFalse(comp["matrix"]["colab"]["reasoning"]["verified"])
        self.assertIsNone(comp["matrix"]["gemini_api"]["security"]["rate"])


if __name__ == "__main__":
    unittest.main()
