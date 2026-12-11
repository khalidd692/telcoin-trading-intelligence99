"""Opt-in tool-free Academy transport, using the existing fleet and GPU guard.

No new model registration, downloads, engine or qualification promotion.
The parent keeps its CAS lease and owns engine start/stop.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import time
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from scripts.agents.automation import (
    codex_fleet as fleet, codex_station as station, ollama_native as native,
    provider_router, ide_coordination as cas,
)

SYSTEM = (
    "Tu es un agent TEL99 en evaluation. Respecte exactement le format et les "
    "contraintes de l'enonce. Raisonne avec rigueur. Aucun appel d'outil, "
    "aucun acces a des fichiers ou au reseau externe. Ne devine pas de preuve."
)


def enabled():
    return os.environ.get("TEL99_ACADEMY_DIRECT") == "1"


def allowed(profile):
    """Use only the existing catalog and a native provider matching the engine."""
    spec = station.catalog.by_id(profile.id)
    return bool(
        profile.id != station.FLASH_ID and 2048 <= profile.window <= 32768
        and profile.engine in ("ollama", "llama.cpp")
        and spec is not None and spec.is_local and spec.is_free
        and "station-rtx" in spec.tags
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


def _run_request(live, settings, prompt, *, root, reservation):
    request = json.dumps({
        "profile": vars(live), "settings": settings, "prompt": prompt,
        "root": str(root), "lease_id": reservation["lease"]["lease_id"],
    }, ensure_ascii=False)
    # Existing parent-death, preemption, heartbeat and owned-process cleanup.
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
    return _verified_reply(out)


def _proof_matches(candidate, proof):
    return (
        isinstance(proof, dict) and proof.get("status") == "qualified"
        and proof.get("window") == candidate.profile.window
        and proof.get("model") == candidate.profile.model
        and proof.get("capabilities") == ["text", "structured_json"]
        and type(proof.get("seconds")) in (int, float)
        and 0 < proof["seconds"] < 86400
    )


def qualified_profiles(root):
    registry = fleet._registry(root)
    for candidate in fleet.discover(native=True):
        if not allowed(candidate.profile):
            continue
        proof = registry.read("native/" + candidate.identity)
        if _proof_matches(candidate, proof):
            yield candidate.profile, candidate, proof


def qualify(root, names=()):
    """Two transport checks per installed model; no intelligence benchmark.

    A valid native proof does not authorize Codex or filesystem tools.
    Never retry a failed load while release is unconfirmed.
    """
    if not root.is_dir():
        raise station.StationBlocked("Shared coordination root absent")
    results = []
    with fleet._lease(root) as reservation:
        registry = fleet._registry(root)
        for candidate in fleet.discover(native=True):
            profile = candidate.profile
            if not allowed(profile) or names and profile.model not in names:
                continue
            key = "native/" + candidate.identity
            proof = registry.read(key)
            if _proof_matches(candidate, proof):
                results.append({**proof, "reused": True})
                continue
            fleet.team._owner_idle(root)
            record = {"model": profile.model, "engine": profile.engine}
            try:
                with fleet.activate(candidate, root, reservation) as live:
                    if live.window != profile.window:
                        raise station.StationBlocked("Native context not admitted")
                    marker = "TEL99_NATIVE_" + uuid4().hex
                    settings = {
                        "timeout": 180, "max_tokens": 4096,
                        "num_thread": native.optimal_cpu_threads(),
                        "task_profile": "agent_text",
                        "think": native.resolve_model_thinking_level(profile.model, station_rtx=True),
                        "response_format": None,
                    }
                    started = time.monotonic()
                    plain = _run_request(
                        live, settings, "Réponds uniquement par la chaîne suivante : " + marker,
                        root=root, reservation=reservation,
                    )
                    if plain["answer"].strip() != marker:
                        raise station.StationBlocked("Native text reception failed")
                    schema = {
                        "type": "object",
                        "properties": {"marker": {"type": "string"}, "sum": {"type": "integer"}},
                        "required": ["marker", "sum"], "additionalProperties": False,
                    }
                    structured = _run_request(
                        live, {**settings, "response_format": schema},
                        "Retourne un objet JSON avec marker égal à " + marker + " et sum égal à 8 + 9.",
                        root=root, reservation=reservation,
                    )
                    try:
                        value = json.loads(structured["answer"])
                    except ValueError as exc:
                        raise station.StationBlocked("Native JSON reception failed") from exc
                    if value != {"marker": marker, "sum": 17} or type(value["sum"]) is not int:
                        raise station.StationBlocked("Native structured reception failed")
                    record.update(status="qualified", window=live.window,
                                  capabilities=["text", "structured_json"],
                                  seconds=round(max(0.001, time.monotonic() - started), 3),
                                  checked_at=time.time())
                # Persist the proof only after the managed engine has retired.
            except cas.InferenceReleaseTimeout as exc:
                results.append({**record, "status": "blocked_release", "reason": str(exc)})
                break
            except (station.StationBlocked, OSError, ValueError) as exc:
                record.update(status="rejected", reason=str(exc))
                if not fleet.team._station_released():
                    results.append({**record, "status": "blocked_release"})
                    break
            registry.put(key, record)
            results.append(record)
    found = {row["model"] for row in results}
    results.extend({"model": name, "status": "unavailable_or_deferred"}
                   for name in sorted(set(names) - found))
    return results


def pair_reuse_enabled():
    return enabled() and os.environ.get("TEL99_ACADEMY_PAIR_REUSE") == "1"


class PairedNativeSession:
    """One existing lease for at most two text requests; never cache across pairs.

    Only an owned Ollama activation may survive the first request. The caller
    owns the scope and must close it before recording a completed pair.
    """
    def __init__(self, root, ready):
        self.root, self.ready = root, ready
        self.calls = 0
        self._closed = False
        self._scope = ExitStack()
        self._engine = ExitStack()
        self._reservation = self._candidate = self._live = None
        self._last = 0.0

    @property
    def closed(self):
        return self._closed

    def close(self):
        if not self._closed:
            self._closed = True
            # Engine cleanup is registered after the lease: LIFO releases
            # the owned model first, under the very same lease.
            self._scope.close()

    @contextmanager
    def reservation(self):
        if self._closed or self.calls >= 2:
            raise station.StationBlocked("Native pair already closed")
        try:
            if not self.calls:
                self._reservation = self._scope.enter_context(
                    fleet._lease(self.root, priority="background")
                )
                self._scope.callback(self._engine.close)
            self.calls += 1
            self.ready()
            yield self._reservation
        except BaseException:
            self.close()
            raise
        finally:
            if self.calls == 2 or self._live is None:
                self.close()

    @contextmanager
    def activate(self, candidate, root, reservation):
        if self._closed or root != self.root or reservation is not self._reservation:
            raise station.StationBlocked("Native pair reservation mismatch")
        if self.calls == 1 and candidate.profile.engine == "ollama":
            self._live = self._engine.enter_context(fleet.activate(candidate, root, reservation))
            self._candidate = candidate
            yield self._live
            self._last = time.monotonic()
            return
        if self._live is not None:
            if (candidate == self._candidate and time.monotonic() - self._last <= 10):
                self.ready()
                available = fleet.local_model_routing.available_memory_mib()
                if available is None or available < cas.RESIDENT_MIN_FREE_MIB:
                    raise station.StationBlocked("Native pair resident RAM guard")
                lease = reservation["lease"]
                cas.renew_lease(root, lease["lease_id"], actor=lease["actor"])
                live = fleet._ollama_live(candidate)
                if live != self._live:
                    raise station.StationBlocked("Native pair resident profile changed")
                # The existing child provider checks thermal headroom on
                # every request; station.execute retains owner preemption.
                yield live
                return
            # Different fingerprint or a long gap: retire before any new load.
            self._engine.close()
            self._live = None
        with fleet.activate(candidate, root, reservation) as live:
            yield live


def dispatch(role, prompt, *, root, reservation, excluded, flash, model, budgets, activation=None):
    """Return None only before inference if no native candidate is admitted.

    After a native request starts, never silently retry through Codex. The
    Academy receives an explicit failure/defer rather than a false receipt.
    """
    if not enabled():
        return None
    candidates = {}
    observed = {}
    for profile, candidate, proof in qualified_profiles(root):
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

    task = replace(station.task_profile(prompt), needs_tools=False, touches_files=0,
                   estimated_tokens=len(prompt.encode("utf-8")) + len(SYSTEM.encode("utf-8")) + 512)
    _, ranked = station.plan(task, candidates, observed_seconds=observed)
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
        with (activation or fleet.activate)(candidate, root, reservation) as live:
            if live.window != profile.window:
                raise station.StationBlocked("Native Academy context differs from admitted profile")
            row = _run_request(live, settings, prompt, root=root, reservation=reservation)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qualify", action="store_true", required=True)
    parser.add_argument("models", nargs="*")
    args = parser.parse_args()
    root = Path(os.environ.get("TEL99_COORDINATION_STATE", str(Path.home() / "station-ia" / "etat-agents"))).resolve()

    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        rows = qualify(root, args.models)
    except (station.StationBlocked, cas.LeaseConflict, OSError, ValueError, KeyboardInterrupt) as exc:
        print(f"TEL99 native: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0 if rows and all(row["status"] == "qualified" for row in rows) else 2


if __name__ == "__main__":
    raise SystemExit(main())
