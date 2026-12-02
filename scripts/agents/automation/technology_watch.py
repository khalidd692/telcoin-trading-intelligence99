"""Import reviewed source metadata into the existing daily autonomous session."""
from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from urllib.parse import urlsplit

from scripts.agents.automation import local_deterministic_tools as tools
from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore


SOURCE_HOSTS = frozenset({"github.com", "huggingface.co", "arxiv.org", "allenai.org", "prismml.com", "www.microsoft.com"})
TEXT_FIELDS = (
    "title", "summary", "author", "license", "availability", "terms", "quota", "cost",
    "evidence", "confidence_basis", "hardware", "benefits", "limits", "risks", "comparison",
    "action", "reproducibility",
)
EVIDENCE_TYPES = frozenset({"verified_fact", "vendor_benchmark", "independent_benchmark", "estimate", "hypothesis", "marketing", "rumor"})
KINDS = frozenset({"model", "api", "inference", "agents", "software", "research", "security"})
MAX_IMPORT_BYTES = 64 * 1024
MAX_REPORT_BYTES = 128 * 1024
MAX_DISCOVERIES = 12


def _read_import(path: Path, *, byte_limit: int = MAX_IMPORT_BYTES) -> dict:
    if path.is_symlink():
        raise ValueError("Radar import cannot be a symbolic link")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Radar import must be a regular file")
        payload = stream.read(byte_limit + 1)
    if len(payload) > byte_limit:
        raise ValueError("Radar import exceeds the daily limit")
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("Radar import must be a JSON object")
    return data


def _source(url: str) -> str:
    if not isinstance(url, str) or len(url) > 400 or re.search(r"[\s<>\\\[\](){},]", url):
        raise ValueError("invalid Radar source URL")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in SOURCE_HOSTS or parsed.query or parsed.fragment or parsed.path in ("", "/"):
        raise ValueError("Radar expects canonical HTTPS links to approved primary sources")
    return url.rstrip("/")


def _normalize(row: dict, day: date) -> dict:
    if not isinstance(row, dict):
        raise ValueError("invalid Radar discovery")
    identifier = row.get("id")
    revision = row.get("revision")
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._/-]{2,100}", identifier):
        raise ValueError("invalid Radar discovery id")
    if not isinstance(revision, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,120}", revision):
        raise ValueError("Radar discovery requires a source revision")
    source_urls = row.get("sources")
    if not isinstance(source_urls, list) or not 1 <= len(source_urls) <= 5:
        raise ValueError("Radar discovery requires one to five primary sources")
    sources = list(dict.fromkeys(_source(url) for url in source_urls))
    published = date.fromisoformat(row["published_on"])
    updated = date.fromisoformat(row["updated_on"] or row["published_on"])
    if not published <= updated <= day or updated < day - timedelta(days=14):
        raise ValueError("Radar discovery has stale or inconsistent source dates")
    kind, evidence_type = row.get("kind"), row.get("evidence_type")
    if kind not in KINDS or evidence_type not in EVIDENCE_TYPES:
        raise ValueError("unknown Radar discovery or evidence type")

    text = {}
    for field in TEXT_FIELDS:
        value = row.get(field)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 500:
            raise ValueError(f"invalid Radar field {field}")
        if (not tools.detect_secret_leak(value)["safe"] or not tools.detect_prompt_injection(value)["safe"]
                or any(char in value for char in "\n\r<>") or any(ord(char) < 32 for char in value)):
            raise ValueError(f"unsafe Radar field {field}")
        text[field] = value.strip()

    attributable = evidence_type in {"verified_fact", "independent_benchmark", "vendor_benchmark"}
    zero_cost = row.get("zero_cost_verified") is True
    status = row.get("hardware_status")
    if status not in {"measured_compatible", "unmeasured", "incompatible"}:
        raise ValueError("unknown Radar hardware status")
    security_review = row.get("security_review") is True
    substantive_gain = row.get("measurable_gain") is True
    material_event = row.get("material_event")
    if material_event not in {None, "security_advisory", "service_change"}:
        raise ValueError("unknown Radar event type")

    has_advisory = kind == "security" and any("/advisories/" in url for url in sources)
    if (evidence_type == "verified_fact" and row.get("affects_tel99") is True
            and (material_event == "service_change" or (material_event == "security_advisory" and has_advisory))):
        verdict = "ALERTE"
    elif status == "incompatible" or row.get("out_of_budget") is True:
        verdict = "IGNORER"
    elif evidence_type == "independent_benchmark" and zero_cost and status == "measured_compatible" and security_review and substantive_gain:
        verdict = "EXPLOITER"
    else:
        verdict = "SURVEILLER"

    fingerprint = hashlib.sha256(f"{identifier}\n{revision}".encode()).hexdigest()
    return {
        **text, "id": identifier, "revision": revision, "fingerprint": fingerprint,
        "kind": kind, "evidence_type": evidence_type, "verified": evidence_type == "verified_fact",
        "published_on": published.isoformat(), "updated_on": row["updated_on"],
        "sources": sources, "hardware_status": status, "zero_cost_verified": zero_cost,
        "security_review": security_review, "verdict": verdict,
        "candidate_for_benchmark": (kind in {"model", "api", "inference"} and attributable and zero_cost
                                    and verdict in {"SURVEILLER", "EXPLOITER"}),
    }


def _render(report: dict) -> str:
    lines = [f"# Veille technologique TEL99 du {report['day']}", "",
             f"Découvertes nouvelles ou mises à jour · {len(report['discoveries'])}"]
    for item in report["discoveries"]:
        # Report fields remain plain text in a Markdown code block. URLs are validated separately.
        lines += ["", f"## {item['verdict']} · {item['id']}", "",
                  f"Publication {item['published_on']} · dernière mise à jour {item['updated_on'] or 'inconnue'}",
                  f"Nature des preuves · {item['evidence_type']}", ""]
        lines.extend(f"    {field} · {item[field]}" for field in TEXT_FIELDS)
        lines.extend(f"- <{url}>" for url in item["sources"])
    return "\n".join(lines) + "\n"


def _read_report(path: Path) -> dict:
    report = _read_import(path, byte_limit=MAX_REPORT_BYTES)
    discoveries = report.get("discoveries")
    if report.get("day") != path.stem or not isinstance(discoveries, list) or len(discoveries) > MAX_DISCOVERIES:
        raise ValueError("invalid stored Radar report")
    for item in discoveries:
        if not isinstance(item, dict) or any(
            not isinstance(item.get(field), str) for field in ("id", "revision", "fingerprint", "title", "summary", "hardware", "verdict")
        ) or not isinstance(item.get("sources"), list) or not item["sources"]:
            raise ValueError("invalid stored Radar discovery")
    return report


def _send_alerts(report: dict, notify) -> None:
    for item in report["discoveries"]:
        if item["verdict"] in {"ALERTE", "EXPLOITER"}:
            notify(item["verdict"], item["id"], "radar:" + item["fingerprint"])


def retry_alerts(learning_dir: Path, notify) -> None:
    for report in recent_reports(learning_dir):
        _send_alerts(report, notify)


def ingest_daily(learning_dir: Path, source: Path, *, day: date, notify) -> dict:
    """Consume one batch per UTC day. Input comes from a reviewed, read-only collector."""
    watch_dir = learning_dir / "radar"
    if watch_dir.is_symlink() or (watch_dir / "ingest.lock").is_symlink():
        raise ValueError("Radar output must remain in the learning directory")
    report_path = watch_dir / f"{day.isoformat()}.json"

    with tools.file_lock(watch_dir / "ingest.lock", timeout_s=0.15):
        retry_alerts(learning_dir, notify)
        if report_path.is_file():
            _read_report(report_path)
            return {"status": "already_ingested", "ok": True}
        batch = _read_import(source)
        rows = batch.get("discoveries")
        if (batch.get("schema_version") != 1 or batch.get("reviewed_on") != day.isoformat()
                or not isinstance(rows, list) or len(rows) > MAX_DISCOVERIES):
            raise ValueError("Radar import must be a bounded batch reviewed on the current UTC day")
        previous = set()
        previous_sources = set()
        invalid_history = 0
        for path in sorted(watch_dir.glob("????-??-??.json")):
            try:
                history = _read_report(path)
            except (OSError, ValueError):
                invalid_history += 1
                continue
            for item in history["discoveries"]:
                previous.add(item["fingerprint"])
                previous_sources.add((item["sources"][0], item["revision"]))
        discoveries = []
        for item in (_normalize(raw, day) for raw in rows):
            source_key = (item["sources"][0], item["revision"])
            if item["fingerprint"] not in previous and source_key not in previous_sources:
                previous.add(item["fingerprint"])
                previous_sources.add(source_key)
                discoveries.append(item)
        report = {"schema_version": 1, "day": day.isoformat(), "discoveries": discoveries,
                  "duplicates": len(rows) - len(discoveries), "source_count": len(rows),
                  "invalid_history_reports": invalid_history}
        memory = MemoryStore(learning_dir / "memory")
        for item in discoveries:
            if item["evidence_type"] != "verified_fact" or not item["candidate_for_benchmark"]:
                continue
            eid = "radar-source-" + item["fingerprint"][:20]
            if memory.get(COMMON_PROJECT, eid) is None:
                # Only reviewed facts about source availability enter recall.
                body = (f"Public source for {item['id']} revision {item['revision']}, "
                        f"published {item['published_on']}. Local qualification pending.")
                memory.record(Entry(
                    id=eid, project=COMMON_PROJECT, kind="fact", title=f"Radar source · {item['id']}",
                    body=body, tags=("radar", item["kind"], "benchmark-pending"), source=item["sources"][0],
                    author="tel99-monitoring", verified=True, verified_by="reviewed-public-source-metadata",
                ), actor="daily-technology-watch")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=watch_dir, delete=False) as stream:
            tmp_md = Path(stream.name)
            try:
                stream.write(_render(report))
                stream.close()
                tmp_md.replace(report_path.with_suffix(".md"))
            finally:
                tmp_md.unlink(missing_ok=True)
        tools.write_json_atomic_locked(report_path, report)
        _send_alerts(report, notify)
        return {"ok": True, "status": "recorded", "count": len(discoveries),
                "deliverable_rel_path": f"learning/radar/{day.isoformat()}.md"}


def recent_reports(learning_dir: Path, *, limit: int = 14):
    directory = learning_dir / "radar"
    if directory.is_symlink():
        return
    for path in sorted(directory.glob("????-??-??.json"), reverse=True)[:limit]:
        try:
            yield _read_report(path)
        except (OSError, ValueError):
            continue


def latest(learning_dir: Path) -> dict | None:
    return next(recent_reports(learning_dir), None)
