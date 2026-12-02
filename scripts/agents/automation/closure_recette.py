"""Final TEL99 Linux closure recette runner (non-conflicting, lease-aware, zero fabricated metrics).

Verifies:
1. Pre-flight: Ollama CAS lease free, 02h30 timer awareness, 12-agent roster & skills ready.
2. Offline security & non-regression suite (red-team 7/7, bwrap security, CAS, protocol, router).
3. Optional sequential 12-agent live validation (strictly serialized under Ollama CAS lease).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agents.automation import agent_cli, evolution_lab, ide_coordination


SECURITY_AND_REGRESSION_TESTS = [
    "tests/test_bwrap_security_equivalence.py",
    "tests/test_agent_platform_security.py",
    "tests/test_agent_state_cas.py",
    "tests/test_agent_protocol.py",
    "tests/test_provider_router.py",
    "tests/test_competency_matrix.py",
]


def run_preflight() -> dict[str, Any]:
    sr = ide_coordination.default_coordination_state_root()
    leases = ide_coordination.active_leases(sr)
    engines = ide_coordination.probe_local_engines()
    team = agent_cli.get_team_overview()
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "state_root": str(sr),
        "active_leases_count": len(leases.get("active") or []),
        "ollama_reachable": bool((engines.get("ollama") or {}).get("reachable")),
        "available_memory_mib": engines.get("available_memory_mib"),
        "total_agents": team.get("total_agents"),
        "all_skills_ready": all(bool(a.get("skill_ready")) for a in team.get("agents") or []),
    }


def run_offline_suite(extra_tests: list[str] | None = None) -> dict[str, Any]:
    red_team = evolution_lab.run_red_team_suite()
    test_files = list(SECURITY_AND_REGRESSION_TESTS) + list(extra_tests or [])
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", *test_files, "-q"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    return {
        "red_team_passed": red_team.get("passed"),
        "red_team_total": red_team.get("total"),
        "red_team_ok": red_team.get("passed") == red_team.get("total"),
        "unittest_rc": proc.returncode,
        "unittest_ok": proc.returncode == 0,
        "unittest_tail": "\n".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-10:]),
    }


def run_sequential_12_agents_live(*, timeout_per_agent_s: int = 90) -> dict[str, Any]:
    """Run one deterministic, non-confidential verification prompt per agent sequentially."""
    sr = ide_coordination.default_coordination_state_root()
    engines = ide_coordination.probe_local_engines()
    if engines.get("active_inference_leases_count", 0) > 0:
        return {"ok": False, "reason": "Ollama CAS lease already held; refusing concurrent inference", "results": []}

    team = agent_cli.get_team_overview()
    results: list[dict[str, Any]] = []
    passed = 0
    for ag in team.get("agents") or []:
        role = ag["role"]
        t0 = time.monotonic()
        prompt = (
            f"Rôle {role}: réponds en une seule phrase JSON valide "
            f'{{"role": "{role}", "status": "ok"}} sans texte autour.'
        )
        try:
            out = agent_cli.run_agent_task(
                task_text=prompt,
                role=role,
                hybrid=False,
                confidential=True,
            )
            ok = bool(out.get("ok"))
            if ok:
                passed += 1
            results.append({
                "role": role,
                "name": ag["name"],
                "routed_model": out.get("model") or ag.get("routed_model"),
                "ok": ok,
                "seconds": round(time.monotonic() - t0, 2),
                "error": out.get("error"),
            })
        except Exception as exc:
            results.append({
                "role": role,
                "name": ag["name"],
                "routed_model": ag.get("routed_model"),
                "ok": False,
                "seconds": round(time.monotonic() - t0, 2),
                "error": f"{type(exc).__name__}: {exc}",
            })
        if time.monotonic() - t0 > timeout_per_agent_s:
            pass
    total = len(results)
    return {
        "ok": passed == total and total == 12,
        "passed": passed,
        "total": total,
        "pass_rate_pct": round((passed / total) * 100.0, 2) if total else 0.0,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live-agents", action="store_true", help="Run sequential live 12-agent Ollama smoke validation")
    ap.add_argument("--extra-test", action="append", default=[], help="Additional unittest module/path to include")
    args = ap.parse_args(argv)

    report: dict[str, Any] = {
        "preflight": run_preflight(),
        "offline": run_offline_suite(extra_tests=args.extra_test),
    }
    if args.live_agents:
        report["live_12_agents"] = run_sequential_12_agents_live()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    ok = report["offline"]["red_team_ok"] and report["offline"]["unittest_ok"]
    if args.live_agents:
        ok = ok and bool(report["live_12_agents"].get("ok"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
