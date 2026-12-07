#!/usr/bin/env python3
"""Post-session live A/B reception runner for the RTX 5060 Ti Maximum Intelligence upgrade.

SAFETY INVARIANT:
- Refuses to execute live inference while tel99-academy-nuit-v2.service is active OR an inference lease is held.
- Uses Codex's 20 frozen unseen cases (docs/agents/verification/intellectual_evolution/cases.py) unmodified.
- Preserves Bubblewrap isolation, thermal pacing, and exclusive CAS inference lease.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docs.agents.verification.intellectual_evolution import cases as frozen_cases, protocol
from scripts.agents.automation import (
    academy_night_rtx,
    autonomous_project_runner as runner,
    continuous_learning_worker as clw,
    evolution_lab,
    ide_coordination,
    intellectual_evaluation as ie,
    local_deterministic_tools,
    metacognition,
    night_service_runner as thermal,
    ollama_native,
    provider_router,
)
from scripts.agents.automation.ollama_native import LlamaCppNativeProvider, OllamaNativeProvider
from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore


def _read_temps_safe() -> dict:
    try:
        cpu, gpu = thermal.read_temps()
        return {"cpu_c": cpu, "gpu_c": gpu}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _save_checkpoint(output_dir: Path, report: dict) -> None:
    local_deterministic_tools.write_json_atomic_locked(output_dir / "reception_report.json", report)


def _run_codex_suite(
    *,
    case_ids: list[str],
    model: str,
    state_dir: Path,
    label: str,
) -> dict:
    results: list[dict] = []
    by_family: dict[str, dict[str, int]] = {}
    for idx, cid in enumerate(case_ids, 1):
        fam = cid.split("/", 1)[0]
        prompt = frozen_cases.prompt(cid)
        is_code = fam in ("numeric", "test-repair")
        cfg = ollama_native.plan_academy_inference_budget(
            prompt,
            model=model,
            role="tel99-evaluation",
            state_root=state_dir,
        )
        provider = OllamaNativeProvider(
            model=model,
            timeout=cfg["timeout"],
            max_tokens=cfg["max_tokens"],
            num_ctx=cfg["num_ctx"],
            num_thread=cfg["num_thread"],
            task_profile=cfg["task_profile"],
            keep_alive="0s",
            priority="background",
            think=cfg["think"],
            coordination_state_root=state_dir,
        )
        t0 = time.monotonic()
        err_msg = None
        raw = ""
        try:
            raw = provider.complete(
                system="You are an autonomous TEL99 agent. Follow the exact contract strictly. For JSON return only valid RFC 8259 JSON. For code return only complete executable Python code.",
                prompt=prompt,
                response_format=None if is_code else "json",
            )
            grade = frozen_cases.grade(cid, raw)
            ok = bool(grade.get("ok"))
            failed = list(grade.get("failed") or grade.get("failed_checks") or [])
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {str(exc)[:140]}"
            ok = False
            failed = [f"transport:{err_msg}"]
        dt = round(time.monotonic() - t0, 2)
        fam_row = by_family.setdefault(fam, {"passed": 0, "total": 0})
        fam_row["total"] += 1
        if ok:
            fam_row["passed"] += 1
        row = {
            "case_id": cid,
            "family": fam,
            "model": model,
            "ok": ok,
            "failed_checks": failed,
            "error": err_msg,
            "seconds": dt,
            "request_params": dict(provider.last_request_params),
            "request_settings_sha256": provider.last_request_settings_sha256,
            "metadata": dict(provider.last_metadata),
        }
        results.append(row)
        print(
            f"[{label}] {idx}/{len(case_ids)} {cid:22s} ok={ok} dt={dt:5.1f}s "
            f"eval={row['metadata'].get('eval_count')} tok/s={row['metadata'].get('tokens_per_second')} "
            f"failed={failed[:3]}",
            flush=True,
        )
    passed = sum(1 for r in results if r["ok"])
    return {
        "model": model,
        "passed": passed,
        "total": len(results),
        "rate": round(passed / max(1, len(results)), 4),
        "by_family": by_family,
        "results": results,
    }


def _run_contract_replay_pilot(*, model: str, state_dir: Path) -> dict:
    """Compare LLM-alone vs LLM+contract_replay deterministic solver on 2 unseen temporal/planning scenarios."""
    scenarios = [
        {
            "id": "pilot-temporal-ambiguity",
            "mode": "search",
            "narrative": (
                "Un certificat est publié (event 'publish', adds 'valid') et une révocation peut survenir "
                "(event 'revoke', removes 'valid'), sans ordre confirmé entre publish et revoke. "
                "L'événement 'audit' requiert 'valid' (requires ['valid'], adds ['audited']). "
                "Le but final est ['valid', 'audited']. "
                "Quel est le statut exact sur l'ensemble des ordres complets admissibles : "
                "guaranteed, violated, ambiguous ou inconsistent ?"
            ),
            "reference_contract": {
                "initial": [],
                "events": [
                    {"id": "publish", "after": [], "requires": [], "forbids": [], "add": ["valid"], "remove": []},
                    {"id": "revoke", "after": [], "requires": [], "forbids": [], "add": [], "remove": ["valid"]},
                    {"id": "audit", "after": [], "requires": ["valid"], "forbids": [], "add": ["audited"], "remove": []},
                ],
                "goals": ["valid", "audited"],
            },
        },
        {
            "id": "pilot-optimal-cost-plan",
            "mode": "plan",
            "narrative": (
                "Tu dois atteindre l'état ['deployed'] au coût total minimal. Actions facultatives (chacune exécutable 1 fois) : "
                "1) 'lint' (cost=1, add=['linted']), "
                "2) 'unit' (cost=2, after=['lint'], requires=['linted'], add=['tested']), "
                "3) 'fast_deploy' (cost=2, after=['unit'], requires=['tested'], add=['deployed']), "
                "4) 'hotfix_deploy' (cost=9, add=['deployed']), "
                "5) 'manual_qa' (cost=4, after=['lint'], requires=['linted'], add=['tested']). "
                "Donne le coût minimal optimal et la suite d'actions."
            ),
            "reference_contract": {
                "initial": [],
                "events": [
                    {"id": "lint", "after": [], "requires": [], "forbids": [], "add": ["linted"], "remove": [], "cost": 1},
                    {"id": "unit", "after": ["lint"], "requires": ["linted"], "forbids": [], "add": ["tested"], "remove": [], "cost": 2},
                    {"id": "fast_deploy", "after": ["unit"], "requires": ["tested"], "forbids": [], "add": ["deployed"], "remove": [], "cost": 2},
                    {"id": "hotfix_deploy", "after": [], "requires": [], "forbids": [], "add": ["deployed"], "remove": [], "cost": 9},
                    {"id": "manual_qa", "after": ["lint"], "requires": ["linted"], "forbids": [], "add": ["tested"], "remove": [], "cost": 4},
                ],
                "goals": ["deployed"],
            },
        },
    ]

    pilot_rows = []
    for sc in scenarios:
        ref_out = local_deterministic_tools.evaluate_contract_replay(sc["reference_contract"], mode=sc["mode"], budget=512)
        p = OllamaNativeProvider(
            model=model, timeout=360, max_tokens=6144, num_ctx=16384,
            task_profile="agent_text",
            keep_alive=ollama_native.default_keep_alive(model, station_rtx=True),
            priority="background",
            think=ollama_native.resolve_model_thinking_level(model, difficulty=2, prompt_kind="json_generic", station_rtx=True),
            coordination_state_root=state_dir,
        )
        t0 = time.monotonic()
        prompt = (
            "Réponds STRICTEMENT en JSON avec deux clés : "
            '{"verdict_direct": str ou int (statut pour search, coût minimal entier pour plan), '
            '"contract": {"initial": [...], "events": [...], "goals": [...]}}.\n'
            "Pour contract, chaque événement a les clés id, after, requires, forbids, add, remove"
            + (" et cost (entier)" if sc["mode"] == "plan" else "") + ".\n\n"
            + sc["narrative"]
        )
        raw = p.complete(system="Tu es un agent TEL99 de raisonnement formel strict. Retourne uniquement du JSON valide.", prompt=prompt, response_format="json")
        dt = round(time.monotonic() - t0, 2)
        try:
            parsed = json.loads(local_deterministic_tools.extract_clean_json(raw))
        except Exception:
            parsed = {}
        direct_val = parsed.get("verdict_direct")
        model_contract = parsed.get("contract")
        solver_out = (
            local_deterministic_tools.evaluate_contract_replay(model_contract, mode=sc["mode"], budget=512)
            if isinstance(model_contract, dict)
            else {"status": "invalid", "error": "missing_contract"}
        )
        if sc["mode"] == "search":
            expected = ref_out.get("status")
            direct_ok = str(direct_val).strip().lower() == str(expected).lower()
            solver_ok = solver_out.get("status") == expected
        else:
            expected = ref_out.get("cost")
            direct_ok = (type(direct_val) is int and direct_val == expected)
            solver_ok = (solver_out.get("status") == "optimal" and solver_out.get("cost") == expected)
        row = {
            "id": sc["id"],
            "mode": sc["mode"],
            "expected": expected,
            "llm_direct": direct_val,
            "llm_direct_ok": direct_ok,
            "solver_status": solver_out.get("status"),
            "solver_cost": solver_out.get("cost"),
            "solver_explored": solver_out.get("explored"),
            "llm_plus_solver_ok": solver_ok,
            "seconds": dt,
        }
        pilot_rows.append(row)
        print(f"[contract_replay] {sc['id']} expected={expected} direct_ok={direct_ok} solver_ok={solver_ok} dt={dt}s", flush=True)
    return {
        "model": model,
        "direct_passed": sum(1 for r in pilot_rows if r["llm_direct_ok"]),
        "solver_passed": sum(1 for r in pilot_rows if r["llm_plus_solver_ok"]),
        "total": len(pilot_rows),
        "results": pilot_rows,
    }


def check_live_inference_safe() -> tuple[bool, str]:
    """Fail-closed check ensuring zero conflict with active nocturnal service or inference leases."""
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "is-active", "tel99-academy-nuit-v2"],
            capture_output=True, text=True, timeout=3, check=False,
        )
        if proc.stdout.strip() == "active":
            return False, "tel99-academy-nuit-v2.service is still active; wait for session boundary"
    except OSError:
        pass
    ready, reason = runner.check_bwrap_sandbox_ready()
    if not ready:
        return False, f"bwrap unavailable: {reason}"
    eng = ide_coordination.probe_local_engines()
    if int(eng.get("active_inference_leases_count") or 0) > 0:
        return False, "active local inference lease detected"
    return True, "safe"


def verify_frozen_codex_seals() -> dict:
    """Verify cryptographic integrity of Codex's 20 frozen unseen cases before running reception."""
    card_path = ROOT / "docs" / "agents" / "verification" / "intellectual_evolution" / "curriculum.md"
    manifest_path = ROOT / "docs" / "agents" / "verification" / "intellectual_evolution" / "manifeste.json"
    live = protocol.manifest(card_path)
    pinned = json.loads(manifest_path.read_text(encoding="utf-8"))
    mismatches = [
        k for k in ("cases_source_sha256", "curriculum_sha256", "academy_calibration_sha256", "benchmark_split_sha256")
        if live.get(k) != pinned.get(k)
    ]
    return {
        "ok": len(mismatches) == 0,
        "frozen_case_count": len(frozen_cases.task_ids()),
        "mismatches": mismatches,
    }


def run_reception(
    *,
    output_dir: Path,
    model: str = "qwen4:35b-a3b-q4_K_M",
    second_model: str = "gemma4:26b-a4b-it-qat",
    llamacpp_model: str = "Inkling-2-Mini-UD-IQ3_XXS.gguf",
    codex_limit: int = 20,
    dry_run: bool = False,
) -> dict:
    os.environ["TEL99_STATION_RTX"] = "1"
    os.environ["TEL99_BWRAP_SANDBOX"] = "1"
    seals = verify_frozen_codex_seals()
    if not seals["ok"]:
        raise RuntimeError(f"Frozen Codex oracle seal mismatch: {seals['mismatches']}")

    safe, safe_reason = check_live_inference_safe()
    panel = provider_router.resolve_diverse_panel_for_roles(["development", "security", "market_data"])
    llamacpp_inv = ollama_native.discover_local_llamacpp_engine()
    if dry_run:
        return {
            "dry_run": True,
            "live_inference_safe_now": safe,
            "live_inference_reason": safe_reason,
            "temps": _read_temps_safe(),
            "frozen_codex_seals": seals,
            "codex_cases_planned": list(frozen_cases.task_ids())[:codex_limit],
            "second_model_cross_family": second_model,
            "llamacpp_inventory": llamacpp_inv,
            "rtx_diverse_panel": panel,
            "next_command_after_boundary": (
                f"TEL99_STATION_RTX=1 TEL99_BWRAP_SANDBOX=1 python3 -B "
                f"scripts/agents/automation/run_rtx_live_ab_reception.py --output-dir {output_dir}"
            ),
        }

    if not safe:
        raise RuntimeError(f"REFUSED_LIVE_INFERENCE: {safe_reason}")

    output_dir.mkdir(parents=True, exist_ok=True)
    state_dir = output_dir / "isolated_state"
    worker = clw.ContinuousLearningWorker(state_dir)
    started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    report: dict = {
        "schema_version": 2,
        "started_at": started_at,
        "model": model,
        "second_model": second_model,
        "llamacpp_model": llamacpp_model,
        "temps_start": _read_temps_safe(),
        "frozen_codex_seals": seals,
        "rtx_diverse_panel": panel,
        "llamacpp_inventory": llamacpp_inv,
    }
    _save_checkpoint(output_dir, report)

    # BLOCK 1: Codex 20 frozen unseen cases on primary model (zero oracle modifications!)
    print("=== BLOCK 1: CODEX 20 FROZEN UNSEEN BENCHMARK (PRIMARY) ===", flush=True)
    report["codex_20_unseen"] = _run_codex_suite(
        case_ids=list(frozen_cases.task_ids())[:codex_limit],
        model=model,
        state_dir=state_dir,
        label="codex20-qwen4",
    )
    report["temps_after_block1"] = _read_temps_safe()
    _save_checkpoint(output_dir, report)

    # BLOCK 2: Cross-family transfer on distinct architecture (gemma4:26b-a4b-it-qat, 5 domains)
    print("=== BLOCK 2: CROSS-FAMILY TRANSFER (GEMMA4 5 DOMAINS) ===", flush=True)
    cross_ids = [cid for cid in frozen_cases.task_ids() if cid.endswith("/a")]
    report["codex_cross_family_gemma4"] = _run_codex_suite(
        case_ids=cross_ids,
        model=second_model,
        state_dir=state_dir,
        label="codex5-gemma4",
    )
    report["temps_after_block2"] = _read_temps_safe()
    _save_checkpoint(output_dir, report)

    # BLOCK 3: Live Night-Session Remediation + L1-L3 Adaptive + Multi-Model Diverse Critique (Cryptographic A/B parity)
    print("=== BLOCK 3: ACADEMY REMEDIATION, L1-L3 ESCALATION & MULTI-MODEL CRITIQUE ===", flush=True)

    def _call(role: str, prompt: str, *, model: str = model) -> clw._OllamaReply:
        cfg = academy_night_rtx.classify_academy_prompt(prompt, model=model, role=role, state_root=state_dir)
        p = OllamaNativeProvider(
            model=model,
            timeout=cfg["timeout"],
            max_tokens=cfg["max_tokens"],
            num_ctx=cfg["num_ctx"],
            num_thread=cfg["num_thread"],
            task_profile=cfg["task_profile"],
            keep_alive="0s",
            priority="background",
            think=cfg["think"],
            coordination_state_root=state_dir,
        )
        out = p.complete(
            system=(
                f"Tu es {role}, agent TEL99 autonome. "
                "Respecte strictement le contrat demande. "
                "Pour le code, retourne uniquement le code complet."
            ),
            prompt=prompt,
            response_format=cfg["response_format"],
        )
        meta = dict(p.last_metadata or {})
        if meta.get("done_reason") != "stop" or meta.get("thinking_incomplete") or not out.strip():
            raise RuntimeError(f"Generation incomplete : {meta}")
        return clw._OllamaReply(
            out,
            model,
            request_settings_sha256=getattr(p, "last_request_settings_sha256", None),
        )

    def _critic(c_role: str, prompt: str, *, exclude_model: str | None = None) -> clw._OllamaReply:
        fam_ex = (provider_router.model_family_for(exclude_model),) if exclude_model else ()
        c_mdl, _ = provider_router.resolve_local_model_for_role(
            c_role, kind="review", exclude=(exclude_model,) if exclude_model else (), exclude_families=fam_ex, fallback_model=model
        )
        return _call(c_role, prompt, model=c_mdl or model)

    academy_slots = [
        ("tel99-security", "test_repair", 1),
        ("tel99-cloud", "test_repair", 1),
        ("tel99-coordination", "plan", 1),
        ("tel99-analyst", "evidence", 1),
        ("tel99-dev", "plan", 2),
        ("tel99-dev", "transfer", 2),
        ("tel99-verifier", "audit", 3),
    ]
    academy_proofs = []
    for role_s, fam_s, lvl_s in academy_slots:
        t0 = time.monotonic()
        cyc = worker.run_pedagogical_learning_cycle(
            model_call=_call, pinned_model_call=_call, critic_model_call=_critic,
            role=role_s, family=fam_s, difficulty_level=lvl_s,
        )
        row = dict(cyc["pedagogical_cycle"])
        row["request_parity"] = cyc.get("request_parity")
        row["wall_seconds"] = round(time.monotonic() - t0, 2)
        academy_proofs.append(row)
        print(
            f"[academy] {role_s:18s} {fam_s:11s} L{lvl_s} parity={row['request_parity']} "
            f"A={row['control_ok']} B={row['assisted_ok']} gain={row['observed_gain']} "
            f"reg={row['regression']} err={row['transport_errors']} diverse={row['model_diversity_achieved']} "
            f"critic={row['critic_model']} dt={row['wall_seconds']}s",
            flush=True,
        )
    report["academy_remediation_proofs"] = academy_proofs
    report["academy_test_repair_proof"] = academy_proofs[0]
    report["academy_l2_adaptive_proof"] = academy_proofs[4]
    report["temps_after_block3"] = _read_temps_safe()
    _save_checkpoint(output_dir, report)

    # BLOCK 4: Live Closed-Loop Evolution (Real HALO Bubblewrap+Mutation, 4D Retention, Deterministic Contract Replay)
    print("=== BLOCK 4: LIVE HALO, 4D RETENTION & CONTRACT_REPLAY PILOT ===", flush=True)
    flib = metacognition.FailureLibrary(worker.learning_dir, memory_root=worker.memory_root)
    real_f = flib.record_failure(
        project="tel99-academy",
        mission_id="live-reception-halo",
        category="PROGRAMMING_ERROR",
        context_summary="Unbounded/bool input accepted in manifest parser",
        cause="parse_limit accepted bool True as integer 1 and negative values instead of raising ValueError",
        cause_confirmed=True,
        evidence="isinstance(True, int) is True in Python",
        validated_solution="Check type(x) is not int or x < 1 or x > upper before returning",
        preventive_measure="Toujours rejeter bool avant int et vérifier les bornes inclusives strictes.",
        model=model,
        role="tel99-dev",
        verified_by_oracle=True,
        promote_to_memory=False,
    )
    live_halo = evolution_lab.synthesize_and_verify_halo_from_failure(
        failure_record=real_f,
        state_root=worker.learning_dir,
        model_call=lambda r, p: _call(r, p, model=model),
        require_mutation_kill=True,
    )
    print(f"[halo] ok={live_halo.get('ok')} scope={live_halo.get('halo_scope')} baseline_red={live_halo.get('baseline_red')} mut={live_halo.get('mutation_check')}", flush=True)

    # Live 4D Retention check on isolated state (promote a verified procedure, set due_at_ts=1.0, test autonomous + L2 generalization)
    ret_state = output_dir / "isolated_retention_state"
    ret_worker = clw.ContinuousLearningWorker(ret_state)
    MemoryStore(ret_worker.memory_root).record(Entry(
        id="academy-plan-plan-method-v3",
        project=COMMON_PROJECT,
        kind="procedure",
        title="Méthode vérifiée plan (plan-method-v3)",
        body=ret_worker._load_reserved_method("plan"),
        tags=("method", "plan", "academy-verified"),
        author="tel99-coordination",
        verified=True,
        verified_by="independent-live-reception",
        confidence=0.9,
    ), actor="live-reception")
    ret_worker._schedule_retention_checks(
        role="tel99-coordination", family="plan", method_version="plan-method-v3",
        method_sha256="live", base_seed=20269901, difficulty_level=1,
        promoted_memory_id="academy-plan-plan-method-v3",
    )
    sched_p = ret_worker.learning_dir / "retention_schedule.json"
    sched_d = json.loads(sched_p.read_text(encoding="utf-8"))
    sched_d["items"][0]["due_at_ts"] = 1.0
    sched_p.write_text(json.dumps(sched_d, indent=2), encoding="utf-8")
    live_ret = ret_worker._run_due_retention_check(
        model_call=_call, pinned_model_call=_call, test_generalization=True,
    )
    rc_live = (live_ret or {}).get("retention_check") or {}
    print(
        f"[retention4D] status={rc_live.get('status')} mode={rc_live.get('retention_mode')} "
        f"auto={rc_live.get('autonomous_retention_ok')} hit={rc_live.get('memory_retrieval_hit')} "
        f"mem_ok={rc_live.get('memory_assisted_ok')} gen_L2={rc_live.get('zero_hint_generalization_ok')}",
        flush=True,
    )

    # Live Deterministic Contract Reasoning pilot
    contract_pilot = _run_contract_replay_pilot(model=model, state_dir=state_dir)

    report["live_evolution_proofs"] = {
        "halo": live_halo,
        "retention_4d": rc_live,
        "contract_replay_pilot": contract_pilot,
    }
    report["temps_after_block4"] = _read_temps_safe()
    _save_checkpoint(output_dir, report)

    # BLOCK 5: Live llama.cpp (LlamaCppNativeProvider) RTX Proof on distinct architecture (Inkling-2-Mini)
    print("=== BLOCK 5: LIVE LLAMA.CPP (INKLING-2-MINI) RTX VERIFICATION ===", flush=True)
    llamacpp_proof: dict = {"executed": False}
    if llamacpp_inv.get("available") and ollama_native.resolve_local_gguf_path(llamacpp_model) is not None:
        t0 = time.monotonic()
        try:
            lp = LlamaCppNativeProvider(
                model=llamacpp_model,
                timeout=180,
                max_tokens=1024,
                num_ctx=16384,
                task_profile="agent_text",
                ephemeral_server=True,
                coordination_state_root=state_dir,
                priority="background",
            )
            sample_cid = "audit/a"
            raw_l = lp.complete(
                system="You are an autonomous TEL99 agent. Follow the exact contract strictly and return only valid JSON.",
                prompt=frozen_cases.prompt(sample_cid),
                response_format="json",
            )
            gr_l = frozen_cases.grade(sample_cid, raw_l)
            llamacpp_proof = {
                "executed": True,
                "model": llamacpp_model,
                "case_id": sample_cid,
                "ok": bool(gr_l.get("ok")),
                "failed_checks": list(gr_l.get("failed") or []),
                "seconds": round(time.monotonic() - t0, 2),
                "request_settings_sha256": lp.last_request_settings_sha256,
                "metadata": dict(lp.last_metadata),
                "persisted_tok_per_sec": ollama_native.get_measured_tok_per_sec(llamacpp_model, state_root=state_dir),
            }
        except Exception as exc:
            llamacpp_proof = {
                "executed": True,
                "model": llamacpp_model,
                "ok": False,
                "error": f"{type(exc).__name__}: {str(exc)[:180]}",
                "seconds": round(time.monotonic() - t0, 2),
            }
        print(f"[llama.cpp] {llamacpp_model} ok={llamacpp_proof.get('ok')} tok/s={llamacpp_proof.get('persisted_tok_per_sec')} dt={llamacpp_proof.get('seconds')}s", flush=True)
    else:
        llamacpp_proof = {"executed": False, "reason": "launcher_or_gguf_not_found"}

    report["llamacpp_live_proof"] = llamacpp_proof
    report["generated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    report["temps_end"] = _read_temps_safe()
    report["measured_throughput_store"] = (
        json.loads((state_dir / "learning" / "model_throughput.json").read_text(encoding="utf-8"))
        if (state_dir / "learning" / "model_throughput.json").is_file()
        else {}
    )
    _save_checkpoint(output_dir, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path.home() / "station-ia" / "rapports" / ("reception-max-intel-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
    parser.add_argument("--model", default="qwen4:35b-a3b-q4_K_M")
    parser.add_argument("--second-model", default="gemma4:26b-a4b-it-qat")
    parser.add_argument("--llamacpp-model", default="Inkling-2-Mini-UD-IQ3_XXS.gguf")
    parser.add_argument("--codex-limit", type=int, default=20)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    out = run_reception(
        output_dir=args.output_dir,
        model=args.model,
        second_model=args.second_model,
        llamacpp_model=args.llamacpp_model,
        codex_limit=args.codex_limit,
        dry_run=args.dry_run,
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
