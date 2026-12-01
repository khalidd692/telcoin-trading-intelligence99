"""Safe read-only Windows TEL99 memory importer (strict allowlist, zero secrets/wallets).

Only inspects explicitly authorized read-only TEL99 state/memory JSON files on the
mounted Windows partition (never mounts write, never scans AppData/browsers/wallets/.env).
Preserves provenance, scrubs secrets/Windows paths, deduplicates against canonical
Linux MemoryStore, and logs an audit summary without overwriting Linux-native entries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agents.automation import ide_coordination, local_deterministic_tools
from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore

ALLOWED_SUBPATHS = (
    "Desktop/TEL99_BENCHMARK_120_STATE/learning/memory",
    "Desktop/TEL99_BENCHMARK_120_STATE/memory",
    "Desktop/TEL99_BENCHMARK_120_STATE/artifacts",
    "Desktop/AI_RADAR/memory",
    "Desktop/AI_RADAR/artifacts",
    "Desktop/TEL99_GENERALIZATION_CHECK/memory",
    "Desktop/telcoin-trading-intelligence99/memory",
    "Documents/telcoin-trading-intelligence99/memory",
)

_WINDOWS_PATH_RE = re.compile(r"[A-Za-z]:\\(?:Users|Windows|Program Files)[^\s\"']*", re.IGNORECASE)
_SENSITIVE_TERMS_RE = re.compile(
    r"(?i)(seed[ _-]?phrase|mnemonic|private[ _-]?key|wallet[ _-]?key|metamask|ledger|phantom|password\s*[:=]|bearer\s+[A-Za-z0-9._-]+)"
)


def _scrub_entry_text(text: str) -> str:
    clean = _WINDOWS_PATH_RE.sub("<win-path>", str(text or ""))
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def _is_safe_memory_dict(raw: dict[str, Any]) -> bool:
    blob = json.dumps(raw, ensure_ascii=False)
    if not local_deterministic_tools.detect_secret_leak(blob).get("safe", False):
        return False
    if _SENSITIVE_TERMS_RE.search(blob):
        return False
    return True


def _assert_readonly_mount(mount_root: Path) -> None:
    resolved = mount_root.resolve()
    mounts_txt = Path("/proc/mounts").read_text(encoding="utf-8", errors="replace")
    ro_verified = False
    for ln in mounts_txt.splitlines():
        parts = ln.split()
        if len(parts) >= 4:
            target = parts[1].replace("\\040", " ")
            opts = set(parts[3].split(","))
            if str(resolved).startswith(target.rstrip("/") or "/") and target != "/":
                if "ro" in opts and "rw" not in opts:
                    ro_verified = True
                    break
    if not ro_verified:
        raise PermissionError(f"Refusing access: {mount_root} is not confirmed mounted read-only (ro)")


def discover_allowed_memory_files(win_user_root: Path) -> list[Path]:
    """Return strictly allowlisted *.json memory files inside the authorized Windows user folder."""
    files: list[Path] = []
    seen: set[Path] = set()
    for rel in ALLOWED_SUBPATHS:
        cand_dir = win_user_root / rel
        if not cand_dir.is_dir() or cand_dir.is_symlink():
            continue
        for p in sorted(cand_dir.rglob("*.json")):
            if p.is_symlink() or not p.is_file():
                continue
            rp = p.resolve()
            if not str(rp).startswith(str(win_user_root.resolve())):
                continue
            name_low = p.name.lower()
            if any(bad in name_low for bad in ("secret", "wallet", "key", "token", "cred", "env", "password")):
                continue
            if p.parent.name == "memory" or "memory" in str(p.relative_to(win_user_root)).lower().split("/") or name_low in ("common.json", "tel99.json", "memory_snapshot.json"):
                if rp not in seen:
                    seen.add(rp)
                    files.append(p)
    return files


def import_windows_memories(
    *,
    win_mount: Path,
    win_user: str,
    dest_memory_dir: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Read-only, secret-scrubbed, deduplicated import of historical Windows TEL99 entries."""
    _assert_readonly_mount(win_mount)
    user_root = (win_mount / "Users" / win_user).resolve()
    if not str(user_root).startswith(str(win_mount.resolve())) or not user_root.is_dir():
        raise FileNotFoundError(f"Authorized Windows user root not found: Users/{win_user}")

    if dest_memory_dir is None:
        dest_memory_dir = ide_coordination.default_coordination_state_root() / "learning" / "memory"
    store = MemoryStore(dest_memory_dir)

    src_files = discover_allowed_memory_files(user_root)
    existing_hashes: dict[str, set[str]] = {}
    def _seen_for_ns(ns: str) -> set[str]:
        if ns not in existing_hashes:
            data = store._load(ns)
            existing_hashes[ns] = {
                hashlib.sha256(f"{e.get('id','')}|{e.get('title','')}|{e.get('body','')}".encode("utf-8")).hexdigest()
                for e in (data.get("entries") or []) if isinstance(e, dict)
            }
        return existing_hashes[ns]

    total_seen = 0
    verified_seen = 0
    imported = 0
    skipped_dup = 0
    rejected_secret = 0
    scanned_files: list[str] = []

    for sf in src_files:
        scanned_files.append(str(sf.relative_to(win_mount)))
        try:
            payload = json.loads(sf.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        entries = payload.get("entries") if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
        if not isinstance(entries, list):
            continue
        file_proj = str(payload.get("project") or COMMON_PROJECT) if isinstance(payload, dict) else COMMON_PROJECT
        for raw in entries:
            if not isinstance(raw, dict):
                continue
            eid = str(raw.get("id") or "").strip()
            title = _scrub_entry_text(str(raw.get("title") or ""))
            body = _scrub_entry_text(str(raw.get("body") or ""))
            if not eid or not (title or body):
                continue
            total_seen += 1
            is_ver = bool(raw.get("verified", False))
            if is_ver:
                verified_seen += 1
            if not _is_safe_memory_dict({"id": eid, "title": title, "body": body, "source": raw.get("source", "")}):
                rejected_secret += 1
                continue
            raw_ns = str(raw.get("project") or file_proj or COMMON_PROJECT).strip()
            target_ns = raw_ns if re.fullmatch(r"[A-Za-z0-9._-]{1,40}", raw_ns) else COMMON_PROJECT
            fp = hashlib.sha256(f"{eid}|{title}|{body}".encode("utf-8")).hexdigest()
            existing_by_id = store.get(target_ns, eid)
            if existing_by_id is not None or fp in _seen_for_ns(target_ns):
                skipped_dup += 1
                continue
            if not dry_run:
                entry = Entry(
                    id=eid,
                    project=target_ns,
                    kind=str(raw.get("kind") or "procedure"),
                    title=title[:140],
                    body=body[:500],
                    tags=tuple(str(t) for t in (raw.get("tags") or []) if isinstance(t, str)) + ("windows-heritage-ro",),
                    source=_scrub_entry_text(str(raw.get("source") or f"windows-ro/{sf.name}"))[:160],
                    commit=str(raw.get("commit") or "")[:40],
                    author=str(raw.get("author") or "tel99-windows-archive")[:80],
                    created_at=str(raw.get("created_at") or ""),
                    version=int(raw.get("version") or 1),
                    confidence=float(raw.get("confidence") or 0.8),
                    verified=is_ver,
                    verified_by=str(raw.get("verified_by") or "")[:80],
                    supersedes=str(raw.get("supersedes") or "")[:80],
                    superseded_by=str(raw.get("superseded_by") or "")[:80],
                )
                store.record(entry, actor="windows-ro-importer")
            _seen_for_ns(target_ns).add(fp)
            imported += 1

    return {
        "ok": True,
        "mount": str(win_mount),
        "user": win_user,
        "readonly_verified": True,
        "files_scanned": len(scanned_files),
        "scanned_relpaths": scanned_files,
        "entries_seen": total_seen,
        "verified_seen": verified_seen,
        "imported": imported,
        "skipped_duplicates": skipped_dup,
        "rejected_sensitive": rejected_secret,
        "dry_run": dry_run,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--win-mount", type=Path, default=Path("/mnt/tel99-windows"))
    ap.add_argument("--win-user", type=str, required=True)
    ap.add_argument("--dest-memory-dir", type=Path, default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    res = import_windows_memories(
        win_mount=args.win_mount,
        win_user=args.win_user,
        dest_memory_dir=args.dest_memory_dir,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
