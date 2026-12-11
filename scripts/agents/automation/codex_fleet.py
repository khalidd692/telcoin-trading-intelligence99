"""Discover, qualify and load station model profiles for the existing Codex router."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import subprocess
import sys
import time
from uuid import uuid4

from scripts.agents.automation import codex_collaboration as team, codex_station as station
from scripts.agents.automation import ide_coordination as cas, local_model_routing, ollama_native, provider_router
from scripts.agents.native.provider import ProviderError
from scripts.agents.protocol.store import CASConflict, FileStore, StoreError

MANAGED_PORT = 8080
CLEANUP_COMPATIBLE_FINGERPRINTS = {
    "536557e96ad04487f726bcc0a19d6593e9a953237c025f633d899e2dc60b038c": "493da5914daaecfd11c01d8616759d57b6be6fdca4c7301c3e877fc34bb90b56",
}


@dataclass(frozen=True)
class Candidate:
    profile: station.Profile
    identity: str
    command: tuple[str, ...] = ()
    ollama_digest: str = ""
    native_only: bool = False


def signature(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def file_stamp(path):
    info = path.stat()
    return [str(path.resolve()), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def gguf_stamp(path):
    # A sharded manifest otherwise survives replacement of any non-first shard.
    match = re.fullmatch(r"(.+)-(\d{5})-of-(\d{5})\.gguf", path.name)
    if not match:
        return [file_stamp(path)]
    stem, index, total = match.groups()
    if index != "00001" or not 1 <= int(total) <= 128:
        raise station.StationBlocked("Indiquer le premier fragment GGUF du modèle.")
    return [file_stamp(path.with_name(f"{stem}-{i:05d}-of-{total}.gguf"))
            for i in range(1, int(total) + 1)]


def _ollama_tags():
    rows = station._rows(station.HTTP(11434, "/api/tags"), "models")
    return {row["name"]: row["digest"] for row in rows or []
            if isinstance(row.get("name"), str) and isinstance(row.get("digest"), str)
            and row["digest"] and not row.get("remote_host") and not row.get("remote_model")}


def _local_binary(station_root):
    configured = os.environ.get("TEL99_LLAMA_SERVER")
    if configured:
        path = Path(configured).expanduser().resolve()
        if path.name != "llama-server" or not path.is_file() or not os.access(path, os.X_OK):
            raise station.StationBlocked("TEL99_LLAMA_SERVER doit désigner le binaire llama-server local.")
        return path
    for engine in ("llama-cuda-b13019", "llama-cuda-b13146"):
        for relative in ("llama-server", "bin/llama-server", "build/bin/llama-server"):
            path = station_root / "moteurs" / engine / relative
            if path.is_file() and os.access(path, os.X_OK):
                return path.resolve()
    return None


def discover(flash=None, *, native=False):
    """Fingerprint local artifacts. Native and Responses proofs stay disjoint."""
    if native:
        # A transport change requires a new native proof, without invalidating
        # the already received Codex tool profiles.
        sources = (Path(ollama_native.__file__), Path(__file__).with_name("academy_direct.py"))
        host = [platform.node(), "academy-native-v1",
                signature([p.read_text(encoding="utf-8") for p in sources])]
    else:
        cli = subprocess.run(["codex", "--version"], capture_output=True, text=True,
                             check=True, timeout=10).stdout.strip()
        if not cli.startswith("codex-cli "):
            raise station.StationBlocked("Version Codex CLI illisible.")
        station_hash = signature(Path(station.__file__).read_text(encoding="utf-8"))
        host = [platform.node(), cli, CLEANUP_COMPATIBLE_FINGERPRINTS.get(station_hash, station_hash)]
    tags = _ollama_tags()
    ollama_version = station.HTTP(11434, "/api/version")
    if isinstance(ollama_version, dict) and isinstance(ollama_version.get("version"), str):
        if native:
            # The native provider admits exact catalog tags, not arbitrary
            # aliases. Do not require Ollama's "tools" capability.
            profiles = (
                station.Profile(spec.id, "ollama", name, min(spec.context_tokens, 32768))
                for spec in station.catalog.MODEL_CATALOG
                if spec.provider == "ollama" and spec.is_local and spec.is_free
                and "station-rtx" in spec.tags
                for name in spec.served_ids
                if name in tags
            )
        else:
            profiles = station.inventory(include_unconfigured=True, discovery_only=True)
        for profile in profiles:
            if profile.engine == "ollama" and profile.model in tags:
                yield Candidate(replace(profile, resident=False),
                                signature([host, profile.model, tags[profile.model], profile.window, ollama_version]),
                                ollama_digest=tags[profile.model], native_only=native)
    station_root = Path(os.environ.get("TEL99_STATION_ROOT", str(Path.home() / "station-ia")))
    binary = _local_binary(station_root)
    if binary:
        for spec in station.catalog.MODEL_CATALOG:
            if "station-rtx" not in spec.tags or spec.provider != "llama.cpp" or not spec.served_ids:
                continue
            if native and (not spec.is_local or not spec.is_free
                           or spec.id == station.FLASH_ID or spec.context_tokens > 32768):
                continue
            alias = spec.served_ids[0]
            direct = station_root / "modeles" / alias
            gguf = direct if direct.is_file() else (
                ollama_native.resolve_local_gguf_path(alias) if spec.id == "local/station-qwen4-llamacpp" else None
            )
            if gguf is None:
                continue
            with gguf.open("rb") as handle:
                if handle.read(4) != b"GGUF":
                    continue
            args = ollama_native.llamacpp_launch_args(
                binary, gguf, MANAGED_PORT, spec.id, spec.context_tokens, ollama_native.optimal_cpu_threads(),
            )
            args += ["--alias", alias, "--slots"]
            profile = station.Profile(spec.id, "llama.cpp", alias, spec.context_tokens)
            yield Candidate(profile, signature([host, args, file_stamp(binary), gguf_stamp(gguf)]),
                            tuple(args), native_only=native)
    if flash and not native:
        binary = Path(flash[0])
        gguf = Path(flash[flash.index("--model") + 1])
        alias = flash[flash.index("--alias") + 1]
        profile = station.Profile(station.FLASH_ID, "llama.cpp", alias, 65536)
        yield Candidate(profile, signature([host, flash, file_stamp(binary), gguf_stamp(gguf)]), tuple(flash))


def _registry(root):
    return FileStore(team._private(root / "codex-private") / "profiles")


def _lease(root, *, priority="owner"):
    return cas.local_inference_lease("codex-collaboration", state_root=root, wait_timeout=0,
                                     probe_engines=False, auto_reclaim_idle=False, priority=priority)


@contextmanager
def activate(candidate, root, reservation):
    team._owner_idle(root)
    available = local_model_routing.available_memory_mib()
    if available is None or available < cas.PRELOAD_MIN_FREE_MIB:
        raise station.StationBlocked("Mémoire vive disponible insuffisante ou inconnue.")
    try:
        ollama_native._wait_for_thermal_headroom(max_wait_s=120.0)
    except ProviderError as exc:
        raise station.StationBlocked(str(exc)) from exc
    profile = candidate.profile
    if candidate.command:
        with team.managed_llama(candidate.command, replace(profile, resident=True), root, reservation) as live:
            yield live
        return
    # The names/digests come from local tags, and the shared GPU lease excludes
    # cooperating clients throughout loading, inference and retirement.
    team._owner_idle(root)
    if _ollama_tags().get(profile.model) != candidate.ollama_digest:
        raise station.StationBlocked("Tag Ollama local absent avant chargement.")
    lease = reservation["lease"]
    cas.renew_lease(root, lease["lease_id"], actor=lease["actor"])
    try:
        loaded = station.HTTP(11434, "/api/generate", method="POST",
                              payload={"model": profile.model, "prompt": "", "stream": False,
                                       "keep_alive": "5m", "options": {"num_ctx": profile.window}}, timeout=180)
        if loaded is None:
            raise station.StationBlocked("Chargement Ollama sans confirmation.")
        live = _ollama_live(candidate)
        yield live
        finished = _ollama_live(candidate)
        if finished.window < live.window:
            raise station.StationBlocked("Ollama a réduit le contexte pendant le tour Responses.")
    finally:
        station._retire_failed_load(profile, root=root, reservation=reservation,
                                    ollama_digest=candidate.ollama_digest)


def _ollama_live(candidate):
    profile = candidate.profile
    rows = station._rows(station.HTTP(11434, "/api/ps"), "models")
    if (rows is None or [row.get("name") for row in rows] != [profile.model]
            or _ollama_tags().get(profile.model) != candidate.ollama_digest):
        raise station.StationBlocked("État ou empreinte Ollama résidente inattendue.")
    actual = rows[0].get("context_length")
    if actual is None:
        if candidate.native_only:
            raise station.StationBlocked("Contexte natif résident non attesté par Ollama.")
        actual = station._ollama_context(profile.model)
    window = next((w for w in reversed(station.WINDOWS)
                   if type(actual) is int and w <= min(actual, profile.window)), None)
    if window is None:
        raise station.StationBlocked("Fenêtre Ollama réelle inférieure ou non démontrée.")
    return replace(profile, resident=True, window=window)


def qualify(root, flash, names):
    rows = []
    deferred = False
    with _lease(root) as reservation:
        team._owner_idle(root)
        registry = _registry(root)
        candidates = list(discover(flash))
        for candidate in candidates:
            if names and candidate.profile.model not in names:
                continue
            key = "responses/" + candidate.identity
            proof = registry.read(key)
            if (proof and proof.get("status") == "qualified" and proof.get("window") in station.WINDOWS):
                rows.append({**proof, "reused": True})
                continue
            try:
                team._owner_idle(root)
            except station.StationBlocked as exc:
                rows.append({"model": candidate.profile.model, "status": "blocked", "reason": str(exc)})
                deferred = True
                break
            record = {"model": candidate.profile.model, "engine": candidate.profile.engine}
            try:
                with activate(candidate, root, reservation) as live:
                    marker = "TEL99_" + uuid4().hex
                    prompt = f"Exécute exactement printf '%s\\n' '{marker}' avec le terminal. Restitue le résultat."
                    start = time.monotonic()
                    result = station.run(prompt, cwd=station.ROOT, root=root, reservation=reservation,
                                         pinned_profile=live, qualify_marker=marker)
                    if (result["status"] != "completed" or not result.get("tool_marker")
                            or marker not in result["answer"]):
                        raise station.StationBlocked("Résultat Responses ou sortie d’outil non prouvé.")
                    record.update(status="qualified", window=live.window,
                                  seconds=round(time.monotonic() - start, 3),
                                  usage=result["attempt"]["observation"]["tokens"],
                                  checked_at=time.time())
            except cas.InferenceReleaseTimeout as exc:
                if record.get("status") == "qualified":
                    registry.put(key, record)
                rows.append({**record, "status": "blocked_release", "reason": str(exc)})
                deferred = True
                break
            except (station.StationBlocked, OSError, subprocess.SubprocessError) as exc:
                record.update(status="rejected", reason=str(exc))
            registry.put(key, record)
            rows.append(record)
    found = {row["model"] for row in rows}
    discovered = {candidate.profile.model for candidate in candidates}
    selected = set(names) if names else discovered
    rows.extend({"model": name, "status": "deferred" if deferred and name in discovered else "unavailable"}
                for name in sorted(selected - found))
    return rows


def qualified_profiles(root, flash=None):
    registry = _registry(root)
    for candidate in discover(flash):
        profile = candidate.profile
        proof = registry.read("responses/" + candidate.identity)
        if (proof and proof.get("status") == "qualified"
                and proof.get("window") in station.WINDOWS):
            yield replace(profile, window=min(profile.window, proof["window"])), candidate, proof


def dispatch(prompt, phase, *, root, cwd, reservation, excluded, flash, write, force_flash=False,
             model=None, background=False):
    team._owner_idle(root)
    candidates = {}
    observed = {}
    floor = phase.get("context_min", 0)
    for profile, candidate, proof in qualified_profiles(root, flash):
        if (provider_router.model_family_for(profile.id) in excluded
                or force_flash and profile.id != station.FLASH_ID
                or model and model not in (profile.id, profile.model)):
            continue
        candidates[profile] = candidate
        observed[profile] = proof["seconds"]
    task = station.task_profile(prompt, minimum=floor)
    last = None
    while candidates:
        _, ranked = station.plan(task, candidates, observed_seconds=observed)
        if not ranked:
            break
        chosen = ranked[0]
        candidate = candidates.pop(chosen)
        with activate(candidate, root, reservation) as live:
            if live.window < chosen.window:
                raise station.StationBlocked("La fenêtre active a diminué depuis la réception.")
            last = station.run(prompt, cwd=cwd, root=root, reservation=reservation,
                               pinned_profile=replace(live, window=chosen.window), write=write,
                               background=background)
            last["profile_proof"] = candidate.identity
        if write or last["status"] not in team.RETRYABLE:
            return last
        if last["status"] == "context_exceeded":
            task = replace(task, estimated_tokens=max(task.estimated_tokens, chosen.window + 1))
    return last


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_flash = os.environ.get("TEL99_FLASH_PROFILE")
    parser.add_argument("--flash-profile", type=Path, default=Path(default_flash) if default_flash else None)
    parser.add_argument("--qualify", action="store_true")
    parser.add_argument("models", nargs="*")
    args = parser.parse_args()
    def interrupt(_signum, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    root = Path(os.environ.get("TEL99_COORDINATION_STATE", str(Path.home() / "station-ia" / "etat-agents"))).resolve()
    try:
        flash = team.flash_command(args.flash_profile) if args.flash_profile else None
        if args.qualify:
            rows = qualify(root, flash, args.models)
        else:
            rows = [vars(candidate.profile) for candidate in discover(flash)]
    except (station.StationBlocked, cas.LeaseConflict, CASConflict, StoreError, OSError,
            subprocess.SubprocessError, KeyboardInterrupt, ValueError, KeyError) as exc:
        print(f"TEL99 · {exc}", file=sys.stderr)
        return 2
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    if args.qualify and (not rows or any(row["status"] != "qualified" for row in rows)):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
