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
    ide_coordination,
    intellectual_evaluation as ie,
    ollama_native,
    provider_router,
)
from scripts.agents.automation.ollama_native import OllamaNativeProvider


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
    if dry_run:
        return {
            "dry_run": True,
            "live_inference_safe_now": safe,
            "live_inference_reason": safe_reason,
            "frozen_codex_seals": seals,
            "codex_cases_planned": list(frozen_cases.task_ids())[:codex_limit],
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

    # 1. Run frozen Codex 20-case unseen benchmark (zero oracle modifications!)
    codex_results: list[dict] = []
    for cid in list(frozen_cases.task_ids())[:codex_limit]:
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
        raw = provider.complete(
            system="You are an autonomous TEL99 agent. Follow the exact contract strictly.",
            prompt=prompt,
            response_format=None if is_code else "json",
        )
        grade = frozen_cases.grade(cid, raw)
        codex_results.append({
            "case_id": cid,
            "family": fam,
            "model": model,
            "ok": bool(grade.get("ok")),
            "failed_checks": grade.get("failed_checks") or [],
            "seconds": round(time.monotonic() - t0, 2),
            "request_params": dict(provider.last_request_params),
            "budget": dict(cfg["budget"]),
            "metadata": dict(provider.last_metadata),
        })

    # 2. Run 1 live Academy test_repair + 1 L2 adaptive slot verifying auto-tuned budget & multi-model critique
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
        out = p.complete(system=f"Tu es {role}, agent TEL99 autonome.", prompt=prompt, response_format=cfg["response_format"])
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

    tr_cycle = worker.run_pedagogical_learning_cycle(
        model_call=_call, pinned_model_call=_call, critic_model_call=_critic,
        role="tel99-security", family="test_repair", difficulty_level=1,
    )
    l2_cycle = worker.run_pedagogical_learning_cycle(
        model_call=_call, pinned_model_call=_call, critic_model_call=_critic,
        role="tel99-dev", family="plan", difficulty_level=2,
    )

    passed = sum(1 for r in codex_results if r["ok"])
    report = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "model": model,
        "frozen_codex_seals": seals,
        "codex_20_unseen": {
            "passed": passed,
            "total": len(codex_results),
            "rate": round(passed / max(1, len(codex_results)), 4),
            "results": codex_results,
        },
        "academy_test_repair_proof": tr_cycle["pedagogical_cycle"],
        "academy_l2_adaptive_proof": l2_cycle["pedagogical_cycle"],
        "rtx_diverse_panel": panel,
    }
    (output_dir / "reception_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path.home() / "station-ia" / "rapports" / ("reception-max-intel-" + datetime.now().strftime("%Y%m%d-%H%M%S")))
    parser.add_argument("--model", default="qwen4:35b-a3b-q4_K_M")
    parser.add_argument("--codex-limit", type=int, default=20)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    out = run_reception(output_dir=args.output_dir, model=args.model, codex_limit=args.codex_limit, dry_run=args.dry_run)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
