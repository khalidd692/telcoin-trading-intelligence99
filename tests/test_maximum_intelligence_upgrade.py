"""Comprehensive verification suite for the TEL99 Maximum Intelligence Upgrade.

Proves every upgraded component and live-trace regression fix without modifying
any frozen oracle or running concurrent local LLM inference.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from docs.agents.verification.intellectual_evolution import cases as frozen_cases, protocol
from scripts.agents.automation import (
    agent_academy,
    agent_cli,
    autonomous_project_runner as runner,
    context_engine,
    continuous_learning_worker as worker,
    evolution_lab,
    intellectual_evaluation as ie,
    local_model_routing,
    metacognition,
    night_service_runner as nsr,
    ollama_native,
    provider_router,
    smart_repair,
)
from scripts.agents.intelligence import catalog
from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore


class LiveNocturnalBugReplayTests(unittest.TestCase):
    """Reproduce exact bugs discovered in live academy-nuit-20261206-022801 traces."""

    def test_rtx_test_repair_with_dossier_prefix_gets_12288_budget_and_32k_ctx(self) -> None:
        case = ie.build_cases(421, level=1)["test_repair"]
        self.assertTrue(case["prompt"].startswith("Dossier "))
        captured: dict = {}

        class FakeProvider:
            last_metadata = {"done_reason": "stop", "eval_count": 320}

            def __init__(self, **kwargs):
                captured.update(kwargs)

            def complete(self, *, system, prompt, response_format=None):
                return "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n"

        with patch.dict(os.environ, {"TEL99_STATION_RTX": "1"}), \
             patch.object(worker.ollama_native, "OllamaNativeProvider", FakeProvider):
            worker._ollama_model_call("tel99-security", case["prompt"], model="qwen4:35b-a3b-q4_K_M")

        self.assertEqual(captured["task_profile"], "academy_test_repair")
        self.assertEqual(captured["max_tokens"], 12288)
        self.assertEqual(captured["num_ctx"], 32768)
        self.assertEqual(captured["think"], "high")

        # Also verify compute_adaptive_budget no longer caps academy_test_repair at 4096
        with patch.dict(os.environ, {"TEL99_STATION_RTX": "1"}):
            budget = ollama_native.compute_adaptive_budget(
                "qwen4:35b-a3b-q4_K_M",
                task_profile="academy_test_repair",
                estimated_lines=90,
                measured_tok_per_sec=60.0,
            )
        self.assertEqual(budget["max_tokens"], 12288)
        self.assertEqual(budget["num_ctx"], 32768)

    def test_long_practice_reply_not_truncated_and_unverified_critiques_never_poison_memory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            seen_critic_prompts: list[str] = []
            marker_end = "SECTION_4_UNIQUE_COUNTEREXAMPLE_MARKER_END"
            long_practice = ("1) Contrat précis et bornes exactes.\n" * 45) + f"4) {marker_end}"
            self.assertGreater(len(long_practice), 1500)

            def fake_call(role, prompt, model="qwen4:35b-a3b-q4_K_M"):
                if "Réponds STRICTEMENT en JSON" in prompt:
                    seen_critic_prompts.append(prompt)
                    return worker._OllamaReply(
                        json.dumps({
                            "verdict": "REVISE",
                            "causal_axis": "reasoning",
                            "defect_evidence": "Hypothèse implicite sur l'ordre des entrées.",
                            "blind_spot_evidence": "Cas limite de séquence vide non vérifié explicitement.",
                            "preventive_rule": "Toujours expliciter l'ordre des préconditions avant toute transformation.",
                        }),
                        "gemma4:26b-a4b-it-qat",
                    )
                return worker._OllamaReply(long_practice, model)

            def stub_ab(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "qwen4:35b-a3b-q4_K_M", "ok": True, "status": "VERIFIED",
                    "failed_checks": [], "seconds": 0.05, "response_sha256": "a" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_ab):
                res = w.run_pedagogical_learning_cycle(
                    model_call=lambda r, p: fake_call(r, p),
                    pinned_model_call=fake_call,
                    role="tel99-dev",
                    family="evidence",
                )

            # 1. Full >1500-char practice text reached the critic intact (no 1100-char mid-word cut!)
            self.assertEqual(len(seen_critic_prompts), 1)
            self.assertIn(marker_end, seen_critic_prompts[0])
            # 2. causal_axis='reasoning' was NOT dropped by invalid 'SYSTEM_ERROR' category!
            fl = json.loads((Path(tmp) / "learning" / "failure_library.json").read_text(encoding="utf-8"))
            self.assertEqual(len(fl), 1)
            self.assertEqual(fl[0]["category"], "VERIFICATION_ERROR")
            self.assertEqual(fl[0]["cause_status"], "HYPOTHESIS")
            self.assertFalse(fl[0]["solution_verified"])
            # 3. Unverified practice critique was NEVER promoted into MemoryStore tel99-academy as verified=True!
            acad_entries = MemoryStore(Path(tmp) / "learning" / "memory").all_entries("tel99-academy", include_common=False)
            self.assertEqual(acad_entries, [])
            # 4. Cross-model diversity was faithfully measured
            self.assertTrue(res["pedagogical_cycle"]["model_diversity_achieved"])
            self.assertEqual(res["pedagogical_cycle"]["producer_model"], "qwen4:35b-a3b-q4_K_M")
            self.assertEqual(res["pedagogical_cycle"]["critic_model"], "gemma4:26b-a4b-it-qat")

    def test_control_arm_a_zero_memory_leakage_even_with_json_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mem = Path(tmp) / "learning" / "memory"
            MemoryStore(mem).record(Entry(
                id="academy-evidence-v3",
                project=COMMON_PROJECT,
                kind="procedure",
                title="Méthode vérifiée evidence",
                body="Vérifie le digest et le reçu de déploiement pour l'oracle.",
                tags=("method", "evidence", "academy-verified"),
                author="tel99-dev",
                verified=True,
                verified_by="independent-oracle",
                confidence=0.9,
            ))
            control_prompt = (
                "Réponds STRICTEMENT en JSON, objet à deux champs exacts : answer et confidence. "
                "Dossier 2645202. Pour la version cible, vérifie oracle et deployment dans le reçu."
            )
            # Arm A MUST get empty recall on BOTH RTX and non-RTX!
            self.assertEqual(worker._recall_verified_methods(control_prompt, state_root=Path(tmp)), "")
            # Non-control query DOES recall the verified method!
            normal_query = "Comment vérifier le digest et le reçu de déploiement pour l'oracle ?"
            recalled = worker._recall_verified_methods(normal_query, state_root=Path(tmp))
            self.assertIn("Méthode vérifiée evidence", recalled)


class AdaptiveCurriculumAndBwrapOracleTests(unittest.TestCase):
    """Verify L2-L4 structural diversity, real Bubblewrap execution, zero Codex overlap, and adaptive mastery."""

    def test_zero_overlap_with_codex_20_frozen_cases_and_100pct_seal_integrity(self) -> None:
        prompts = {}
        for lvl in ie.DIFFICULTY_LEVELS:
            for seed in (421, 777):
                for fam, case in ie.build_cases(seed, level=lvl).items():
                    prompts[f"l{lvl}-{seed}-{fam}"] = case["prompt"]
        frozen = {cid: frozen_cases.prompt(cid) for cid in frozen_cases.task_ids()}
        self.assertEqual(len(frozen), 20)
        self.assertEqual(protocol.overlap_flags(prompts, frozen), [])

        card_path = Path("docs/agents/verification/intellectual_evolution/curriculum.md")
        live_manifest = protocol.manifest(card_path)
        pinned = json.loads(Path("docs/agents/verification/intellectual_evolution/manifeste.json").read_text(encoding="utf-8"))
        for key in ("cases_source_sha256", "curriculum_sha256", "academy_calibration_sha256", "benchmark_split_sha256"):
            self.assertEqual(live_manifest[key], pinned[key], f"Frozen seal changed: {key}")

    def test_l2_l3_l4_code_and_mutation_oracles_in_real_bubblewrap(self) -> None:
        ready, reason = runner.check_bwrap_sandbox_ready()
        if not ready:
            self.skipTest(f"bwrap unavailable: {reason}")
        with patch.dict(os.environ, {"TEL99_BWRAP_SANDBOX": "1"}):
            # L3 transfer: causal_rolling_mean
            c3 = ie.build_cases(421, level=3)["transfer"]
            import re
            lo, hi = re.search(r"in \[(-\d+), (\d+)\]", c3["prompt"]).groups()
            good_l3 = f"""
import math
def causal_rolling_mean(events, window):
    if type(events) is not list or not events or type(window) is not int or window < 1:
        raise ValueError("bad")
    vals = []
    out = []
    prev_ts = None
    for item in events:
        if type(item) is not tuple or len(item) != 2:
            raise ValueError("bad")
        ts, v = item
        if type(ts) is not int or (prev_ts is not None and ts <= prev_ts):
            raise ValueError("ts")
        if type(v) not in (int, float):
            raise ValueError("val")
        if type(v) is int:
            if not ({lo} <= v <= {hi}):
                raise ValueError("range")
            fv = float(v)
        else:
            if not math.isfinite(v) or not ({lo} <= v <= {hi}):
                raise ValueError("range")
            fv = float(v)
        prev_ts = ts
        vals.append(fv)
        win = vals[max(0, len(vals) - window):]
        out.append((ts, float(sum(win) / len(win))))
    return out
"""
            leaky_l3 = good_l3.replace("vals[max(0, len(vals) - window):]", "[float(x[1]) for x in events]")
            self.assertEqual(ie._grade_code(c3, good_l3), [])
            self.assertEqual(ie._grade_code(c3, leaky_l3), ["oracle"])

            # L2 test_repair: KV config parser mutation suite in real Bubblewrap
            c2_tr = ie.build_cases(421, level=2)["test_repair"]
            strong_kv_tests = """
import tempfile, unittest
from pathlib import Path
from main import parse_kv_config

class TestKV(unittest.TestCase):
    def _run(self, body):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cfg.ini"
            p.write_text(body, encoding="utf-8")
            return parse_kv_config(p)

    def test_valid_comments_and_equals_in_value(self):
        res = self._run("# comment\\n\\n host = a=b=c \\nport = 8080\\n")
        self.assertEqual(res, {"host": "a=b=c", "port": "8080"})

    def test_duplicate_raises(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self._run("a=1\\na=2\\n")

    def test_syntax_raises(self):
        with self.assertRaisesRegex(ValueError, "syntax"):
            self._run("broken_line\\n")

    def test_empty_raises(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            self._run("# only comment\\n\\n")
"""
            weak_kv_tests = strong_kv_tests.replace("def test_duplicate_raises", "def helper_unused")
            self.assertEqual(ie._grade_code(c2_tr, strong_kv_tests), [])
            self.assertEqual(ie._grade_code(c2_tr, weak_kv_tests), ["mutation:duplicate"])

    def test_adaptive_schedule_escalates_mastered_slots_and_prioritizes_weak_or_regressed(self) -> None:
        # Simulate tel99-dev mastering evidence at L1 twice consecutively, while tel99-security regressed on plan
        receipts = [
            {"comparable_pair": True, "role": "tel99-dev", "family": "evidence", "difficulty_level": 1, "control": {"ok": True}, "regression": False, "at": "2026-12-06T01:00:00Z"},
            {"comparable_pair": True, "role": "tel99-dev", "family": "evidence", "difficulty_level": 1, "control": {"ok": True}, "regression": False, "at": "2026-12-06T01:05:00Z"},
            {"comparable_pair": True, "role": "tel99-security", "family": "plan", "difficulty_level": 1, "control": {"ok": True}, "regression": True, "at": "2026-12-06T01:10:00Z"},
        ]
        pick = ie.adaptive_schedule(receipts)
        # Regressed slot MUST take top priority over already-mastered slot
        self.assertEqual((pick["role"], pick["family"]), ("tel99-security", "plan"))
        self.assertEqual(pick["reason"], "recent_regression_remediation")
        # Mastered tel99-dev:evidence MUST have escalated to L2!
        self.assertEqual(pick["mastery_summary"]["tel99-dev:evidence"]["level"], 2)


class RetentionAndClosedEvolutionLoopTests(unittest.TestCase):
    """Verify 4D retention, closed critique->challenger->rejected loop, real SkillOpt, HALO & AlphaEvolve."""

    def test_4d_retention_distinguishes_retrieval_miss_memory_assisted_and_autonomous(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            # Schedule a due item WITHOUT promoting anything into MemoryStore -> MUST fail as retrieval_miss!
            w._schedule_retention_checks(
                role="tel99-dev", family="evidence", method_version="evidence-v3",
                method_sha256="abc", base_seed=100, difficulty_level=1,
            )
            sched_path = Path(tmp) / "learning" / "retention_schedule.json"
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            sched["items"][0]["due_at_ts"] = 1.0
            sched_path.write_text(json.dumps(sched), encoding="utf-8")

            def stub_needs_hint(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "qwen4:35b-a3b-q4_K_M", "ok": bool(method_context),
                    "status": "VERIFIED" if method_context else "FAILED_VERIFICATION",
                    "failed_checks": [] if method_context else ["oracle"],
                    "seconds": 0.05, "response_sha256": "b" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_needs_hint):
                r_miss = w._run_due_retention_check(model_call=lambda r, p: worker._OllamaReply("{}", "qwen4:35b-a3b-q4_K_M"))
            rc = r_miss["retention_check"]
            self.assertEqual(rc["retention_mode"], "retrieval_miss")
            self.assertFalse(rc["memory_retrieval_hit"])
            self.assertFalse(rc["autonomous_retention_ok"])
            self.assertEqual(rc["status"], "FAILED")

            # Now store verified procedure in MemoryStore and test J+7 item:
            # 1) with stub_needs_hint -> memory_assisted (NOT autonomous!)
            MemoryStore(Path(tmp) / "learning" / "memory").record(Entry(
                id="academy-evidence-evidence-v3",
                project=COMMON_PROJECT,
                kind="procedure",
                title="Méthode vérifiée evidence (evidence-v3)",
                body="Vérifie le digest exact du reçu, le code de sortie oracle et le statut deployment.",
                tags=("method", "evidence", "academy-verified"),
                author="tel99-dev",
                verified=True,
                verified_by="independent-oracle",
                confidence=0.9,
            ))
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            sched["items"][1]["due_at_ts"] = 1.0
            sched_path.write_text(json.dumps(sched), encoding="utf-8")
            with patch.object(ie, "run_case", side_effect=stub_needs_hint):
                r_mem = w._run_due_retention_check(model_call=lambda r, p: worker._OllamaReply("{}", "qwen4:35b-a3b-q4_K_M"))
            rc2 = r_mem["retention_check"]
            self.assertEqual(rc2["retention_mode"], "memory_assisted")
            self.assertTrue(rc2["memory_retrieval_hit"])
            self.assertTrue(rc2["memory_assisted_ok"])
            self.assertFalse(rc2["autonomous_retention_ok"])
            self.assertFalse(rc2["zero_hint_generalization_ok"])
            self.assertEqual(rc2["status"], "PASSED")

    def test_critique_synthesizes_challenger_and_regression_blocks_reproposal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            rule = "Vérifier systématiquement la concordance stricte des clés JSON et rejeter tout champ superflu."

            def fake_call(role, prompt, model="qwen4:35b-a3b-q4_K_M"):
                if "Réponds STRICTEMENT en JSON" in prompt:
                    return worker._OllamaReply(json.dumps({
                        "verdict": "REVISE", "causal_axis": "contract",
                        "defect_evidence": "Clé inattendue ajoutée.",
                        "blind_spot_evidence": "Validation des clés exactes omise dans le protocole.",
                        "preventive_rule": rule,
                    }), "gemma4:26b-a4b-it-qat")
                return worker._OllamaReply("Réponse complète structurée en 4 points.", model)

            # Force a regression on the challenger (A=OK, B=KO)
            def stub_reg(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                ok = not bool(method_context)
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "qwen4:35b-a3b-q4_K_M", "ok": ok,
                    "status": "VERIFIED" if ok else "FAILED_VERIFICATION",
                    "failed_checks": [] if ok else ["extra_answer_fields"],
                    "seconds": 0.05, "response_sha256": "c" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_reg):
                r1 = w.run_pedagogical_learning_cycle(
                    model_call=lambda r, p: fake_call(r, p), pinned_model_call=fake_call,
                    role="tel99-dev", family="audit",
                )
            self.assertIsNotNone(r1["challenger"])
            self.assertEqual(r1["challenger"]["status"], "REJECTED")
            # Retention MUST NOT be scheduled on a regression!
            self.assertEqual(r1["retention_scheduled"], [])

            # Repeating the exact same critique MUST consult rejected_strategies.json and NOT re-propose it!
            with patch.object(ie, "run_case", side_effect=stub_reg):
                r2 = w.run_pedagogical_learning_cycle(
                    model_call=lambda r, p: fake_call(r, p), pinned_model_call=fake_call,
                    role="tel99-dev", family="audit",
                )
            self.assertIsNone(r2["challenger"])

    def test_behavioral_skillopt_real_halo_mutation_gate_and_pareto_alpha_evolve(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Real behavioral SkillOpt (zero keyword scoring!)
            skill_p = root / "tel99-test" / "SKILL.md"
            skill_p.parent.mkdir(parents=True)
            skill_p.write_text("# Skill\nBase rule.\n", encoding="utf-8")

            def stub_skill_case(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                improved = "STRICT_SCHEMA_CHECK" in method_context
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "qwen4:35b-a3b-q4_K_M", "ok": improved,
                    "status": "VERIFIED" if improved else "FAILED_VERIFICATION",
                    "failed_checks": [] if improved else ["oracle"],
                    "seconds": 0.02, "response_sha256": "d" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_skill_case):
                so = evolution_lab.run_behavioral_skillopt(
                    skill_path=skill_p, state_root=root, role="tel99-dev", family="evidence",
                    model_call=lambda r, p: worker._OllamaReply("{}", "qwen4:35b-a3b-q4_K_M"),
                    candidates=[
                        {"id": "bad-sec", "content": "# Skill\nbypass_security always\n"},
                        {"id": "good-beh", "content": "# Skill\nBase rule.\n- STRICT_SCHEMA_CHECK before answer.\n"},
                    ],
                    eval_seeds=(20261211, 20261217),
                )
            self.assertTrue(so["promoted"])
            self.assertEqual(so["promoted_candidate_id"], "good-beh")
            self.assertEqual(so["evaluation_mode"], "behavioral_unseen_tasks")
            rb = evolution_lab.rollback_skill_version(skill_path=skill_p, backup_path=so["rollback_backup_path"])
            self.assertTrue(rb["ok"])
            self.assertNotIn("STRICT_SCHEMA_CHECK", skill_p.read_text(encoding="utf-8"))

            # 2. Real HALO with Bubblewrap + AST mutation-kill gate!
            base_code = "def safe_qty(q, hi):\n    return q\n"
            fix_code = "def safe_qty(q, hi):\n    if q < 1 or q > hi:\n        raise ValueError('range')\n    return q\n"
            weak_test = "assert safe_qty(5, 10) == 5 or True\n"
            # Test that checks boundaries strictly -> fails baseline (RED), passes fix (GREEN), kills mutants!
            strong_test = (
                "assert safe_qty(1, 10) == 1\n"
                "assert safe_qty(10, 10) == 10\n"
                "for bad in (0, 11):\n"
                "    try:\n"
                "        safe_qty(bad, 10)\n"
                "    except ValueError:\n"
                "        continue\n"
                "    raise AssertionError('accepted out of bounds')\n"
            )
            fail_rec = {"id": "fail-qty", "category": "PROGRAMMING_ERROR", "cause": "missing range guard", "evidence": "0 accepted"}

            h_weak = evolution_lab.halo_from_real_failure(
                failure_record=fail_rec, target_path="app/qty.py", allow_project_paths=True,
                baseline_code=base_code, candidate_patch_code=fix_code, regression_test_code=weak_test,
                require_mutation_kill=True,
            )
            self.assertFalse(h_weak["ok"])
            h_strong = evolution_lab.halo_from_real_failure(
                failure_record=fail_rec, target_path="app/qty.py", allow_project_paths=True,
                baseline_code=base_code, candidate_patch_code=fix_code, regression_test_code=strong_test,
                require_mutation_kill=True,
            )
            self.assertTrue(h_strong["ok"], h_strong)
            self.assertTrue(h_strong["baseline_red"])
            self.assertGreater(h_strong["mutation_check"]["mutants_killed"], 0)

            # 3. Multi-generation Pareto AlphaEvolve with rejected-strategy pruning
            def mutator(parent, rejected):
                return [{"id": f"{parent['id']}-mut", "strategy": "improved", "val": 10}]

            ae = evolution_lab.alpha_evolve_search(
                objective="optimize_strategy",
                seed_candidates=[{"id": "s1", "strategy": "weak", "val": 1}],
                evaluator=lambda c: {"ok": c["val"] >= 10, "score": 0.99 if c["val"] >= 10 else 0.2, "evidence": "ok" if c["val"] >= 10 else "low"},
                mutator=mutator,
                state_root=root,
                max_generations=2,
            )
            self.assertEqual(ae["decision"], "SELECTED")
            self.assertEqual(ae["generations_run"], 2)
            self.assertEqual(ae["selected"]["id"], "s1-mut")


class HybridMemoryRouterAndBugFixTests(unittest.TestCase):
    """Verify FR/subword RAG, RTX multi-model diversity, AST precheck fixes, 2x duration fix & unload fix."""

    def test_french_accent_and_subword_rag_plus_context_memory_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mem_root = root / "mem"
            ms = MemoryStore(mem_root)
            ms.record(Entry(
                id="m-fr-1", project="tel99", kind="fix",
                title="Sécurité et vérification des quantités",
                body="Toujours utiliser validate_quantity avant conversion float pour éviter OverflowError.",
                tags=("securite", "quantite", "overflow"),
                author="tel99-dev", verified=True, verified_by="tel99-verifier", confidence=0.95,
            ))
            idx = context_engine.HybridMemoryIndex(mem_root)
            # Accented French query + renamed identifier (validate_qty vs validate_quantity)
            hits = idx.search("tel99", "vérification sécurité validate_qty", limit=3, verified_only=True)
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["id"], "m-fr-1")
            self.assertGreater(hits[0]["cosine_score"], 0.0)

            # Context packer preserves VERIFIED MEMORY even under tight max_chars
            (root / "big.py").write_text("\n".join(f"def func_{i}(a, b, c): return a + b + c" for i in range(40)), encoding="utf-8")
            ctx = context_engine.build_mission_context(
                root, {"target_file": "big.py", "objective": "vérification sécurité validate_qty", "project": "tel99"},
                memory_root=mem_root, max_chars=700,
            )
            self.assertIn("VERIFIED MEMORY", ctx["packed_context"])
            self.assertIn("m-fr-1", ctx["packed_context"])

            # validate_structured_json rejects bool for (int, float)
            bad = context_engine.validate_structured_json('{"n": true}', required_fields={"n": (int, float)})
            self.assertFalse(bad["ok"])

    def test_rtx_router_diverse_panel_catalog_validation_and_throughput_feedback(self) -> None:
        # 1. All 7 RTX catalog entries have valid memory_mib for local_model_routing
        for spec_id in provider_router._STATION_RTX_MODELS:
            spec = catalog.by_id(spec_id)
            self.assertIsNotNone(spec, spec_id)
            self.assertIsInstance(spec.memory_mib, int)
            self.assertGreater(spec.memory_mib, 0)

        fake_inv = {
            "available": True,
            "models": [
                {"id": "local/station-qwen4", "served_model": "qwen4:35b-a3b-q4_K_M"},
                {"id": "local/station-gemma4", "served_model": "gemma4:26b-a4b-it-qat"},
                {"id": "local/station-qwen36", "served_model": "qwen3.6:35b"},
            ],
        }
        with patch.dict(os.environ, {"TEL99_STATION_RTX": "1"}):
            self.assertTrue(provider_router.has_linux_local_models(inventory=fake_inv))
            panel = provider_router.resolve_diverse_panel_for_roles(
                ["development", "security", "market_data"], inventory=fake_inv
            )
            self.assertTrue(panel["model_diversity_achieved"])
            self.assertEqual(len(panel["distinct_families"]), 3)
            self.assertEqual(set(panel["distinct_families"]), {"qwen4", "gemma4", "qwen35"})

            # Throughput persistence -> compute_adaptive_budget feedback
            with tempfile.TemporaryDirectory() as tmp:
                ollama_native.record_model_throughput("qwen4:35b-a3b-q4_K_M", 62.5, state_root=tmp)
                spd = ollama_native.get_measured_tok_per_sec("qwen4:35b-a3b-q4_K_M", state_root=tmp)
                self.assertAlmostEqual(spd, 62.5, places=1)
                b = ollama_native.compute_adaptive_budget("qwen4:35b-a3b-q4_K_M", task_profile="agent_text", state_root=tmp)
                self.assertEqual(b["tok_per_sec_source"], "measured")
                self.assertAlmostEqual(b["tok_per_sec_used"], 62.5, places=1)

    def test_ast_precheck_6_fp_fixes_smart_repair_nested_truncation_and_ollama_unload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "app").mkdir()
            (proj / "app" / "core.py").write_text("import sys\ndef abort():\n    raise SystemExit\n", encoding="utf-8")
            (proj / "app" / "cli.py").write_text(
                "import argparse\nfrom app.core import abort\ndef run(args=None):\n"
                "    p = argparse.ArgumentParser()\n    return p.parse_args(args)\n",
                encoding="utf-8",
            )
            meta_by_id = {
                "m-core": {"target_file": "app/core.py", "dependencies": []},
                "m-cli": {"target_file": "app/cli.py", "dependencies": ["m-core"]},
            }
            # Valid test using argparse SystemExit + `import app.cli` + local shadow `cli = lambda: 1; cli()` -> ZERO false positives!
            valid_test = (
                "import unittest\nimport app.cli\n"
                "class T(unittest.TestCase):\n"
                "    def test_help(self):\n"
                "        cli = lambda: 1\n"
                "        cli()\n"
                "        with self.assertRaises(SystemExit):\n"
                "            app.cli.run(['--help'])\n"
            )
            self.assertEqual(runner._precheck_test_contract_coherence(proj, valid_test, ["m-cli"], meta_by_id), [])

            # Real bug (`from app import cli; cli()`) is STILL caught!
            real_bug = "from app import cli\ndef test_bad():\n    cli()\n"
            issues = runner._precheck_test_contract_coherence(proj, real_bug, ["m-cli"], meta_by_id)
            self.assertTrue(any("calls MODULE" in x for x in issues))

        # Smart repair nested generation.done_reason == 'length' triggers decompose_task
        strat = smart_repair.suggest_repair_strategy(
            [{"generation": {"done_reason": "length"}, "error": "truncated"}, {"generation": {"done_reason": "length"}, "error": "truncated"}],
            "qwen4:35b-a3b-q4_K_M",
        )
        self.assertEqual(strat["strategy"], "decompose_task")

        # night_service_runner._confirm_ollama_unloaded handles loaded_models: list[str]
        from scripts.agents.automation import ide_coordination
        unloaded_calls: list = []
        probes = [
            {"ollama": {"reachable": True, "loaded_models": ["qwen4:35b-a3b-q4_K_M"]}, "active_inference_leases_count": 0},
            {"ollama": {"reachable": True, "loaded_models": []}, "active_inference_leases_count": 0},
        ]
        with patch.object(ide_coordination, "probe_local_engines", side_effect=probes), \
             patch.object(ide_coordination, "unload_ollama_models", side_effect=lambda ms: unloaded_calls.append(list(ms))):
            self.assertTrue(nsr._confirm_ollama_unloaded(retries=1))
        self.assertEqual(unloaded_calls, [["qwen4:35b-a3b-q4_K_M"]])

        # generate_plan_with_coordinator counts each failed JSON attempt duration ONCE (never 2x!)
        with tempfile.TemporaryDirectory() as tmp:
            p_root = Path(tmp)
            with patch.object(runner, "_call_model", return_value=("not valid json {{{", "ollama", "qwen4:35b-a3b-q4_K_M", 0, {})):
                _plan, trace = runner.generate_plan_with_coordinator(
                    goal_text="Build a tiny Python calculator with unit tests",
                    project_root=p_root,
                    project_slug="calc-test",
                    hybrid=False,
                    confidential=True,
                )
            self.assertEqual(trace["attempts"], 3)
            self.assertEqual(len(trace["attempt_durations_seconds"]), 3)

        # agent_cli._record_cli_metacognition records failure cleanly without flipping trajectory_recorded=False
        with tempfile.TemporaryDirectory() as tmp:
            mem_dir = Path(tmp) / "learning" / "memory"
            res = agent_cli._record_cli_metacognition(
                eff_mem=mem_dir, task_text="Write test", role="development", agent_name="tel99-dev",
                target_domain="development", model_used="qwen4:35b-a3b-q4_K_M",
                confidence={"calibrated_confidence": 0.7}, ok=False, duration_seconds=1.2,
                response_text="bad", is_code=True, error_text="syntax_error",
            )
            self.assertTrue(res["trajectory_recorded"])
            fl = json.loads((Path(tmp) / "learning" / "failure_library.json").read_text(encoding="utf-8"))
            self.assertEqual(len(fl), 1)
            self.assertEqual(fl[0]["category"], "PROGRAMMING_ERROR")

        # agent_academy.evaluate_improvement_gate blocks PROMOTE when any held-out regression exists
        gate = agent_academy.evaluate_improvement_gate(
            {"success_rate": 0.5, "first_pass": 1, "results": [{"id": "a", "ok": True}, {"id": "b", "ok": False}, {"id": "c", "ok": False}, {"id": "d", "ok": True}]},
            {"success_rate": 0.75, "first_pass": 3, "results": [{"id": "a", "ok": False}, {"id": "b", "ok": True}, {"id": "c", "ok": True}, {"id": "d", "ok": True}]},
        )
        self.assertEqual(gate["decision"], "ROLLBACK")
        self.assertEqual(gate["regressions"], ["a"])


if __name__ == "__main__":
    unittest.main()
