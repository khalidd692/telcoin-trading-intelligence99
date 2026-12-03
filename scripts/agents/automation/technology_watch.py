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
        if any(_source(url) != url for url in item["sources"]):
            raise ValueError("invalid stored Radar source")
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
            if item["evidence_type"] != "verified_fact":
                continue
            eid = "radar-source-" + item["fingerprint"][:20]
            if memory.get(COMMON_PROJECT, eid) is None:
                # Only reviewed facts about source availability enter recall.
                body = (f"Public source for {item['id']} revision {item['revision']}, "
                        f"published {item['published_on']}. Local qualification pending.")
                memory.record(Entry(
                    id=eid, project=COMMON_PROJECT, kind="fact", title=f"Radar source · {item['id']}",
                    body=body, tags=("radar", item["kind"], "benchmark-pending")
                    if item["candidate_for_benchmark"] else ("radar", item["kind"]), source=item["sources"][0],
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


# Public metadata only. Tags and repository identities are checked before
# publishing. Release notes and other remote prose never enter the pipeline.
RELEASE_REPOSITORIES = {
    "ollama/ollama": "inference",
    "ggml-org/llama.cpp": "inference",
    "huggingface/transformers": "software",
}


def _github_metadata(endpoint: str):
    if _is_offline_env():
        raise OSError("offline_mode_enabled")
    from scripts.agents.automation.github_mission_source import gh_json
    return gh_json(endpoint, timeout=tools.bounded_timeout(6.0))


def collect_release_batch(day: date, *, fetch=_github_metadata) -> dict:
    """Collect and cross-check public releases through the existing GitHub collector."""
    rows = []
    for repository, kind in RELEASE_REPOSITORIES.items():
        release = fetch(f"repos/{repository}/releases/latest")
        tag = release.get("tag_name")
        if (release.get("draft") is not False or release.get("prerelease") is not False
                or not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,96}", tag)):
            raise ValueError(f"unverified stable release for {repository}")
        url = f"https://github.com/{repository}/releases/tag/{tag}"
        if release.get("html_url") != url or type(release.get("id")) is not int:
            raise ValueError(f"unverified release identity for {repository}")
        published = date.fromisoformat(release["published_at"].split("T", 1)[0])
        if published > day:
            raise ValueError(f"future release timestamp for {repository}")
        if published < day - timedelta(days=14):
            continue
        metadata = fetch(f"repos/{repository}")
        if (metadata.get("full_name") != repository or metadata.get("private") is not False
                or metadata.get("html_url") != f"https://github.com/{repository}"):
            raise ValueError(f"unverified public repository {repository}")
        spdx = (metadata.get("license") or {}).get("spdx_id")
        licensed = spdx in {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause"}
        rows.append({
            "id": repository.lower(), "revision": tag, "kind": kind, "title": f"{repository} {tag}",
            "summary": f"Publication stable de {repository} signalée par GitHub le {published.isoformat()}.",
            "author": repository.split("/", 1)[0],
            "license": spdx if licensed else "Licence non qualifiée par le collecteur.",
            "availability": "Release publique. Aucun binaire ou poids téléchargé.",
            "terms": "Vérifier la licence du tag et des artefacts avant toute réutilisation.",
            "quota": "Accès au code public. Aucun quota d’inférence qualifié.",
            "cost": "Code disponible sans paiement de licence." if licensed else "Coût d’utilisation non qualifié.",
            "evidence": f"GitHub Release {release['id']}, tag {tag}, dépôt public correspondant.",
            "confidence_basis": "Publication et identité du dépôt vérifiées par deux réponses de l’API officielle.",
            "hardware": "Compatibilité, mémoire, débit CPU/Vulkan et énergie TEL99 à mesurer.",
            "benefits": "Le tag public permet de comparer cette version à la référence installée.",
            "limits": "Aucun gain de performance ou de qualité locale attribué à cette publication.",
            "risks": "Compatibilité et provenance des artefacts à valider avant exécution.",
            "comparison": "Aucune mesure comparative locale disponible pour ce tag.",
            "action": "Examiner le changement puis qualifier sur les ressources déjà autorisées.",
            "reproducibility": "Conserver le tag, le profil matériel et les mesures de référence.",
            "published_on": published.isoformat(), "updated_on": None,
            "sources": [url, metadata["html_url"]],
            "evidence_type": "verified_fact", "hardware_status": "unmeasured",
            "zero_cost_verified": licensed,
        })
    return {"schema_version": 1, "reviewed_on": day.isoformat(), "discoveries": rows}


def _is_offline_env() -> bool:
    return str(os.environ.get("TEL99_OFFLINE_ONLY", "")).strip().lower() in {"1", "true", "yes", "on"}


def _is_network_unavailable_error(exc: BaseException) -> bool:
    if isinstance(exc, (OSError, TimeoutError)):
        return True
    msg = str(exc or "").lower()
    markers = (
        "network is unreachable",
        "temporary failure in name resolution",
        "name or service not known",
        "nodename nor servname",
        "connection refused",
        "failed to resolve",
        "could not resolve host",
        "dial tcp",
        "timed out",
        "offline",
        "no route to host",
        "error connecting to api.github.com",
    )
    return any(m in msg for m in markers)


def run_daily(learning_dir: Path, *, day: date, notify, source: Path | None = None, collector=None) -> dict:
    """Use a reviewed export when present, otherwise collect on the live entry point (fail-fast offline)."""
    default_source = learning_dir / "radar-input.json"
    existing = (learning_dir / "radar" / f"{day.isoformat()}.json").is_file()
    if source is not None or existing:
        return ingest_daily(learning_dir, source or default_source, day=day, notify=notify)
    if default_source.exists() or default_source.is_symlink():
        batch = _read_import(default_source)
        if batch.get("reviewed_on") == day.isoformat() or collector is None:
            return ingest_daily(learning_dir, default_source, day=day, notify=notify)
    if collector is None:
        retry_alerts(learning_dir, notify)
        return {"ok": False, "status": "collector_input_missing"}
    if _is_offline_env():
        retry_alerts(learning_dir, notify)
        return {"ok": False, "status": "offline_skipped", "offline": True}

    retry_alerts(learning_dir, notify)
    try:
        batch = collector(day)
    except Exception as exc:
        if _is_network_unavailable_error(exc):
            return {"ok": False, "status": "offline_skipped", "offline": True, "error": type(exc).__name__}
        raise
    learning_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="radar-collect-", dir=learning_dir) as temporary:
        transfer = Path(temporary) / "collected.json"
        transfer.write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
        return ingest_daily(learning_dir, transfer, day=day, notify=notify)


def history_index(learning_dir: Path) -> list[dict]:
    return [
        {"day": row["day"], "discoveries": len(row["discoveries"]), "duplicates": row.get("duplicates", 0)}
        for row in recent_reports(learning_dir)
    ]


def export_benchmark_candidates(state_root: Path) -> Path:
    """Publish a read-only handoff for Smart Max. Only evaluated models enter its rankings."""
    from scripts.agents.automation.provider_router import radar_benchmark_candidates

    radar_dir = state_root / "learning" / "radar"
    target = radar_dir / "benchmark_candidates.json"
    if radar_dir.is_symlink() or target.with_suffix(".json.lock").is_symlink():
        raise ValueError("Radar benchmark export must remain in the learning directory")
    return tools.write_json_atomic_locked(target, {
        "schema_version": 1,
        "candidates": radar_benchmark_candidates(state_root),
    })
