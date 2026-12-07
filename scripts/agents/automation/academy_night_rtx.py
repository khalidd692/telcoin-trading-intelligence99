#!/usr/bin/env python3
"""TEL99 RTX 5060 Ti Nocturnal Adaptive Academy Runner (v3 — drop-in successor to academy-nuit.py).

Install/swap ONLY at a safe session boundary (NEVER while tel99-academy-nuit-v2 is active).
Fixes all live defects observed in academy-nuit-20261206-{020602,022801}:
- Substring test_repair detection (handles 'Dossier XXXXXXX.' prefix -> 12,288 tokens & academy_test_repair).
- True cross-family critic diversity via provider_router (producer != critic family when installed).
- Adaptive L1 -> L4 mastery escalation (adaptive=True) instead of repeating mastered L1 slots.
- Live 4-dimension J+1/J+7 retention verification (run_due_retention=True) testing real MemoryStore recall.
- Closed Critique -> Challenger -> Rejection-Memory loop.
- Preserves ALL guardrails: Bubblewrap fail-closed, thermal watchdog, exclusive CAS inference lease, no sudo.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agents.automation import (
    autonomous_project_runner as runner,
    continuous_learning_worker as clw,
    local_deterministic_tools as tools,
    night_service_runner as thermal,
    ollama_native,
    provider_router,
)
from scripts.agents.automation.ollama_native import (
    ACADEMY_CRITIQUE_SCHEMA as CRITIQUE_SCHEMA,
    ACADEMY_RESERVED_SCHEMA as RESERVED_SCHEMA,
    OllamaNativeProvider,
)


def classify_academy_prompt(
    prompt: str,
    *,
    model: str = "qwen4:35b-a3b-q4_K_M",
    role: str = "",
    difficulty_level: int | None = None,
    state_root: Path | None = None,
    available_memory_mib: float | None = None,
    measured_tok_per_sec: float | None = None,
    model_is_resident: bool | None = None,
) -> dict:
    """Classify an Academy prompt after peeling wrappers and compute a difficulty-adapted budget via ollama_native."""
    return ollama_native.plan_academy_inference_budget(
        prompt,
        model=model,
        role=role,
        difficulty_level=difficulty_level,
        state_root=state_root,
        available_memory_mib=available_memory_mib,
        measured_tok_per_sec=measured_tok_per_sec,
        model_is_resident=model_is_resident,
    )


def run_session(
    *,
    state_dir: Path,
    report_dir: Path,
    remaining_seconds: int,
    max_cycles: int,
    default_model: str = "qwen4:35b-a3b-q4_K_M",
    adaptive: bool = True,
    run_due_retention: bool = True,
    orchestrated: bool = False,
    dry_run: bool = False,
) -> dict:
    os.environ.setdefault("TEL99_STATION_RTX", "1")
    os.environ.setdefault("TEL99_BWRAP_SANDBOX", "1")

    ready, reason = runner.check_bwrap_sandbox_ready()
    if not ready:
        raise RuntimeError(f"Bubblewrap sandbox unavailable: {reason}")

    if dry_run:
        panel = provider_router.resolve_diverse_panel_for_roles(["development", "evaluation", "market_data"])
        sample_l1 = classify_academy_prompt(
            "Dossier 1234567. Return only a complete Python unittest module importing validate_manifest from main.",
            model=default_model,
            role="tel99-security",
            state_root=state_dir,
        )
        sample_l4 = classify_academy_prompt(
            "Dossier 7654321. Return only a complete Python unittest module importing SlidingWindowLimiter from main.",
            model=default_model,
            role="tel99-security",
            state_root=state_dir,
        )
        sample_critique = classify_academy_prompt(
            'Réponds STRICTEMENT en JSON RFC 8259 valide avec {"verdict": "PASS", "causal_axis": "none", ...}\n'
            "Production à évaluer :\nReturn only a complete Python unittest module importing validate_manifest from main.",
            model=default_model,
            role="tel99-evaluation",
            state_root=state_dir,
        )
        return {
            "dry_run": True,
            "bwrap_ready": True,
            "test_repair_l1_budget": {k: v for k, v in sample_l1.items() if k != "response_format"},
            "test_repair_l4_budget": {k: v for k, v in sample_l4.items() if k != "response_format"},
            "critique_isolation_budget": {k: v for k, v in sample_critique.items() if k != "response_format"},
            "diverse_panel_preview": panel,
            "adaptive": adaptive,
            "run_due_retention": run_due_retention,
            "orchestrated": orchestrated,
            "orchestration_targets": dict(clw.ORCHESTRATION_CATEGORY_TARGETS),
        }

    report_dir.mkdir(parents=True, exist_ok=True)
    worker = clw.ContinuousLearningWorker(state_dir)
    deadline = time.monotonic() + int(remaining_seconds)
    stop_event = threading.Event()

    def log(name: str, data: dict) -> None:
        with (report_dir / name).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, default=str) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def watchdog() -> None:
        failures = 0
        while not stop_event.is_set():
            try:
                cpu, gpu = thermal.read_temps()
                failures = 0
                log("temperatures.jsonl", {"at": datetime.now().isoformat(), "cpu": cpu, "gpu": gpu})
                if cpu >= thermal.CPU_MAX_C or gpu >= thermal.GPU_MAX_C:
                    print("ARRET THERMIQUE", cpu, gpu, flush=True)
                    os.kill(os.getpid(), signal.SIGTERM)
                    return
            except Exception as exc:
                failures += 1
                if failures >= 2:
                    print("CAPTEUR INDISPONIBLE", str(exc), flush=True)
                    os.kill(os.getpid(), signal.SIGTERM)
                    return
            stop_event.wait(5.0)

    threading.Thread(target=watchdog, daemon=True).start()

    def guard() -> tuple[bool, str]:
        return worker.can_run_background(probe_engines=False)

    def _invoke(role: str, prompt: str, *, model: str) -> clw._OllamaReply:
        tools.bounded_timeout(1)
        allowed, why = worker.can_run_background()
        if not allowed:
            raise tools.SessionYielded(why)
        cfg = classify_academy_prompt(prompt, model=model, role=role, state_root=state_dir)
        provider = OllamaNativeProvider(
            model=model,
            timeout=cfg["timeout"],
            max_tokens=cfg["max_tokens"],
            num_ctx=cfg["num_ctx"],
            num_thread=cfg["num_thread"],
            task_profile=cfg["task_profile"],
            keep_alive=cfg.get("keep_alive") or ollama_native.default_keep_alive(model, station_rtx=True),
            priority="background",
            think=cfg["think"],
            coordination_state_root=state_dir,
        )
        try:
            answer = provider.complete(
                system=(
                    f"Tu es {role}, agent TEL99 autonome. "
                    "Respecte strictement le contrat demande. "
                    "Distingue faits, hypotheses et preuves. "
                    "Pour le code, retourne uniquement le code complet."
                ),
                prompt=prompt,
                response_format=cfg["response_format"],
            )
            meta = dict(provider.last_metadata)
            log(
                "inferences.jsonl",
                {
                    "role": role,
                    "model": model,
                    "cfg": {k: v for k, v in cfg.items() if k != "response_format"},
                    "request_params": dict(provider.last_request_params),
                    "metadata": meta,
                },
            )
            if meta.get("done_reason") != "stop" or meta.get("thinking_incomplete") or not answer.strip():
                raise RuntimeError(f"Generation incomplete : {meta}")
            return clw._OllamaReply(
                answer,
                model,
                request_settings_sha256=getattr(provider, "last_request_settings_sha256", None),
            )
        except Exception as exc:
            log(
                "erreurs.jsonl",
                {
                    "role": role,
                    "model": model,
                    "error": str(exc),
                    "request_params": dict(provider.last_request_params),
                    "metadata": provider.last_metadata,
                },
            )
            raise

    def producer_call(role: str, prompt: str, *, model: str | None = None) -> clw._OllamaReply:
        if model:
            return _invoke(role, prompt, model=model)
        routed, _ = provider_router.resolve_local_model_for_role(role, fallback_model=default_model)
        return _invoke(role, prompt, model=routed or default_model)

    def critic_call(critic_role: str, prompt: str, *, exclude_model: str | None = None) -> clw._OllamaReply:
        excl_fam = (provider_router.model_family_for(exclude_model),) if exclude_model else ()
        excl_m = (exclude_model,) if exclude_model else ()
        routed, _ = provider_router.resolve_local_model_for_role(
            critic_role,
            kind="review",
            exclude=excl_m,
            exclude_families=excl_fam,
            fallback_model=default_model,
        )
        return _invoke(critic_role, prompt, model=routed or default_model)

    if orchestrated:
        from scripts.agents.automation import publish_status_report as psr
        try:
            snap = psr.build_status_report(state_root=state_dir, probe_live=False)
        except Exception:
            snap = {}
        try:
            res = worker.run_autonomous_session(
                authorized_snapshot=snap,
                max_minutes=max(1.0, float(remaining_seconds) / 60.0),
                max_initiatives=max(1, min(12, int(max_cycles))),
                trigger="academy_v3_orchestrated",
                model_call=producer_call,
                pinned_model_call=producer_call,
                critic_model_call=critic_call,
                academy_v3_adaptive=adaptive,
                probe_engines=True,
                build_queued_projects=True,
                stop_at=deadline,
            )
            log("orchestrated_session.json", res)
            return {
                "orchestrated": True,
                "report_dir": str(report_dir),
                "orchestration_targets": dict(clw.ORCHESTRATION_CATEGORY_TARGETS),
                **res,
            }
        finally:
            stop_event.set()

    cycles = gains = competences = regressions = errors = diverse_critiques = 0
    try:
        while time.monotonic() < deadline and cycles < int(max_cycles):
            allowed, why = worker.can_run_background()
            if not allowed:
                if why in ("stopped_by_owner", "paused_by_owner"):
                    print("SESSION SUSPENDUE :", why, flush=True)
                    break
                time.sleep(30)
                continue
            try:
                with tools.session_deadline(deadline, guard=guard, enforce_wall_clock=True):
                    result = worker.run_pedagogical_learning_cycle(
                        model_call=producer_call,
                        pinned_model_call=producer_call,
                        critic_model_call=critic_call,
                        adaptive=adaptive,
                        run_due_retention=run_due_retention,
                    )
                row = result["pedagogical_cycle"]
                cycles += 1
                gains += bool(row.get("observed_gain"))
                competences += bool(row.get("already_competent"))
                regressions += bool(row.get("regression"))
                diverse_critiques += bool(row.get("model_diversity_achieved"))
                log("cycles.jsonl", row)
                print(
                    f"CYCLE {cycles} {row['role']} {row['family']} L{row.get('difficulty_level', 1)} "
                    f"GAIN={row.get('observed_gain')} COMP={row.get('already_competent')} "
                    f"REG={row.get('regression')} DIVERSE={row.get('model_diversity_achieved')}",
                    flush=True,
                )
                if row.get("transport_errors") or row.get("causal_diagnosis") == "infra":
                    errors += 1
                    time.sleep(60)
                else:
                    errors = 0
                if errors >= 3:
                    break
            except tools.SessionDeadlineReached:
                break
            except tools.SessionYielded:
                time.sleep(30)
            except Exception as exc:
                errors += 1
                log("erreurs.jsonl", {"error": str(exc)})
                if errors >= 3:
                    break
                time.sleep(60)
            summary = {
                "cycles": cycles,
                "gains_observes": gains,
                "competences_existantes": competences,
                "regressions": regressions,
                "critiques_multi_modeles": diverse_critiques,
                "erreurs_consecutives": errors,
            }
            (report_dir / "bilan.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    finally:
        stop_event.set()

    return {
        "cycles": cycles,
        "gains_observes": gains,
        "competences_existantes": competences,
        "regressions": regressions,
        "critiques_multi_modeles": diverse_critiques,
        "report_dir": str(report_dir),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=Path.home() / "station-ia" / "academy-candidat-rtx")
    parser.add_argument("--report-dir", type=Path, default=None)
    parser.add_argument("--remaining", type=int, default=int(os.environ.get("ACADEMY_REMAINING", "14400")))
    parser.add_argument("--cycles", type=int, default=int(os.environ.get("ACADEMY_CYCLES", "80")))
    parser.add_argument("--model", default="qwen4:35b-a3b-q4_K_M")
    parser.add_argument("--no-adaptive", action="store_true")
    parser.add_argument("--no-retention", action="store_true")
    parser.add_argument("--orchestrated", action="store_true", help="Run via ContinuousLearningWorker 40/30/15/10/5 orchestration with Academy V3 callbacks")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    rep = args.report_dir or (Path.home() / "station-ia" / "rapports" / ("academy-nuit-v3-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
    out = run_session(
        state_dir=args.state_dir,
        report_dir=rep,
        remaining_seconds=args.remaining,
        max_cycles=args.cycles,
        default_model=args.model,
        adaptive=not args.no_adaptive,
        run_due_retention=not args.no_retention,
        orchestrated=args.orchestrated,
        dry_run=args.dry_run,
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
