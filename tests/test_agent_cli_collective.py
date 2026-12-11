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

    def test_individual_production_returns_without_review_variables(self):
        req = {"agent_name": "tel99-dev", "role": "development",
               "target_domain": "documentation", "task_mode": "deliverable",
               "system_prompt": "Produce a document", "user_prompt": "Document",
               "cross_domain": True, "lessons_count": 1, "lesson_refs": ["academy-example"]}
        provider = Mock()
        provider.complete.return_value = self.prod["response"]
        meta = {"ok": True, "confidence_estimate": {}, "calibration_metrics": {},
                "ptc_verification": None, "trajectory_recorded": True}
        with patch.object(cli, "_resolve_memory_dir", return_value=self.root), patch.object(
            cli, "build_agent_request", return_value=req
        ), patch.object(cli, "_linux_local_enabled", return_value=False), patch.object(
            cli.local_deterministic_tools, "check_cloud_escalation_policy", return_value={"allowed": False, "reason": "local"}
        ), patch.object(cli.ide_coordination, "probe_local_engines", return_value={}), patch.object(
            cli.ollama_native, "get_measured_tok_per_sec", return_value=None
        ), patch.object(cli.ollama_native, "compute_adaptive_budget", return_value={
            "timeout": 60, "max_tokens": 400, "effective_profile": "agent_text",
            "num_ctx": 8192, "num_thread": 4
        }), patch.object(cli.ollama_native, "OllamaNativeProvider", return_value=provider), patch.object(
            cli.metacognition, "resolve_role_prior", return_value=0.75
        ), patch.object(cli.metacognition, "load_calibration_penalty", return_value=0), patch.object(
            cli.metacognition, "estimate_task_confidence", return_value={}
        ), patch.object(cli, "_record_cli_metacognition", return_value=meta):
            result = cli.run_agent_task(task_text="Prepare a sourced document", memory_dir=self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["lesson_refs"], ["academy-example"])

    def test_review_never_approves_only_a_prefix(self):
        self.prod["response"] = "Long document. " * 3000
        with patch.dict("os.environ", {"TEL99_STATION_RTX": "1"}):
            result, provider = self._run([])
        self.assertFalse(result["ok"])
        self.assertEqual(result["blocked_reason"], "review_context_budget_exceeded")
        provider.complete.assert_not_called()

    def test_review_receives_end_of_document(self):
        self.prod["response"] = "Long document. " * 240 + " UNIQUE_FINAL_SECTION"
        with patch.dict("os.environ", {"TEL99_STATION_RTX": "1"}):
            result, provider = self._run([GOOD])
        self.assertTrue(result["ok"])
        self.assertIn("UNIQUE_FINAL_SECTION", provider.complete.call_args.kwargs["prompt"])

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
        from scripts.agents.automation import codex_academy as academy
        self.assertFalse(result["verified_memory_persisted"])
        self.assertTrue(result["academy_candidate_persisted"])
        memory = MemoryStore(self.root)
        rows = memory.all_entries("tel99-academy", include_common=False)
        self.assertTrue(any("independent-pass" in e.tags for e in rows))
        candidate = academy._candidate(memory)
        self.assertEqual(candidate.id, result["academy_candidate_id"])
        self.assertFalse(candidate.verified)
        self.assertIsNone(memory.get(COMMON_PROJECT, candidate.id))
        self.assertNotIn("Prepare a sourced document", candidate.body)
        provider.complete.assert_called_once()

    def test_repeated_review_is_one_candidate(self):
        first, _ = self._run([GOOD])
        second, _ = self._run([GOOD])
        self.assertEqual(first["academy_candidate_id"], second["academy_candidate_id"])
        memory = MemoryStore(self.root)
        rows = memory.all_entries("tel99-academy", include_common=False)
        candidates = [e for e in rows if e.id.startswith("codex-work-cli-")]
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].version, 1)

    def test_failed_review_does_not_create_candidate(self):
        result, _ = self._run([BAD, BAD], correction=dict(self.prod))
        self.assertFalse(result["academy_candidate_persisted"])
        rows = MemoryStore(self.root).all_entries("tel99-academy", include_common=False)
        self.assertFalse(any(e.id.startswith("codex-work-cli-") for e in rows))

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
