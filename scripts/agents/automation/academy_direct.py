"""Opt-in tool-free Academy transport, using the existing fleet and GPU guard.

No new model registration, downloads, engine or qualification promotion.
The parent keeps its CAS lease and owns engine start/stop.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from scripts.agents.automation import (
    codex_fleet as fleet, codex_station as station, ollama_native as native,
    provider_router, ide_coordination as cas,
)

SYSTEM = (
    "Tu es un agent TEL99 en evaluation. Respecte exactement le format et les "
    "contraintes de l'enonce. Raisonne avec rigueur. Aucun appel d'outil, "
    "aucun acces a des fichiers ou au reseau externe. Ne devine pas de preuve."
)


def allowed(profile):
    """Use only the existing catalog and a native provider matching the engine."""
    spec = station.catalog.by_id(profile.id)
    return bool(
        profile.id != station.FLASH_ID and 2048 <= profile.window <= 32768
        and profile.engine in ("ollama", "llama.cpp")
        and spec is not None and spec.is_local and spec.is_free
        and spec.provider == profile.engine and profile.model in spec.served_ids
    )


def native_request(request):
    """Child invoked by station.execute under an already-owned fleet activation."""
    # The parent validates catalog, local server and lease; the provider also
    # enforces the local catalog and generation limits. It must not acquire a
    # second lease or start another server.
    active = cas.active_leases(Path(request["root"]))["active"]
    if not any(
        row.get("resource_id") == cas.LOCAL_INFERENCE_RESOURCE
        and row.get("actor") == "engine:codex-collaboration"
        and row.get("pid") == os.getppid()
        and row.get("lease_id") == request["lease_id"]
        for row in active
    ):
        raise station.StationBlocked("Native Academy parent lease not confirmed")
    os.environ["TEL99_STATION_RTX"] = "1"
    settings = request["settings"]
    profile = station.Profile(**request["profile"])
    if not allowed(profile) or not profile.resident:
        raise ValueError("Native Academy profile not admitted")
    common = dict(
        model=profile.model, timeout=settings["timeout"],
        max_tokens=settings["max_tokens"], num_ctx=profile.window,
        num_thread=settings["num_thread"], task_profile=settings["task_profile"],
        use_coordination_lease=False, priority="background",
    )
    if profile.engine == "ollama":
        provider = native.OllamaNativeProvider(
            **common, keep_alive="300s", think=settings["think"],
        )
    else:
        provider = native.LlamaCppNativeProvider(
            **common, port=profile.port, ephemeral_server=False,
        )
    text = provider.complete(
        system=SYSTEM, prompt=request["prompt"],
        response_format=settings["response_format"],
    )
    return {
        "answer": text,
        "done_reason": provider.last_metadata.get("done_reason"),
        "settings_sha256": provider.last_request_settings_sha256,
        "thinking_incomplete": bool(provider.last_metadata.get("thinking_incomplete")),
    }


def _verified_reply(out):
    try:
        row = json.loads(out)
    except (TypeError, ValueError) as exc:
        raise station.StationBlocked("Native Academy response is not valid JSON") from exc
    if (
        not isinstance(row, dict) or row.get("done_reason") != "stop"
        or row.get("thinking_incomplete") is not False
        or not isinstance(row.get("answer"), str) or not row["answer"].strip()
        or not isinstance(row.get("settings_sha256"), str)
        or not re.fullmatch(r"[a-f0-9]{64}", row["settings_sha256"])
    ):
        raise station.StationBlocked("Native Academy completion or parity is unconfirmed")
    return row


def dispatch(role, prompt, *, root, reservation, excluded, flash, model, budgets):
    """Return None only before inference if no native candidate is admitted.

    After a native request starts, never silently retry through Codex. The
    Academy receives an explicit failure/defer rather than a false receipt.
    """
    if os.environ.get("TEL99_ACADEMY_DIRECT") != "1":
        return None
    candidates = {}
    observed = {}
    for profile, candidate, proof in fleet.qualified_profiles(root, flash):
        if (
            not allowed(profile)
            or provider_router.model_family_for(profile.id) in excluded
            or model and model not in (profile.id, profile.model)
        ):
            continue
        candidates[profile] = candidate
        observed[profile] = proof["seconds"]
    if not candidates:
        return None

    _, ranked = station.plan(station.task_profile(prompt), candidates, observed_seconds=observed)
    primary = native.strip_academy_prompt_wrappers(prompt)["primary_prompt"]
    for profile in ranked:
        # Keep the actual request settings identical for repeated control and
        # assisted arms within this tick. Do not include an answer in the key.
        key = (role, profile.model, profile.window, primary)
        if key not in budgets:
            plan = native.plan_academy_inference_budget(
                prompt, model=profile.model, role=role,
                state_root=root, station_rtx=True,
            )
            budgets[key] = {k: plan[k] for k in (
                "timeout", "max_tokens", "num_thread", "task_profile",
                "think", "response_format",
            )}
        settings = budgets[key]
        # Conservative UTF-8 upper estimate for the actual prompt and output.
        if len(prompt.encode("utf-8")) + len(SYSTEM.encode("utf-8")) + settings["max_tokens"] + 512 > profile.window:
            continue
        candidate = candidates[profile]
        with fleet.activate(candidate, root, reservation) as live:
            if live.window != profile.window:
                raise station.StationBlocked("Native Academy context differs from admitted profile")
            request = json.dumps({
                "profile": vars(live), "settings": settings, "prompt": prompt,
                "root": str(root), "lease_id": reservation["lease"]["lease_id"],
            }, ensure_ascii=False)
            # Same parent-death, preemption, heartbeat and owned-process cleanup
            # as the existing Codex launcher; the child has no model tools.
            command = [
                sys.executable, "-B", "-c",
                "import json,sys; from scripts.agents.automation.academy_direct import native_request; "
                "print(json.dumps(native_request(json.load(sys.stdin)), ensure_ascii=False))",
            ]
            rc, out = station.execute(
                command, request, station.ROOT, root / "codex-private" / "cli",
                root, reservation["lease"], background=True,
            )
            if rc != 0:
                raise station.StationBlocked("Native Academy request failed")
            row = _verified_reply(out)
        return {
            "status": "completed", "answer": row["answer"],
            "profile_proof": candidate.identity,
            "direct_settings_sha256": row["settings_sha256"],
            "attempt": {
                "binding": [profile.engine, profile.model, profile.window],
                "decision": {"chosen": profile.id},
            },
        }
    return None
