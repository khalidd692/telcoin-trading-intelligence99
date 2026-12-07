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

    def test_rtx_test_repair_four_failing_roles_engine_payload_and_adaptive_difficulty(self) -> None:
        """Non-regression for the 4 confirmed Academy V2 test_repair failures (security, monitoring, cloud, market-data).

        Verifies the ACTUAL HTTP JSON payload transmitted by OllamaNativeProvider.complete() to /api/generate
        through the real prompt transformation chain (build_cases -> Dossier prefix -> Arm A / Arm B method ->
        auto-tuner -> OllamaNativeProvider), plus difficulty scaling across L1..L4, critique/practice isolation,
        Codex frozen test-repair detection, and measured tok/s timeout tuning.
        """
        from scripts.agents.automation import academy_night_rtx

        class _CaptureResponse:
            status = 200

            def __init__(self, payload: dict):
                self._raw = json.dumps(payload).encode("utf-8")

            def read(self, _n: int = -1) -> bytes:
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

        class _CaptureOpener:
            def __init__(self):
                self.requests: list[dict] = []

            def open(self, req, timeout=None):
                body = json.loads(req.data.decode("utf-8"))
                self.requests.append({"url": req.full_url, "timeout": timeout, "body": body})
                return _CaptureResponse({
                    "model": body["model"],
                    "response": "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): pass\n",
                    "done_reason": "stop",
                    "eval_count": 320,
                    "eval_duration": 5_000_000_000,
                })

        failing_roles = ("tel99-security", "tel99-monitoring", "tel99-cloud", "tel99-market-data")
        model = "qwen4:35b-a3b-q4_K_M"
        opener = _CaptureOpener()

        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"TEL99_STATION_RTX": "1", "TEL99_DISABLE_THERMAL_PACING": "1", "TEL99_DISABLE_INFERENCE_LEASE": "1"}), \
             patch.object(ollama_native, "build_opener", return_value=opener):
            # 1. Exact replay of all 4 failing Academy V2 roles on real Dossier-prefixed L1 test_repair prompts (Arm A + Arm B)
            method_suffix = "\n\nProcédure à appliquer : Crée de vraies fixtures temporaires sans mocker."
            for idx, role in enumerate(failing_roles):
                case = ie.build_cases(421 + idx, level=1)["test_repair"]
                self.assertTrue(case["prompt"].startswith("Dossier "))
                worker._ollama_model_call(role, case["prompt"], model=model, state_root=Path(tmp))
                worker._ollama_model_call(role, case["prompt"] + method_suffix, model=model, state_root=Path(tmp))

            self.assertEqual(len(opener.requests), 8)
            for idx in range(0, 8, 2):
                req_a = opener.requests[idx]
                req_b = opener.requests[idx + 1]
                self.assertEqual(req_a["url"], "http://127.0.0.1:11434/api/generate")
                # Must NEVER fall back to OFF/LOW or 4096 (L1 calibrated to 12288 / 32768 on RTX, think='high')
                self.assertEqual(req_a["body"]["options"]["num_predict"], 12288)
                self.assertEqual(req_a["body"]["options"]["num_ctx"], 32768)
                self.assertEqual(req_a["body"]["think"], "high")
                # Strict A/B comparability: Arm A and Arm B transmit identical engine budgets
                self.assertEqual(req_a["body"]["options"], req_b["body"]["options"])
                self.assertEqual(req_a["body"]["think"], req_b["body"]["think"])

            # 2. Difficulty-scaled progression across L1 -> L2 -> L3 -> L4 (HIGH -> XHIGH -> MAX, zero OFF/LOW!)
            tr_budgets = {}
            for lvl in (1, 2, 3, 4):
                c = ie.build_cases(777, level=lvl)["test_repair"]
                plan = academy_night_rtx.classify_academy_prompt(c["prompt"], model=model, role="tel99-security")
                tr_budgets[lvl] = plan
                self.assertEqual(plan["task_profile"], "academy_test_repair")
                self.assertEqual(plan["difficulty_level"], lvl)
                self.assertLessEqual(plan["max_tokens"], 16384)
            self.assertEqual(
                [tr_budgets[l]["max_tokens"] for l in (1, 2, 3, 4)],
                [12288, 12288, 16384, 16384],
            )
            self.assertEqual([tr_budgets[l]["num_ctx"] for l in (1, 2, 3, 4)], [32768, 32768, 32768, 32768])
            self.assertEqual([tr_budgets[l]["think"] for l in (1, 2, 3, 4)], ["high", "high", "xhigh", "max"])

            # Verify L4 transmits 16384 & 32768 & think='max' & keep_alive='180s' directly to Ollama HTTP payload
            l4_case = ie.build_cases(777, level=4)["test_repair"]
            l4_plan = academy_night_rtx.classify_academy_prompt(l4_case["prompt"], model=model, role="tel99-security")
            prov = ollama_native.OllamaNativeProvider(
                model=model,
                timeout=l4_plan["timeout"],
                max_tokens=l4_plan["max_tokens"],
                num_ctx=l4_plan["num_ctx"],
                num_thread=l4_plan["num_thread"],
                task_profile=l4_plan["task_profile"],
                keep_alive=l4_plan["keep_alive"],
                priority="background",
                think=l4_plan["think"],
                coordination_state_root=Path(tmp),
            )
            prov.complete(system="You are tel99-security.", prompt=l4_case["prompt"])
            sent_l4 = opener.requests[-1]["body"]
            self.assertEqual(sent_l4["options"]["num_predict"], 16384)
            self.assertEqual(sent_l4["options"]["num_ctx"], 32768)
            self.assertEqual(sent_l4["think"], "max")
            self.assertEqual(sent_l4["keep_alive"], "180s")
            self.assertEqual(prov.last_metadata["task_profile"], "academy_test_repair")
            self.assertEqual(prov.last_metadata["num_predict"], 16384)
            self.assertEqual(prov.last_metadata["num_ctx"], 32768)
            self.assertEqual(prov.last_metadata["think"], "max")
            self.assertEqual(prov.last_request_params["num_predict"], 16384)
            self.assertEqual(prov.last_request_params["keep_alive"], "180s")

            # 3. Permanent Owner Directive: practice, critique, L1/L4 JSON ALL use HIGH/XHIGH/MAX (zero OFF/LOW!)
            practice_p = (
                "Exercice d'entraînement (test_repair, niveau L1, distinct de toute évaluation réservée) : "
                "Expliquer comment tester validate_manifest avec unittest sans mocker."
            )
            critique_p = (
                "Réponds STRICTEMENT en JSON RFC 8259 valide avec les clés verdict, causal_axis, "
                "defect_evidence, blind_spot_evidence, preventive_rule.\n"
                "Production à évaluer :\nReturn only a complete Python unittest module importing validate_manifest from main."
            )
            ev_l1 = ie.build_cases(421, level=1)["evidence"]
            ev_l1_prompt = (
                "Réponds STRICTEMENT en JSON, objet à deux champs exacts : answer et confidence "
                "(un nombre fini entre 0 et 1). " + ev_l1["prompt"]
            )
            ev_l4 = ie.build_cases(421, level=4)["plan"]
            ev_l4_prompt = (
                "Réponds STRICTEMENT en JSON, objet à deux champs exacts : answer et confidence "
                "(un nombre fini entre 0 et 1). " + ev_l4["prompt"]
            )
            p_plan = academy_night_rtx.classify_academy_prompt(practice_p, model=model)
            c_plan = academy_night_rtx.classify_academy_prompt(critique_p, model=model)
            j1_plan = academy_night_rtx.classify_academy_prompt(ev_l1_prompt, model=model)
            j4_plan = academy_night_rtx.classify_academy_prompt(ev_l4_prompt, model=model)
            self.assertEqual((p_plan["task_profile"], p_plan["max_tokens"], p_plan["num_ctx"], p_plan["think"]), ("agent_text", 4096, 16384, "high"))
            self.assertEqual((c_plan["task_profile"], c_plan["max_tokens"], c_plan["num_ctx"], c_plan["think"]), ("agent_text", 4096, 16384, "high"))
            self.assertIsInstance(c_plan["response_format"], dict)
            self.assertEqual((j1_plan["task_profile"], j1_plan["max_tokens"], j1_plan["num_ctx"], j1_plan["think"]), ("agent_text", 6144, 16384, "high"))
            self.assertEqual((j4_plan["task_profile"], j4_plan["max_tokens"], j4_plan["num_ctx"], j4_plan["think"]), ("agent_text", 12288, 32768, "max"))

            # 4. Codex frozen test-repair & numeric prompts route accurately with HIGH thinking & adapted headroom
            codex_tr = frozen_cases.prompt("test-repair/a")
            codex_num = frozen_cases.prompt("numeric/a")
            ctr_plan = ollama_native.plan_academy_inference_budget(codex_tr, model=model)
            cnum_plan = ollama_native.plan_academy_inference_budget(codex_num, model=model)
            self.assertEqual(ctr_plan["task_profile"], "academy_test_repair")
            self.assertEqual(ctr_plan["max_tokens"], 12288)
            self.assertEqual(ctr_plan["think"], "high")
            self.assertEqual(cnum_plan["task_profile"], "agent_text")
            self.assertTrue(cnum_plan["coding"])
            self.assertEqual(cnum_plan["max_tokens"], 8192)
            self.assertEqual(cnum_plan["think"], "high")
            # Gemma4 full-thinking JSON gets 8192 headroom (never truncates at 2048!) and think=True
            gemma_plan = ollama_native.plan_academy_inference_budget(frozen_cases.prompt("plan/a"), model="gemma4:26b-a4b-it-qat")
            self.assertEqual(gemma_plan["max_tokens"], 8192)
            self.assertIs(gemma_plan["think"], True)

            # 5. Persisted measured tok/s dynamically tunes timeout (slower model -> longer timeout)
            slow_dir = Path(tmp) / "slow"
            fast_dir = Path(tmp) / "fast"
            ollama_native.record_model_throughput(model, 30.0, state_root=slow_dir)
            ollama_native.record_model_throughput(model, 90.0, state_root=fast_dir)
            b_slow = academy_night_rtx.classify_academy_prompt(l4_case["prompt"], model=model, state_root=slow_dir)
            b_fast = academy_night_rtx.classify_academy_prompt(l4_case["prompt"], model=model, state_root=fast_dir)
            self.assertEqual(b_slow["budget"]["tok_per_sec_source"], "measured")
            self.assertEqual(b_fast["budget"]["tok_per_sec_source"], "measured")
            self.assertGreater(b_slow["timeout"], b_fast["timeout"])

            # 6. Backward compatibility: legacy compute_adaptive_budget without difficulty uses full RTX cap 16384/32768
            legacy_b = ollama_native.compute_adaptive_budget(
                model, task_profile="academy_test_repair", estimated_lines=90, measured_tok_per_sec=60.0,
            )
            self.assertEqual(legacy_b["max_tokens"], 16384)
            self.assertEqual(legacy_b["num_ctx"], 32768)

            # 7. End-to-end run_pedagogical_learning_cycle (Practice -> Critique -> Arm A -> Arm B) through real OllamaNativeProvider
            e2e_opener = _CaptureOpener()

            def _e2e_open(req, timeout=None):
                body = json.loads(req.data.decode("utf-8"))
                e2e_opener.requests.append({"url": req.full_url, "timeout": timeout, "body": body})
                if body.get("format"):
                    txt = json.dumps({
                        "verdict": "PASS",
                        "causal_axis": "none",
                        "defect_evidence": "Aucun défaut bloquant.",
                        "blind_spot_evidence": "Tester les champs CSV quotés avec virgules.",
                        "preventive_rule": "Couvrir chaque mutant du contrat public par un fichier temporaire dédié.",
                    })
                elif "Exercice d'entraînement (" in body["prompt"]:
                    txt = "1) Contrat validate_manifest avec unittest.\n2) Fixtures tmp.\n3) Virgules quotées.\n4) Faux négatif."
                else:
                    txt = (
                        "import tempfile, unittest\nfrom pathlib import Path\nfrom main import validate_manifest\n"
                        "class T(unittest.TestCase):\n    def test_ok(self): self.assertTrue(True)\n"
                    )
                return _CaptureResponse({
                    "model": body["model"],
                    "response": txt,
                    "done_reason": "stop",
                    "eval_count": 260,
                    "eval_duration": 4_000_000_000,
                })

            e2e_opener.open = _e2e_open  # type: ignore[method-assign]
            w = worker.ContinuousLearningWorker(Path(tmp) / "e2e_state")
            with patch.object(ollama_native, "build_opener", return_value=e2e_opener):
                def _e2e_call(role: str, prompt: str, *, model: str = model) -> worker._OllamaReply:
                    cfg = academy_night_rtx.classify_academy_prompt(prompt, model=model, role=role, state_root=w.state_root)
                    p = ollama_native.OllamaNativeProvider(
                        model=model,
                        timeout=cfg["timeout"],
                        max_tokens=cfg["max_tokens"],
                        num_ctx=cfg["num_ctx"],
                        num_thread=cfg["num_thread"],
                        task_profile=cfg["task_profile"],
                        keep_alive="0s",
                        priority="background",
                        think=cfg["think"],
                        coordination_state_root=w.state_root,
                    )
                    out = p.complete(system=f"Tu es {role}.", prompt=prompt, response_format=cfg["response_format"])
                    return worker._OllamaReply(out, model, request_settings_sha256=p.last_request_settings_sha256)

                w.run_pedagogical_learning_cycle(
                    model_call=_e2e_call,
                    pinned_model_call=_e2e_call,
                    role="tel99-security",
                    family="test_repair",
                    difficulty_level=1,
                )

            self.assertEqual(len(e2e_opener.requests), 4)
            prac_b, crit_b, arm1_b, arm2_b = [r["body"] for r in e2e_opener.requests]
            # Practice & Critique run full HIGH thinking (4096 / 16384 / think='high', zero OFF/LOW!)
            self.assertEqual((prac_b["options"]["num_predict"], prac_b["options"]["num_ctx"], prac_b["think"]), (4096, 16384, "high"))
            self.assertEqual((crit_b["options"]["num_predict"], crit_b["options"]["num_ctx"], crit_b["think"]), (4096, 16384, "high"))
            self.assertIsInstance(crit_b.get("format"), dict)
            # Both Arm A and Arm B get exact L1 academy_test_repair budget (12288 / 32768 / think='high') with A/B parity
            self.assertEqual((arm1_b["options"]["num_predict"], arm1_b["options"]["num_ctx"], arm1_b["think"]), (12288, 32768, "high"))
            self.assertEqual((arm2_b["options"]["num_predict"], arm2_b["options"]["num_ctx"], arm2_b["think"]), (12288, 32768, "high"))
            # Intra-pair throughput EMA freeze guarantees request_parity == "matched" even when Arm A persists new tok/s!
            rec_lines = (w.learning_dir / "reserved_eval_receipts.jsonl").read_text(encoding="utf-8").splitlines()
            last_rec = json.loads(rec_lines[-1])
            self.assertEqual(last_rec["request_parity"], "matched")
            self.assertTrue(last_rec["comparable_pair"])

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
                    "request_settings_sha256": "1" * 64,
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
            # Strict retention invariant: memory-assisted pass MUST NOT be counted as autonomous retention!
            self.assertFalse(rc2["retained"])
            self.assertTrue(rc2["retained_with_memory"])
            self.assertEqual(rc2["status"], "PASSED_MEMORY_ASSISTED")

            # 2) Autonomous pass + structural L+1 zero-hint generalization probe
            w._schedule_retention_checks(
                role="tel99-dev", family="evidence", method_version="evidence-v4",
                method_sha256="def", base_seed=200, difficulty_level=1,
            )
            sched = json.loads(sched_path.read_text(encoding="utf-8"))
            sched["items"][-1]["due_at_ts"] = 1.0
            sched_path.write_text(json.dumps(sched), encoding="utf-8")

            def stub_autonomous_l1_only(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                ok = int(case.get("difficulty_level") or 1) == 1
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "qwen4:35b-a3b-q4_K_M", "ok": ok,
                    "status": "VERIFIED" if ok else "FAILED_VERIFICATION",
                    "failed_checks": [] if ok else ["l2_failed"],
                    "seconds": 0.05, "response_sha256": "d" * 64,
                    "request_settings_sha256": "1" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_autonomous_l1_only):
                r_auto = w._run_due_retention_check(
                    model_call=lambda r, p: worker._OllamaReply("{}", "qwen4:35b-a3b-q4_K_M"),
                    test_generalization=True,
                )
            rc3 = r_auto["retention_check"]
            self.assertEqual(rc3["retention_mode"], "autonomous")
            self.assertEqual(rc3["status"], "PASSED_AUTONOMOUS")
            self.assertTrue(rc3["retained"])
            self.assertTrue(rc3["autonomous_retention_ok"])
            # Proves L1 autonomous retention is separated from L2 zero-hint generalization!
            self.assertFalse(rc3["zero_hint_generalization_ok"])
            self.assertIn("l2", str(rc3.get("generalization_case_id") or ""))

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
                    "request_settings_sha256": "1" * 64,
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


class ClosedEvolutionWiringAndLlamaCppTests(unittest.TestCase):
    """Verify real HALO (no static demo), non-clobbering SkillOpt, live AlphaEvolve, CC profile activation, contract_replay bridge & llama.cpp."""

    def test_real_halo_non_clobbering_skillopt_alpha_evolve_and_cc_profile_activation(self) -> None:
        from scripts.agents.automation import local_deterministic_tools

        # 1. Programmatic contract_replay bridge (search, clarify, plan, fail-closed invalid)
        search_res = local_deterministic_tools.evaluate_contract_replay(
            {
                "initial": [],
                "events": [
                    {"id": "publish", "after": [], "requires": [], "forbids": [], "add": ["current"], "remove": []},
                    {"id": "expire", "after": [], "requires": [], "forbids": [], "add": [], "remove": ["current"]},
                ],
                "goals": ["current"],
            },
            mode="search", strategy="projected", budget=64,
        )
        self.assertEqual(search_res["status"], "ambiguous")
        clarify_res = local_deterministic_tools.evaluate_contract_replay(
            {
                "initial": [],
                "events": [
                    {"id": "publish", "after": [], "requires": [], "forbids": [], "add": ["current"], "remove": []},
                    {"id": "expire", "after": [], "requires": [], "forbids": [], "add": [], "remove": ["current"]},
                ],
                "goals": ["current"],
            },
            mode="clarify", budget=64,
        )
        self.assertEqual(clarify_res["status"], "clarify")
        plan_res = local_deterministic_tools.evaluate_contract_replay(
            {
                "initial": [],
                "events": [
                    {"id": "inspect", "after": [], "requires": [], "forbids": [], "add": ["ready"], "remove": [], "cost": 0},
                    {"id": "approve", "after": ["inspect"], "requires": ["ready"], "forbids": [], "add": ["accepted"], "remove": [], "cost": 3},
                    {"id": "fallback", "after": [], "requires": [], "forbids": [], "add": ["accepted"], "remove": [], "cost": 7},
                ],
                "goals": ["accepted"],
            },
            mode="plan", strategy="heuristic", budget=16,
        )
        self.assertEqual(plan_res["status"], "optimal")
        self.assertEqual(plan_res["cost"], 3)
        self.assertEqual(local_deterministic_tools.evaluate_contract_replay({"bad": True}, mode="search")["status"], "invalid")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            w = worker.ContinuousLearningWorker(root)

            # 2. Offline HALO reports honest preflight without fabricating a hardcoded numeric demo pass
            with patch.object(w, "can_run_background", return_value=(True, "ready")):
                off = w.run_evolution_cycle(model_call=None, probe_engines=False)
            self.assertEqual(off["halo_scope"], "offline_preflight_no_real_failure")
            self.assertFalse(off["halo"].get("synthesized"))

            # 3. SkillOpt workspace is NOT clobbered on subsequent cycles
            skill_work = w.learning_dir / "skill_workspace" / "tel99-local-precision" / "SKILL.md"
            skill_work.write_text("# tel99-local-precision\n- PROMOTED_PERSISTENT_RULE\n", encoding="utf-8")
            with patch.object(w, "can_run_background", return_value=(True, "ready")):
                w.run_evolution_cycle(model_call=None, probe_engines=False)
            self.assertIn("PROMOTED_PERSISTENT_RULE", skill_work.read_text(encoding="utf-8"))

            # 4. Real HALO LLM synthesis from real FailureLibrary incident with Bubblewrap + mutation-kill
            flib = metacognition.FailureLibrary(w.learning_dir, memory_root=w.memory_root)
            f_rec = flib.record_failure(
                project="tel99-academy",
                mission_id="real-bug-1",
                category="PROGRAMMING_ERROR",
                context_summary="Empty delimiter crashed parser",
                cause="split_tokens failed on whitespace-only input",
                cause_confirmed=True,
                evidence="IndexError on empty line",
                validated_solution="Strip input and raise ValueError on empty",
                preventive_measure="Toujours valider les chaînes vides ou blanches avant découpage.",
                model="qwen4:35b-a3b-q4_K_M",
                role="tel99-dev",
                verified_by_oracle=True,
                promote_to_memory=False,
            )

            def fake_halo_llm(_role: str, _prompt: str) -> str:
                return json.dumps({
                    "target_path": "scripts/utils/token_splitter.py",
                    "baseline_code": "def first_token(s):\n    return s.split()[0]\n",
                    "candidate_patch_code": (
                        "def first_token(s):\n"
                        "    if not isinstance(s, str) or not s.strip():\n"
                        "        raise ValueError('empty')\n"
                        "    return s.strip().split()[0]\n"
                    ),
                    "regression_test_code": (
                        "from scripts.utils.token_splitter import first_token\n"
                        "assert first_token('  alpha beta ') == 'alpha'\n"
                        "for bad in ('', '   ', 123):\n"
                        "    try:\n"
                        "        first_token(bad)\n"
                        "    except ValueError:\n"
                        "        continue\n"
                        "    raise AssertionError(f'accepted {bad!r}')\n"
                    ),
                })

            halo_real = evolution_lab.synthesize_and_verify_halo_from_failure(
                failure_record=f_rec,
                state_root=w.learning_dir,
                model_call=fake_halo_llm,
                require_mutation_kill=True,
            )
            self.assertTrue(halo_real["ok"], halo_real)
            self.assertTrue(halo_real["baseline_red"])
            self.assertEqual(halo_real["halo_scope"], "real_failure_llm_synthesized_bwrap_mutation")
            self.assertGreaterEqual((halo_real.get("mutation_check") or {}).get("mutants_killed", 0), 1)
            self.assertTrue(list((w.learning_dir / "halo_regressions").glob("*.json")))

            # 5. Multi-generation AlphaEvolve wired into production registers Pareto winner in challenger_methods.json
            def stub_ae_case(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                ok = "contre-exemple" in method_context.lower() or "chaînes vides" in method_context.lower()
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "qwen4:35b-a3b-q4_K_M", "ok": ok,
                    "status": "VERIFIED" if ok else "FAILED_VERIFICATION",
                    "failed_checks": [] if ok else ["oracle"],
                    "seconds": 0.05, "response_sha256": "e" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_ae_case):
                ae_out = w.run_method_alpha_evolve(
                    family="audit", role="tel99-dev",
                    model_call=lambda r, p: worker._OllamaReply("{}", "qwen4:35b-a3b-q4_K_M"),
                    failures=[f_rec], difficulty_level=1, max_branches=2, max_generations=2,
                )
            self.assertEqual(ae_out["decision"], "SELECTED")
            self.assertIsNotNone(ae_out["registered_challenger"])
            self.assertTrue(any(c.get("source") == "alpha_evolve_search" for c in w._load_challenger_methods()))

            # 6. Champion-Challenger populates `methods` so active_profile.json actually activates in _load_reserved_method_meta()!
            from scripts.agents.intelligence import improvement
            outcomes = []
            for i in range(10):
                outcomes.append(improvement.Outcome(task_id=f"t{i}", model_id="base", success=(i < 2), evidence="base"))
                outcomes.append(improvement.Outcome(task_id=f"t{i}", model_id="cand", success=True, evidence="cand"))
            cc_prop = evolution_lab.run_champion_challenger(
                champion_id="base",
                challenger_id="cand",
                champion_profile={"mode": "baseline", "methods": {}},
                challenger_profile={
                    "mode": "skill_memory_transfer",
                    "methods": {"audit": {"method": "METHODE_PROMUE_PAR_CC_VERIFIEE", "version": "audit-cc-v9"}},
                },
                paired_outcomes=outcomes,
                store_dir=w.learning_dir / "profiles",
                owner_approved=False,
            )
            self.assertEqual(cc_prop["action"], "PROPOSE_FOR_OWNER_APPROVAL")
            # Without owner approval, active_profile stays on champion (fallback to curriculum)
            self.assertEqual(w._load_reserved_method_meta("audit")["source"], "curriculum")

            # Once owner approves statistical winner, PROMOTE_CHALLENGER activates in _load_reserved_method_meta()!
            cc_prom = evolution_lab.run_champion_challenger(
                champion_id="base",
                challenger_id="cand",
                champion_profile={"mode": "baseline", "methods": {}},
                challenger_profile={
                    "mode": "skill_memory_transfer",
                    "methods": {"audit": {"method": "METHODE_PROMUE_PAR_CC_VERIFIEE", "version": "audit-cc-v9"}},
                },
                paired_outcomes=outcomes,
                store_dir=w.learning_dir / "profiles",
                owner_approved=True,
            )
            self.assertEqual(cc_prom["action"], "PROMOTE_CHALLENGER")
            loaded_meta = w._load_reserved_method_meta("audit")
            self.assertEqual(loaded_meta["source"], "active_profile")
            self.assertEqual(loaded_meta["version"], "audit-cc-v9")
            self.assertEqual(loaded_meta["method"], "METHODE_PROMUE_PAR_CC_VERIFIEE")

    def test_llamacpp_native_provider_allowlist_parity_and_router_adapter(self) -> None:
        class _Resp:
            status = 200

            def __init__(self, payload: dict):
                self._raw = json.dumps(payload).encode("utf-8")

            def read(self, _n: int = -1) -> bytes:
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

        class _Opener:
            def __init__(self):
                self.requests: list[dict] = []

            def open(self, req, timeout=None):
                body = json.loads(req.data.decode("utf-8"))
                self.requests.append({"url": req.full_url, "timeout": timeout, "body": body})
                return _Resp({
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"ok": true}'}}],
                    "usage": {"completion_tokens": 120},
                    "timings": {"predicted_per_second": 74.5},
                })

        opener = _Opener()
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"TEL99_STATION_RTX": "1", "TEL99_DISABLE_THERMAL_PACING": "1", "TEL99_DISABLE_INFERENCE_LEASE": "1"}), \
             patch.object(ollama_native, "build_opener", return_value=opener):
            # Reject unapproved model
            with self.assertRaises(ollama_native.ProviderError):
                ollama_native.LlamaCppNativeProvider(model="evil-unlisted.gguf")

            # Approved llama.cpp model via existing loopback server (ephemeral_server=False)
            prov = ollama_native.LlamaCppNativeProvider(
                model="Inkling-2-Mini-UD-IQ3_XXS.gguf",
                port=8089,
                ephemeral_server=False,
                coordination_state_root=Path(tmp),
            )
            out1 = prov.complete(system="Strict agent", prompt="Control prompt", response_format="json")
            sha1 = prov.last_request_settings_sha256
            out2 = prov.complete(system="Strict agent", prompt="Assisted prompt", response_format="json")
            sha2 = prov.last_request_settings_sha256
            self.assertEqual(out1, '{"ok": true}')
            self.assertEqual(out2, '{"ok": true}')
            self.assertEqual(sha1, sha2)
            self.assertEqual(len(sha1 or ""), 64)
            self.assertEqual(opener.requests[0]["url"], "http://127.0.0.1:8089/v1/chat/completions")
            self.assertEqual(ollama_native.get_measured_tok_per_sec("Inkling-2-Mini-UD-IQ3_XXS.gguf", state_root=Path(tmp)), 74.5)

            # Router build_adapter now supports provider="llama.cpp" cleanly!
            adapter = provider_router.build_adapter({"provider": "llama.cpp", "served_model": "Inkling-2-Mini-UD-IQ3_XXS.gguf"})
            self.assertIsInstance(adapter, provider_router.LlamaCppAdapter)


class FairRotationSkillsOrchestrationAndMagnitudeTests(unittest.TestCase):
    """Verify fair 12-role adaptive_schedule, Skills/Memories/Codex wiring, Academy V3 40/30/15/10/5 & Magnitude Qwen3.8 176B."""

    def test_adaptive_schedule_fair_12_role_rotation_and_anti_starvation(self) -> None:
        # 1) Cold start across 12 rounds MUST visit all 12 distinct roles (zero alphabetical analyst bias!)
        seen_roles = [ie.adaptive_schedule([], round_number=r)["role"] for r in range(12)]
        self.assertEqual(len(set(seen_roles)), 12, f"Expected all 12 distinct roles, got {seen_roles}")

        # 2) Chronic failure on tel99-analyst:test_repair MUST NOT starve the other 11 unexplored roles
        receipts = [
            {"comparable_pair": True, "role": "tel99-analyst", "family": "test_repair", "difficulty_level": 1,
             "control": {"ok": False}, "regression": False, "at": "2026-12-07T02:00:00Z"},
        ]
        nxt = ie.adaptive_schedule(receipts, round_number=1)
        self.assertNotEqual(nxt["role"], "tel99-analyst")
        self.assertEqual(nxt["role_attempts"], 0)

        # 3) Once all 12 roles have 1 attempt, tel99-analyst's weak baseline immediately rises back to #1!
        all_roles = [entry["name"] for entry in __import__("scripts.agents.automation.agent_academy", fromlist=["audit_12_roles_curriculum"]).audit_12_roles_curriculum()["curriculum"]]
        balanced_receipts = list(receipts)
        for role in all_roles:
            if role == "tel99-analyst":
                continue
            balanced_receipts.append({
                "comparable_pair": True, "role": role, "family": "transfer", "difficulty_level": 1,
                "control": {"ok": True}, "regression": False, "at": "2026-12-07T02:05:00Z",
            })
        remediate = ie.adaptive_schedule(balanced_receipts, round_number=12)
        self.assertEqual((remediate["role"], remediate["family"]), ("tel99-analyst", "test_repair"))
        self.assertTrue(remediate["reason"].startswith("weak_baseline_"))

        # 4) Unknown target_role falls back cleanly instead of IndexError
        safe_pick = ie.adaptive_schedule([], target_role="nonexistent-role")
        self.assertIn(safe_pick["role"], all_roles)

    def test_skills_memories_and_codex_contract_replay_exploitation(self) -> None:
        from scripts.agents.automation import mentor_curriculum

        # Every tel99-* role alias MUST resolve to its specialized tel99-role-* skill
        self.assertEqual(mentor_curriculum.normalize_skill_role("tel99-dev"), "development")
        self.assertEqual(mentor_curriculum.normalize_skill_role("tel99-analyst"), "quant")
        self.assertEqual(mentor_curriculum.normalize_skill_role("tel99-verifier"), "quality")
        self.assertEqual(mentor_curriculum.normalize_skill_role("tel99-market-data"), "market_data")
        for role_name in ("tel99-dev", "tel99-analyst", "tel99-verifier", "tel99-security", "tel99-market-data", "tel99-coordination"):
            card = mentor_curriculum.load_role_skill_card(role_name)
            self.assertTrue(card, f"Missing specialized skill card for {role_name}")
            self.assertNotIn("tel99-local-precision", card[:80].lower())

        # Transversal Codex skill is installed in .agents/skills/ and loaded in generalist context
        trans = mentor_curriculum.load_transversal_skill_card("tel99-raisonnement-par-contrats")
        self.assertIn("Raisonnement par contrats", trans)
        ctx = mentor_curriculum.build_two_layer_generalist_context(
            agent_role="tel99-dev",
            target_domain="tel99-security",
            objective="Vérifier l'ordre des transitions et le contrat de rollback",
        )
        self.assertIn("tel99-role-security", ctx["skills_loaded"])
        self.assertIn("tel99-raisonnement-par-contrats", ctx["skills_loaded"])

        # Production independent plan verifier runs Codex contract_replay planner on mission DAG
        good_plan = {
            "contracts": [
                {"id": "m1", "target_file": "app/core.py", "dependencies": [], "max_attempts": 2},
                {"id": "m2", "target_file": "tests/test_core.py", "dependencies": ["m1"], "max_attempts": 2},
            ],
            "mission_meta": {"m1": {"required_symbols": []}, "m2": {"required_symbols": []}},
        }
        ver_ok = runner.verify_plan_independent(good_plan, {"requirements": []})
        self.assertTrue(ver_ok["ok"], ver_ok)
        self.assertIn(ver_ok["contract_replay_verification"]["status"], ("optimal", "plan_found", "feasible"))
        self.assertEqual(ver_ok["contract_replay_verification"]["witness_order"], ["m1", "m2"])

        cyclic_plan = {
            "contracts": [
                {"id": "m1", "target_file": "app/a.py", "dependencies": ["m2"], "max_attempts": 2},
                {"id": "m2", "target_file": "tests/test_a.py", "dependencies": ["m1"], "max_attempts": 2},
            ],
            "mission_meta": {"m1": {"required_symbols": []}, "m2": {"required_symbols": []}},
        }
        ver_bad = runner.verify_plan_independent(cyclic_plan, {"requirements": []})
        self.assertFalse(ver_bad["ok"])
        self.assertFalse(ver_bad["contract_replay_verification"]["ok"])

        # Practice step in pedagogical cycle injects specialized Skill + transversal Skill + Memory + Failure pitfalls
        # while keeping reserved Arm A completely untouched!
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            MemoryStore(w.memory_root).record(Entry(
                id="academy-plan-v3",
                project=COMMON_PROJECT,
                kind="procedure",
                title="Méthode vérifiée plan",
                body="Toujours soustraire la réserve avant de comparer les coûts de routes exclusives.",
                tags=("method", "plan", "academy-verified"),
                author="tel99-coordination",
                verified=True,
                verified_by="independent-reserved-oracle:plan-1",
            ), actor="test")
            metacognition.FailureLibrary(w.learning_dir, memory_root=w.memory_root).record_failure(
                project="tel99-academy",
                mission_id="pedagogical-plan-tel99-security",
                category="VERIFICATION_ERROR",
                context_summary="Practice diagnostic (plan/L1/tel99-security)",
                cause="forgot reserve subtraction",
                cause_confirmed=False,
                evidence="practice_independent_critique",
                preventive_measure="Soustraire la réserve obligatoire avant sélection.",
                role="tel99-security",
                verified_by_oracle=False,
                promote_to_memory=False,
            )
            practice_prompts: list[str] = []

            def fake_model(role: str, prompt: str, **_kw):
                practice_prompts.append(prompt)
                if "JSON RFC 8259 valide" in prompt:
                    return worker._OllamaReply(json.dumps({
                        "verdict": "PASS", "causal_axis": "none",
                        "defect_evidence": "", "blind_spot_evidence": "Vérifie la borne stricte de réserve.",
                        "preventive_rule": "Calculer le budget utilisable net avant arbitrage.",
                    }), "gemma4:26b-a4b-it-qat")
                return worker._OllamaReply("1) contrat 2) étapes 3) angle mort 4) contre-exemple", "qwen4:35b-a3b-q4_K_M")

            fake_transfer = {
                "ok": True, "case_id": "plan-s1", "seed": 42, "role": "tel99-security", "family": "plan",
                "difficulty_level": 1, "comparable_pair": True, "control_ok": False, "assisted_ok": True,
                "already_competent": False, "observed_gain": True, "regression": False, "both_failed": False,
                "transport_errors": 0, "paired_model": True,
            }
            with patch.object(w, "run_reserved_intellectual_slot", return_value=fake_transfer):
                cyc = w.run_pedagogical_learning_cycle(
                    model_call=fake_model, role="tel99-security", family="plan", adaptive=False,
                )
            cog = cyc["pedagogical_cycle"]["cognitive_context_used"]
            self.assertEqual(cog["role_skill"], "tel99-role-security")
            self.assertEqual(cog["transversal_skill"], "tel99-raisonnement-par-contrats")
            self.assertGreaterEqual(cog["memory_hits"], 1)
            self.assertGreaterEqual(cog["failure_pitfalls"], 1)
            self.assertIn("[Skill spécialisé tel99-role-security]", practice_prompts[0])
            self.assertIn("[Méthode transversale tel99-raisonnement-par-contrats]", practice_prompts[0])

    def test_academy_v3_wired_into_40_30_15_10_5_orchestration(self) -> None:
        self.assertEqual(
            worker.ORCHESTRATION_CATEGORY_TARGETS,
            {"learning": 0.40, "production": 0.30, "research": 0.15, "verification": 0.10, "strategy": 0.05},
        )
        self.assertAlmostEqual(sum(worker.ORCHESTRATION_CATEGORY_TARGETS.values()), 1.0, places=6)
        alloc = worker.compute_orchestration_allocation({"learning": 10.0, "production": 70.0, "research": 10.0, "verification": 10.0, "strategy": 0.0})
        self.assertEqual(alloc["priority_order"][0], "learning")
        self.assertAlmostEqual(alloc["deficits"]["learning"], 0.30, places=4)
        self.assertAlmostEqual(alloc["deficits"]["strategy"], 0.05, places=4)

        # Verify run_autonomous_session invokes Academy V3 with adaptive=True and diverse critic_model_call!
        with tempfile.TemporaryDirectory() as tmp:
            w = worker.ContinuousLearningWorker(tmp)
            st = w.load_state()
            st["g6_chain_proven"] = True
            st["transfer_verified"] = True
            w.save_state(st)
            seen_calls: list[dict] = []

            def fake_ped(**kwargs):
                seen_calls.append(kwargs)
                return {
                    "ok": True, "role": "tel99-dev", "family": "plan", "case_id": "plan-1",
                    "paired_model": True, "comparable_pair": True, "transport_errors": 0,
                    "observed_gain": True, "already_competent": False, "regression": False,
                    "acquisition_verified": True, "retention_scheduled": [{"horizon": "J+1"}],
                    "pedagogical_cycle": {
                        "difficulty_level": 2, "selection_reason": "escalated_level_L2",
                        "model_diversity_achieved": kwargs.get("critic_model_call") is not None,
                        "cognitive_context_used": {"role_skill": "tel99-role-development"},
                    },
                }

            def fake_evo(**_kw):
                return {"ok": True, "smoke_ok": True, "learning_verified": False, "real_learning_verified": {}}

            def fake_pinned(role, prompt, *, exclude_models=(), exclude_families=(), state_root=None):
                return worker._OllamaReply("ok", "gemma4:26b-a4b-it-qat" if "qwen4" in exclude_families else "qwen4:35b-a3b-q4_K_M")

            with patch.object(w, "can_run_background", return_value=(True, "ok")), \
                 patch.object(w, "_run_due_retention_check", return_value=None), \
                 patch.object(w, "run_pedagogical_learning_cycle", side_effect=fake_ped), \
                 patch.object(w, "run_evolution_cycle", side_effect=fake_evo):
                summ = w.run_autonomous_session(
                    authorized_snapshot={"suppress_beyond_tel99_opportunities": True},
                    max_minutes=10,
                    max_initiatives=2,
                    model_call=lambda r, p: worker._OllamaReply("ok", "qwen4:35b-a3b-q4_K_M"),
                    pinned_model_call=fake_pinned,
                    probe_engines=False,
                    build_queued_projects=False,
                )
            self.assertGreaterEqual(len(seen_calls), 1)
            self.assertTrue(seen_calls[0]["adaptive"])
            self.assertIsNotNone(seen_calls[0]["critic_model_call"])
            learn_acts = [a for a in summ["actions"] if a.get("mode") == "learning_reserved_eval"]
            self.assertGreaterEqual(len(learn_acts), 1)
            self.assertTrue(learn_acts[0]["academy_v3"])
            self.assertTrue(learn_acts[0]["model_diversity_achieved"])
            self.assertEqual(learn_acts[0]["difficulty_level"], 2)

    def test_magnitude_qwen38_176b_experimental_router_budgets_and_exclusive_gpu_lease(self) -> None:
        from scripts.agents.automation import ide_coordination

        # 1) Fail-closed without explicit experimental opt-in
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TEL99_ENABLE_MAGNITUDE_EXPERIMENTAL", None)
            with self.assertRaises(ollama_native.ProviderError):
                ollama_native.MagnitudeNativeProvider(model="Qwen3.8-Flash-Next-GSQ-RCO-Q2_0")
            with self.assertRaises(PermissionError):
                provider_router.build_adapter({"provider": "magnitude", "served_model": "Qwen3.8-Flash-Next-GSQ-RCO-Q2_0"})

        # 2) Hard bounded budget enforcement (reject > 4096 tokens or > 900s timeout)
        with self.assertRaises(ollama_native.ProviderError):
            ollama_native.MagnitudeNativeProvider(
                model="Qwen3.8-Flash-Next-GSQ-RCO-Q2_0", max_tokens=8192, experimental_opt_in=True,
            )
        with self.assertRaises(ollama_native.ProviderError):
            ollama_native.MagnitudeNativeProvider(
                model="Qwen3.8-Flash-Next-GSQ-RCO-Q2_0", timeout=1200, experimental_opt_in=True,
            )

        # 3) Router selection: blocked on medium tasks, selectable on hard tasks ONLY with experimental opt-in
        fake_inv = {
            "providers": {
                "ollama": {
                    "billing_class": provider_router.BILLING_LOCAL_FREE,
                    "available": True,
                    "models": [{
                        "id": "local/station-qwen4", "served_model": "qwen4:35b-a3b-q4_K_M",
                        "quality_prior": 0.88, "latency_tier": "fast", "role_tier": "executor", "effort_tier": "medium",
                    }],
                },
                "magnitude": {
                    "billing_class": provider_router.BILLING_LOCAL_FREE,
                    "experimental": True,
                    "available": True,
                    "models": [{
                        "id": "local/station-qwen38-176b-magnitude", "served_model": "Qwen3.8-Flash-Next-GSQ-RCO-Q2_0",
                        "quality_prior": 0.91, "latency_tier": "slow", "role_tier": "hard_only", "effort_tier": "high",
                    }],
                },
            }
        }
        sel_med = provider_router.select_executor(
            task_kind="strategy", difficulty="medium", confidential=True,
            allow_experimental_magnitude=True, inventory=fake_inv,
        )
        self.assertTrue(sel_med["ok"], sel_med)
        self.assertEqual(sel_med["chosen"]["provider"], "ollama")
        sel_hard = provider_router.select_executor(
            task_kind="strategy", difficulty="hard", confidential=True,
            allow_experimental_magnitude=True, preferred_provider="magnitude", inventory=fake_inv,
        )
        self.assertTrue(sel_hard["ok"], sel_hard)
        self.assertEqual(sel_hard["chosen"]["provider"], "magnitude")
        self.assertEqual(sel_hard["chosen"]["served_model"], "Qwen3.8-Flash-Next-GSQ-RCO-Q2_0")
        self.assertEqual(provider_router.model_family_for("Qwen3.8-Flash-Next-GSQ-RCO-Q2_0"), "qwen38")

        # 4) Exclusive GPU CAS lease + loopback API + Ollama unload coordination
        class _Resp:
            status = 200
            def __init__(self, payload: dict):
                self._raw = json.dumps(payload).encode("utf-8")
            def read(self, _n: int = -1) -> bytes:
                return self._raw
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                return False

        class _Opener:
            def __init__(self):
                self.urls: list[str] = []
            def open(self, req, timeout=None):
                self.urls.append(req.full_url)
                return _Resp({
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"strategy": "ok"}'}}],
                    "usage": {"completion_tokens": 48},
                })

        opener = _Opener()
        unloaded_models: list[list[str]] = []
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, {"TEL99_DISABLE_THERMAL_PACING": "1", "TEL99_DISABLE_INFERENCE_LEASE": "0"}), \
             patch.object(ollama_native, "build_opener", return_value=opener), \
             patch.object(ide_coordination, "probe_local_engines", return_value={
                 "available_memory_mib": 16384,
                 "ollama": {"reachable": True, "loaded_models": ["qwen4:35b-a3b-q4_K_M"]},
                 "llama_server": {"alive": False, "processing": False},
             }), \
             patch.object(ide_coordination, "unload_ollama_models", side_effect=lambda ms, **_k: (unloaded_models.append(list(ms)), list(ms))[1]):
            prov = ollama_native.MagnitudeNativeProvider(
                model="Qwen3.8-Flash-Next-GSQ-RCO-Q2_0",
                port=10100,
                max_tokens=512,
                timeout=120,
                experimental_opt_in=True,
                coordination_state_root=Path(tmp),
            )
            out = prov.complete(system="Strategist", prompt="Audit", response_format="json")
            self.assertEqual(out, '{"strategy": "ok"}')
            self.assertEqual(opener.urls[0], "http://127.0.0.1:10100/inference/v1/chat/completions")
            self.assertEqual(len(prov.last_request_settings_sha256 or ""), 64)
            self.assertEqual(prov.last_metadata["engine"], "magnitude")
            self.assertTrue(prov.last_metadata["experimental"])
            # Confirmed competing Ollama model was unloaded under the exclusive CAS lease!
            self.assertEqual(unloaded_models, [["qwen4:35b-a3b-q4_K_M"]])

        adapter = provider_router.build_adapter(
            {"provider": "magnitude", "served_model": "Qwen3.8-Flash-Next-GSQ-RCO-Q2_0"},
            allow_experimental_magnitude=True,
        )
        self.assertIsInstance(adapter, provider_router.MagnitudeAdapter)

    def test_local_7_family_mentorship_unseen_gate_cross_agent_transfer_and_speed_profiles(self) -> None:
        from scripts.agents.automation import mentor_curriculum

        # 1) All 7 local families are represented honestly (6 measured + 1 experimental opt-in qwen38)
        comps = mentor_curriculum.load_local_mentor_competencies(include_experimental_magnitude=False)
        fams = {c["family"] for c in comps}
        self.assertEqual(fams, set(mentor_curriculum.LOCAL_MENTOR_FAMILIES))
        q38 = next(c for c in comps if c["family"] == "qwen38")
        self.assertFalse(q38["measured"])
        self.assertIsNone(q38["success_rate"])
        self.assertFalse(q38["eligible_for_routing"])

        # 2) Cross-family local mentor selection for multiple roles uses >= 3 distinct measured local families + speed tuning
        panel_sec = mentor_curriculum.select_local_mentors_for_role("tel99-security", family="audit")
        self.assertTrue(panel_sec["cross_family_diversity"])
        self.assertEqual(len(panel_sec["distinct_mentor_families"]), 3)
        self.assertIn("max_tokens", panel_sec["recommended_inference_params"])

        # Speed-vs-quality summary uses measured tok/s and championship success rates
        sq_profiles = ollama_native.summarize_speed_quality_profiles()
        self.assertGreaterEqual(len(sq_profiles), 6)
        self.assertGreaterEqual(sq_profiles[0]["success_rate"], sq_profiles[-1]["success_rate"])

        # 3) Local mentor distillation: unseen gain -> promotes to MemoryStore + cross-agent sync + Challenger + backed-up Skill!
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            skills_copy = tmp_p / "skills"
            sec_skill_dir = skills_copy / "tel99-role-security"
            sec_skill_dir.mkdir(parents=True, exist_ok=True)
            (sec_skill_dir / "SKILL.md").write_text("# tel99-role-security\nBase rules.\n", encoding="utf-8")

            w = worker.ContinuousLearningWorker(tmp_p)
            mentor_models_called: list[str] = []

            def fake_mentor_call(role: str, prompt: str, *, model: str | None = None):
                if model:
                    mentor_models_called.append(model)
                if '"general_method"' in prompt:
                    return json.dumps({
                        "general_method": "Séparer faits observés et hypothèses, contrôler chaque digest et statut de sortie avant verdict.",
                        "edge_case_guards": ["Rejeter les preuves partielles ou périmées", "Vérifier l'exactitude des clés JSON"],
                        "self_check": ["Rejouer un contre-exemple avant validation"],
                    })
                return "Séparer faits observés et hypothèses, contrôler digest et code retour exact avant verdict, zéro champ JSON superflu."

            def stub_unseen_gain(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                ok = bool(method_context.strip())
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "qwen4:35b-a3b-q4_K_M", "ok": ok,
                    "status": "VERIFIED" if ok else "FAILED_VERIFICATION",
                    "failed_checks": [] if ok else ["wrong_answer"],
                    "seconds": 0.02, "response_sha256": "a" * 64, "request_settings_sha256": "b" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_unseen_gain):
                res_ok = mentor_curriculum.distill_role_with_local_mentors(
                    "tel99-security",
                    model_call=fake_mentor_call,
                    eval_family="audit",
                    skills_dir=skills_copy,
                    memory_dir=w.memory_root,
                    artifacts_dir=w.learning_dir / "artifacts",
                    state_root=tmp_p,
                    update_skill_file=True,
                )
            self.assertTrue(res_ok["ok"])
            self.assertEqual(res_ok["cloud_calls"], 0)
            self.assertFalse(res_ok["weights_modified"])
            self.assertTrue(res_ok["promoted"])
            self.assertTrue(res_ok["unseen_verification"]["observed_gain"])
            self.assertEqual(len(set(mentor_models_called)), 2)
            # Promoted into COMMON_PROJECT & synced for cross-agent transfer
            self.assertIsNotNone(MemoryStore(w.memory_root).get(COMMON_PROJECT, res_ok["promoted_memory_id"]))
            self.assertGreaterEqual(res_ok["cross_agent_sync"]["total_shared_verified_entries"], 1)
            # Skill updated with rollback backup!
            self.assertTrue(res_ok["skill_updated"])
            self.assertTrue(Path(res_ok["skill_backup_path"]).is_file())
            self.assertIn("Méthode locale vérifiée", (sec_skill_dir / "SKILL.md").read_text(encoding="utf-8"))

            # 4) Regression on unseen oracle MUST be rejected (never pollutes MemoryStore or Skill!)
            def stub_unseen_regression(case, role, model_call, *, phase="", method_context="", trajectory_dir=None):
                ok = not bool(method_context.strip())
                return {
                    "id": case["id"], "family": case["family"], "phase": phase, "role": role,
                    "model": "qwen4:35b-a3b-q4_K_M", "ok": ok,
                    "status": "VERIFIED" if ok else "FAILED_VERIFICATION",
                    "failed_checks": [] if ok else ["regression"],
                    "seconds": 0.02, "response_sha256": "c" * 64, "request_settings_sha256": "d" * 64,
                }

            with patch.object(ie, "run_case", side_effect=stub_unseen_regression):
                res_reg = w.run_local_mentor_distillation_step(
                    role="tel99-dev", family="transfer", model_call=fake_mentor_call,
                )
            self.assertFalse(res_reg["ok"])
            self.assertFalse(res_reg["promoted"])
            self.assertTrue(res_reg["unseen_verification"]["regression"])
            self.assertIsNone(res_reg["promoted_memory_id"])
            self.assertEqual(w._load_challenger_methods(), [])

            # 5) Worker distillation step on unseen gain registers a CANDIDATE Challenger!
            with patch.object(ie, "run_case", side_effect=stub_unseen_gain):
                res_chal = w.run_local_mentor_distillation_step(
                    role="tel99-dev", family="transfer", model_call=fake_mentor_call,
                )
            self.assertTrue(res_chal["promoted"])
            chals = w._load_challenger_methods()
            self.assertEqual(len(chals), 1)
            self.assertEqual(chals[0]["source"], "local_mentor_curriculum")
            self.assertEqual(chals[0]["status"], "CANDIDATE")

    def test_permanent_owner_directive_no_off_low_and_constitution_inscribed(self) -> None:
        from scripts.agents import team_config

        # 1) Constitution inscribed in AGENTS.md and team_config (propagated to all 13 generated agent definitions)
        agents_md = (Path(__file__).resolve().parents[1] / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Directive permanente du propriétaire", agents_md)
        self.assertIn("HIGH", agents_md)
        for spec in team_config.role_catalog().values():
            fp = spec.full_prompt()
            self.assertIn("DIRECTIVE PERMANENTE DU PROPRIETAIRE", fp)
            self.assertIn("HIGH, XHIGH ou MAX", fp)

        # 2) Zero OFF / LOW / medium on ANY RTX intellectual prompt_kind across Qwen4, Gemma4, Qwen3.6
        for mdl in ("qwen4:35b-a3b-q4_K_M", "gemma4:26b-a4b-it-qat", "qwen3.6:35b"):
            for kind in ("practice", "critique", "concise_council", "transfer", "test_repair", "reserved_json", "json_generic", "general_text"):
                for lvl in (1, 2, 3, 4):
                    th = ollama_native.resolve_model_thinking_level(mdl, difficulty=lvl, prompt_kind=kind, station_rtx=True)
                    self.assertNotIn(th, (False, "low", "medium"), f"Throttled thinking {th!r} for {mdl}/{kind}/L{lvl}")
        self.assertEqual(ollama_native.default_keep_alive("qwen4:35b-a3b-q4_K_M", station_rtx=True), "180s")


if __name__ == "__main__":
    unittest.main()
