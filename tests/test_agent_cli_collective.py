"""CPU-only regressions for the existing reviewed production path."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from scripts.agents.automation import agent_cli as cli
from scripts.agents.intelligence.memory import COMMON_PROJECT, MemoryStore

GOOD = {"approved": True, "issues": [], "required_fixes": [],
        "reusable_lesson": "Comparer les sources indépendantes avant de conclure sur une preuve."}
BAD = {"approved": False, "issues": ["incomplete"], "required_fixes": ["complete"],
       "reusable_lesson": ""}


class CollectiveProductionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prod = {"ok": True, "agent_name": "tel99-dev", "role": "development",
                     "target_domain": "documentation", "model_used": "qwen4:test",
                     "routing": {}, "response": "A verified candidate deliverable. " * 12,
                     "secret_leak_safe": True, "lesson_refs": ["academy-example"]}

    def _run(self, reviews, *, critic="gemma4:test", correction=None):
        provider = Mock()
        provider.last_metadata = {"done_reason": "stop", "thinking_incomplete": False}
        provider.complete.side_effect = [json.dumps(v) for v in reviews]
        with patch.object(cli, "run_agent_task", side_effect=[self.prod, correction] if correction is not None else [self.prod]), patch.object(
            cli, "_resolve_memory_dir", return_value=self.root
        ), patch.object(cli.mentor_curriculum, "is_code_objective", return_value=False), patch.object(
            cli.provider_router, "has_linux_local_models", return_value=False
        ), patch.object(cli.provider_router, "resolve_local_model_for_role", return_value=(critic, {})), patch.object(
            cli.ollama_native, "OllamaNativeProvider", return_value=provider
        ):
            result = cli.run_reviewed_task(task_text="Prepare a sourced document", memory_dir=self.root)
        return result, provider

    def test_strict_verdict_rejects_string_boolean_and_truncation(self):
        self.assertIsNone(cli._review_verdict(json.dumps({**GOOD, "approved": "true"}), {"done_reason": "stop"}))
        self.assertIsNone(cli._review_verdict(json.dumps(GOOD), {"done_reason": "length"}))
        self.assertTrue(cli._review_approved(cli._review_verdict(json.dumps(GOOD), {"done_reason": "stop"})))

    def test_same_family_cannot_approve_or_write(self):
        result, provider = self._run([], critic="qwen4:other")
        self.assertFalse(result["ok"])
        self.assertEqual(result["blocked_reason"], "independent_family_unavailable")
        provider.complete.assert_not_called()
        self.assertEqual(MemoryStore(self.root).all_entries(COMMON_PROJECT), [])

    def test_approved_work_records_application_and_safe_lesson(self):
        result, provider = self._run([GOOD])
        self.assertTrue(result["ok"])
        self.assertTrue(result["verified_memory_persisted"])
        rows = MemoryStore(self.root).all_entries("tel99-academy", include_common=False)
        self.assertTrue(any("independent-pass" in e.tags for e in rows))
        provider.complete.assert_called_once()

    def test_repair_requires_fresh_approval(self):
        result, provider = self._run([BAD, BAD], correction=dict(self.prod))
        self.assertFalse(result["ok"])
        self.assertFalse(result["verified_memory_persisted"])
        self.assertEqual(provider.complete.call_count, 2)

    def test_repair_can_pass_after_fresh_approval(self):
        result, provider = self._run([BAD, GOOD], correction=dict(self.prod))
        self.assertTrue(result["ok"])
        self.assertEqual(provider.complete.call_count, 2)

    def test_empty_lesson_does_not_invent_verified_memory(self):
        result, _ = self._run([{**GOOD, "reusable_lesson": ""}])
        self.assertTrue(result["ok"])
        self.assertFalse(result["verified_memory_persisted"])

    def test_dry_run_never_executes_review(self):
        with patch.object(cli, "_resolve_memory_dir", return_value=self.root), patch.object(
            cli, "run_agent_task", return_value={"ok": True, "dry_run": True}
        ) as run, patch.object(cli.ollama_native, "OllamaNativeProvider") as provider:
            self.assertTrue(cli.run_reviewed_task(task_text="preview", dry_run=True)["critique_dry_run"])
        self.assertTrue(run.call_args.kwargs["dry_run"])
        provider.assert_not_called()
