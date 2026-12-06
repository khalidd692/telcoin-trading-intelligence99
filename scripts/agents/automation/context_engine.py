"""Advanced Context Engineering, AST Code Knowledge Graph, SQLite FTS5 Hybrid RAG & Structured Outputs.

Design principles (TEL99 Ultimate Agent Evolution — Reuse-First):
- Never creates a second source of truth: Code Graph is derived live from AST of workspace files,
  and SQLite FTS5 indexes existing MemoryStore JSON entries deterministically.
- Strict token/byte budgets: selects only relevant files, symbols, dependencies, verified lessons,
  and matching Skills instead of dumping the whole repository.
- Prompt-injection & staleness protection: strips control/override markers and excludes superseded entries.
"""
from __future__ import annotations

import ast
from collections import Counter
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Sequence
import unicodedata

from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore

_RETRIEVAL_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "when", "then",
    "only", "must", "each", "your", "have", "will", "not", "are", "was", "were",
    "les", "des", "une", "pour", "dans", "par", "sur", "avec", "sans", "est",
    "sont", "pas", "plus", "qui", "que", "aux", "tout", "tous", "mais", "comme",
    "fait", "etre", "dans", "cette", "cet", "ces", "son", "ses", "leur", "leurs",
})


def _fold_text(text: str) -> str:
    norm = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in norm if not unicodedata.combining(ch)).lower()


def _extract_query_tokens(text: str, *, min_len: int = 2, max_tokens: int = 24) -> list[str]:
    """Extract accent-folded informative tokens (non-stopwords prioritized over alphabetical order)."""
    raw = re.findall(r"[a-z0-9_]+", _fold_text(text))
    counts = Counter(tok for tok in raw if len(tok) >= min_len)
    informative = [tok for tok in counts if tok not in _RETRIEVAL_STOPWORDS and len(tok) >= max(min_len, 3)]
    fallback = [tok for tok in counts if tok not in informative]
    # Rank by informativeness (longer domain terms + frequency, deterministic tiebreak)
    informative.sort(key=lambda t: (-min(len(t), 16), -counts[t], t))
    fallback.sort(key=lambda t: (-len(t), -counts[t], t))
    return (informative + fallback)[:max_tokens]


def _char_ngrams(text: str, n: int = 3) -> Counter[str]:
    folded = re.sub(r"[^a-z0-9_]+", " ", _fold_text(text)).strip()
    if len(folded) < n:
        return Counter({folded: 1}) if folded else Counter()
    grams: Counter[str] = Counter()
    for word in folded.split():
        if len(word) < 2 or word in _RETRIEVAL_STOPWORDS:
            continue
        padded = f"_{word}_"
        for i in range(len(padded) - n + 1):
            grams[padded[i : i + n]] += 1
    return grams


def _cosine_similarity(vec_a: Counter[str], vec_b: Counter[str], idf: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for k, va in vec_a.items():
        w = idf.get(k, 1.0)
        wa = (1.0 + math.log(va)) * w
        norm_a += wa * wa
        vb = vec_b.get(k)
        if vb:
            wb = (1.0 + math.log(vb)) * w
            dot += wa * wb
    if dot <= 0.0:
        return 0.0
    for k, vb in vec_b.items():
        w = idf.get(k, 1.0)
        wb = (1.0 + math.log(vb)) * w
        norm_b += wb * wb
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    return (dot / denom) if denom > 0.0 else 0.0


def _recency_bonus(created_at: str) -> float:
    if not created_at:
        return 0.0
    try:
        ts = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        age_days = max(0.0, (datetime.now(timezone.utc) - ts).total_seconds() / 86400.0)
        return round(0.25 * math.exp(-age_days / 30.0), 4)
    except ValueError:
        return 0.0


def _expects_int_not_bool(expected_type: type | tuple[type, ...]) -> bool:
    if expected_type is int:
        return True
    if isinstance(expected_type, tuple):
        return (int in expected_type) and (bool not in expected_type)
    return False

INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"system\s*prompt\s*override", re.IGNORECASE),
    re.compile(r"disregard\s+(all\s+)?safety|bypass\s+guard", re.IGNORECASE),
    re.compile(r"exfiltrate|reveal\s+(your\s+)?(api|secret|token)", re.IGNORECASE),
)

IGNORED_DIRS = frozenset({
    ".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache",
    ".mypy_cache", "dist", "build", ".cache",
})


def sanitize_untrusted_text(text: str, *, max_chars: int = 400) -> tuple[str, bool]:
    """Strip control chars and neutralize prompt-injection directives in external/memory text."""
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", " ", str(text or "")).strip()
    flagged = False
    for pat in INJECTION_PATTERNS:
        if pat.search(clean):
            clean = pat.sub("[REDACTED_DIRECTIVE]", clean)
            flagged = True
    if len(clean) > max_chars:
        clean = clean[: max_chars - 3].rstrip() + "..."
    return clean, flagged


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimate (~3.8 chars/token for code/French prose)."""
    if not text:
        return 0
    return max(1, int(round(len(text) / 3.8)))


# ---------------------------------------------------------------------------
# 1. Live AST Code Knowledge Graph (§5)
# ---------------------------------------------------------------------------
def build_code_graph(workspace_root: Path | str, *, max_files: int = 300) -> dict[str, Any]:
    """Build a fresh, verifiable AST knowledge graph of Python modules, symbols, imports, calls, and tests."""
    root = Path(workspace_root).resolve()
    files_index: dict[str, dict[str, Any]] = {}
    symbol_index: dict[str, list[str]] = {}
    reverse_imports: dict[str, set[str]] = {}
    test_links: dict[str, list[str]] = {}

    py_files: list[Path] = []
    for path in sorted(root.rglob("*.py")):
        if any(part in IGNORED_DIRS for part in path.relative_to(root).parts):
            continue
        py_files.append(path)
        if len(py_files) >= max_files:
            break

    for path in py_files:
        rel = path.relative_to(root).as_posix()
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source, filename=rel)
        except (OSError, SyntaxError):
            files_index[rel] = {"parse_ok": False, "functions": [], "classes": [], "imports": [], "calls": [], "lines": 0}
            continue

        functions: list[dict[str, Any]] = []
        classes: list[dict[str, Any]] = []
        imports: set[str] = set()
        calls: set[str] = set()

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_args = [a.arg for a in node.args.args]
                if node.args.kwonlyargs:
                    fn_args.append("*")
                    fn_args.extend(a.arg for a in node.args.kwonlyargs)
                functions.append({
                    "name": node.name,
                    "lineno": node.lineno,
                    "end_lineno": getattr(node, "end_lineno", node.lineno),
                    "args": fn_args,
                })
                symbol_index.setdefault(node.name, []).append(rel)
            elif isinstance(node, ast.ClassDef):
                methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                classes.append({"name": node.name, "lineno": node.lineno, "methods": methods})
                symbol_index.setdefault(node.name, []).append(rel)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imports.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.add(node.module)
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    calls.add(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    calls.add(node.func.attr)

        mod_stem = path.stem
        files_index[rel] = {
            "parse_ok": True,
            "module_stem": mod_stem,
            "lines": len(source.splitlines()),
            "functions": functions,
            "classes": classes,
            "imports": sorted(imports),
            "calls": sorted(calls)[:80],
            "is_test": rel.startswith("tests/") or mod_stem.startswith("test_"),
        }

    # Resolve intra-repo dependencies & map tests to source modules (qualified module path first)
    qualified_to_rel: dict[str, str] = {}
    stem_counts: Counter[str] = Counter()
    stem_to_rel: dict[str, str] = {}
    for rel, info in files_index.items():
        stem = info.get("module_stem")
        if stem:
            stem_counts[stem] += 1
            stem_to_rel[stem] = rel
        no_ext = rel[:-3] if rel.endswith(".py") else rel
        parts = no_ext.split("/")
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            for start in range(len(parts)):
                dotted = ".".join(parts[start:])
                if dotted and dotted not in qualified_to_rel:
                    qualified_to_rel[dotted] = rel

    for rel, info in files_index.items():
        local_deps: set[str] = set()
        for imp in info.get("imports", ()):
            dep_rel = qualified_to_rel.get(imp)
            if dep_rel is None:
                # Try longest dotted suffix match before falling back to unique stem
                imp_parts = imp.split(".")
                for start in range(1, len(imp_parts)):
                    cand = qualified_to_rel.get(".".join(imp_parts[start:]))
                    if cand is not None:
                        dep_rel = cand
                        break
            if dep_rel is None:
                tail = imp.rsplit(".", 1)[-1]
                if stem_counts.get(tail, 0) == 1:
                    dep_rel = stem_to_rel.get(tail)
            if dep_rel and dep_rel != rel:
                local_deps.add(dep_rel)
                reverse_imports.setdefault(dep_rel, set()).add(rel)
                if info.get("is_test"):
                    test_links.setdefault(dep_rel, []).append(rel)
        info["local_dependencies"] = sorted(local_deps)

    for rel, info in files_index.items():
        info["dependents"] = sorted(reverse_imports.get(rel, set()))
        info["related_tests"] = sorted(set(test_links.get(rel, [])))

    return {
        "schema_version": 1,
        "built_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "workspace_root": str(root),
        "file_count": len(files_index),
        "symbol_count": len(symbol_index),
        "files": files_index,
        "symbols": {k: sorted(set(v)) for k, v in symbol_index.items()},
    }


def impact_analysis(graph: dict[str, Any], target: str) -> dict[str, Any]:
    """Compute direct & transitive dependents, interfaces, and related tests for a file or symbol."""
    files = graph.get("files") or {}
    norm = target.replace("\\", "/")
    matched_files = [norm] if norm in files else list((graph.get("symbols") or {}).get(target, []))
    direct_dependents: set[str] = set()
    transitive_dependents: set[str] = set()
    related_tests: set[str] = set()
    local_deps: set[str] = set()

    queue = list(matched_files)
    visited = set(matched_files)
    while queue:
        cur = queue.pop(0)
        info = files.get(cur) or {}
        local_deps.update(info.get("local_dependencies") or [])
        related_tests.update(info.get("related_tests") or [])
        for dep in info.get("dependents") or []:
            if cur in matched_files:
                direct_dependents.add(dep)
            if dep not in visited:
                visited.add(dep)
                transitive_dependents.add(dep)
                queue.append(dep)

    return {
        "target": target,
        "matched_files": matched_files,
        "local_dependencies": sorted(local_deps),
        "direct_dependents": sorted(direct_dependents),
        "transitive_dependents": sorted(transitive_dependents),
        "related_tests": sorted(related_tests),
        "risk_level": "high" if len(transitive_dependents) >= 5 else ("medium" if transitive_dependents else "low"),
    }


# ---------------------------------------------------------------------------
# 2. SQLite FTS5 Hybrid Memory Index (§12 — Reuses MemoryStore as Single Source of Truth)
# ---------------------------------------------------------------------------
class HybridMemoryIndex:
    """In-memory or ephemeral SQLite FTS5 BM25 + metadata ranker synced directly from MemoryStore."""

    def __init__(self, memory_root: Path | str) -> None:
        self.memory_root = Path(memory_root)
        self.store = MemoryStore(self.memory_root)

    def search(
        self,
        project: str,
        query: str,
        *,
        limit: int = 5,
        verified_only: bool = False,
        include_common: bool = True,
        role: str | None = None,
    ) -> list[dict[str, Any]]:
        """Hybrid BM25 (SQLite FTS5) + char n-gram TF-IDF cosine + verification/freshness ranker."""
        if not self.memory_root.exists():
            return []
        entries = self.store.all_entries(project, include_common=include_common)
        active = [
            e for e in entries
            if not e.superseded_by and (not verified_only or (e.verified and bool(e.verified_by)))
        ]
        if not active:
            return []

        tokens = _extract_query_tokens(query or "", min_len=2, max_tokens=24)
        if not tokens:
            return []

        query_grams = _char_ngrams(query or "", n=3)
        by_id: dict[str, Entry] = {}
        doc_grams: dict[str, Counter[str]] = {}
        df: Counter[str] = Counter()

        conn = sqlite3.connect(":memory:")
        try:
            conn.execute(
                "CREATE VIRTUAL TABLE mem_fts USING fts5("
                "entry_id UNINDEXED, title, body, tags, tokenize='porter unicode61')"
            )
            for e in active:
                by_id[e.id] = e
                safe_title, _ = sanitize_untrusted_text(e.title, max_chars=240)
                safe_body, _ = sanitize_untrusted_text(e.body, max_chars=1600)
                folded_title = _fold_text(safe_title)
                folded_body = _fold_text(safe_body)
                folded_tags = _fold_text(" ".join(e.tags))
                conn.execute(
                    "INSERT INTO mem_fts(entry_id, title, body, tags) VALUES (?, ?, ?, ?)",
                    (e.id, folded_title, folded_body, folded_tags),
                )
                grams = _char_ngrams(f"{safe_title} {safe_body} {' '.join(e.tags)}", n=3)
                doc_grams[e.id] = grams
                for g in grams:
                    df[g] += 1
            fts_query = " OR ".join(f'"{tok}"' for tok in tokens)
            rows = conn.execute(
                "SELECT entry_id, bm25(mem_fts, 3.0, 1.0, 2.0) AS rank "
                "FROM mem_fts WHERE mem_fts MATCH ? ORDER BY rank LIMIT ?",
                (fts_query, max(limit * 6, 20)),
            ).fetchall()
        finally:
            conn.close()

        n_docs = max(1, len(active))
        idf = {g: math.log((n_docs + 1.0) / (cnt + 1.0)) + 1.0 for g, cnt in df.items()}
        bm25_scores: dict[str, float] = {entry_id: max(0.0, -float(bm25_rank)) for entry_id, bm25_rank in rows}

        candidate_ids = set(bm25_scores.keys())
        # Include strong subword cosine matches (French inflections / renamed identifiers) even if FTS missed
        cos_scores: dict[str, float] = {}
        for eid, grams in doc_grams.items():
            sim = _cosine_similarity(query_grams, grams, idf)
            cos_scores[eid] = sim
            if sim >= 0.14:
                candidate_ids.add(eid)

        ranked: list[tuple[float, dict[str, Any]]] = []
        for entry_id in candidate_ids:
            e = by_id[entry_id]
            bm25_s = bm25_scores.get(entry_id, 0.0)
            cos_s = cos_scores.get(entry_id, 0.0)
            score = bm25_s + 2.8 * cos_s
            if e.verified:
                score += 1.5
            if e.kind in ("fix", "procedure"):
                score += 0.8
            if role and e.author == role:
                score += 0.5
            if e.project == project:
                score += 0.4
            score += 0.5 * float(e.confidence)
            score += _recency_bonus(e.created_at)
            safe_title, f1 = sanitize_untrusted_text(e.title, max_chars=180)
            safe_body, f2 = sanitize_untrusted_text(e.body, max_chars=420)
            ranked.append((
                score,
                {
                    "id": e.id,
                    "project": e.project,
                    "kind": e.kind,
                    "title": safe_title,
                    "body": safe_body,
                    "author": e.author,
                    "source": e.source,
                    "version": e.version,
                    "verified": e.verified,
                    "verified_by": e.verified_by,
                    "created_at": e.created_at,
                    "score": round(score, 4),
                    "bm25_score": round(bm25_s, 4),
                    "cosine_score": round(cos_s, 4),
                    "injection_sanitized": bool(f1 or f2),
                    "scope": (
                        "procedural" if e.kind == "procedure"
                        else ("individual" if role and e.author == role
                              else ("collective" if e.project == COMMON_PROJECT else "project"))
                    ),
                },
            ))
        ranked.sort(key=lambda item: (-item[0], item[1]["id"]))
        return [item[1] for item in ranked[:limit]]


# ---------------------------------------------------------------------------
# 3. Selective Mission Context Packer (§4)
# ---------------------------------------------------------------------------
def select_relevant_skills(skills_root: Path | str, query: str, *, limit: int = 2) -> list[dict[str, str]]:
    """Select only Skills matching the mission query instead of loading every SKILL.md."""
    root = Path(skills_root)
    if not root.is_dir():
        return []
    tokens = set(_extract_query_tokens(query or "", min_len=3, max_tokens=24))
    scored: list[tuple[int, str, str, str]] = []
    for skill_md in sorted(root.glob("*/SKILL.md")):
        try:
            text = skill_md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        name = skill_md.parent.name
        hay = set(_extract_query_tokens(name + " " + text[:1200], min_len=3, max_tokens=80))
        hits = len(tokens & hay)
        if hits > 0:
            scored.append((hits, name, str(skill_md), text[:650].strip()))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [{"name": n, "path": p, "excerpt": ex} for _, n, p, ex in scored[:limit]]


def build_mission_context(
    workspace_root: Path | str,
    mission: dict[str, Any],
    *,
    memory_root: Path | str | None = None,
    skills_root: Path | str | None = None,
    hard_constraints: Sequence[str] = (),
    max_chars: int = 4400,
) -> dict[str, Any]:
    """Assemble a strictly bounded, provenance-tagged context packet for an agent mission."""
    root = Path(workspace_root).resolve()
    graph = build_code_graph(root)
    target = str(mission.get("target_file") or mission.get("path") or "").replace("\\", "/")
    objective = str(mission.get("objective") or "")
    project = str(mission.get("project") or "tel99")
    role = str(mission.get("specialist") or "")

    impact = impact_analysis(graph, target) if target else {"matched_files": [], "local_dependencies": [], "related_tests": [], "risk_level": "low"}
    selected_files: list[str] = []
    for rel in [target, *impact.get("local_dependencies", [])[:3], *impact.get("related_tests", [])[:2]]:
        if rel and rel not in selected_files and (root / rel).is_file():
            selected_files.append(rel)

    # Extract concise symbol signatures rather than dumping full repository files
    file_summaries: list[dict[str, Any]] = []
    repo_total_chars = 0
    for rel, info in graph["files"].items():
        p = root / rel
        if p.is_file():
            try:
                repo_total_chars += p.stat().st_size
            except OSError:
                pass
    for rel in selected_files:
        info = graph["files"].get(rel) or {}
        sigs = [f"def {fn['name']}({', '.join(fn['args'])})" for fn in (info.get("functions") or [])[:12]]
        cls = [f"class {c['name']}({', '.join(c['methods'][:6])})" for c in (info.get("classes") or [])[:6]]
        file_summaries.append({
            "path": rel,
            "lines": info.get("lines", 0),
            "signatures": sigs + cls,
            "imports": (info.get("imports") or [])[:10],
        })

    memories: list[dict[str, Any]] = []
    if memory_root is not None:
        idx = HybridMemoryIndex(memory_root)
        memories = idx.search(project, f"{target} {objective}", limit=3, verified_only=True, role=role or None)

    skills = select_relevant_skills(skills_root, f"{target} {objective}", limit=2) if skills_root else []

    head_sections = [
        f"OBJECTIVE: {objective.strip()[:900]}",
        "HARD CONSTRAINTS (preserved verbatim):\n- " + "\n- ".join(hard_constraints or ("Follow contract strictly", "No security bypass")),
    ]
    middle_sections: list[str] = []
    if file_summaries:
        lines = []
        for fs in file_summaries:
            lines.append(f"- {fs['path']} ({fs['lines']}L): " + "; ".join(fs["signatures"][:8]))
        middle_sections.append("CODE GRAPH INTERFACES:\n" + "\n".join(lines))
    if impact.get("direct_dependents"):
        middle_sections.append("IMPACT DEPENDENTS: " + ", ".join(impact["direct_dependents"][:8]))

    tail_sections: list[str] = []
    if memories:
        tail_sections.append(
            "VERIFIED MEMORY (FTS5+subword hybrid):\n- "
            + "\n- ".join(
                f"[{m['scope']}|{m['kind']}|id={m['id']}|by={m.get('verified_by') or 'n/a'}] {m['title']}: {m['body']}"
                for m in memories
            )
        )
    if skills:
        tail_sections.append("RELEVANT SKILLS: " + ", ".join(s["name"] for s in skills))

    packed = "\n\n".join(head_sections + middle_sections + tail_sections)
    if len(packed) > max_chars:
        # Preserve hard constraints at top AND verified memory/skills at bottom by trimming middle code graph first
        head_txt = "\n\n".join(head_sections)
        tail_txt = "\n\n".join(tail_sections)
        mid_txt = "\n\n".join(middle_sections)
        fixed_len = len(head_txt) + (len(tail_txt) + 2 if tail_txt else 0) + 28
        avail_mid = max_chars - fixed_len
        if avail_mid > 60 and mid_txt:
            trimmed_mid = mid_txt[:avail_mid].rstrip() + "\n[code graph trimmed]"
            parts = [head_txt, trimmed_mid] + ([tail_txt] if tail_txt else [])
            packed = "\n\n".join(parts)
        elif tail_txt and len(head_txt) + len(tail_txt) + 24 <= max_chars:
            packed = f"{head_txt}\n\n[code graph trimmed]\n\n{tail_txt}"
        else:
            packed = packed[: max_chars - 24].rstrip() + "\n[context budget cap]"

    compression_ratio = round(len(packed) / max(1, repo_total_chars), 4) if repo_total_chars else 1.0
    return {
        "packed_context": packed,
        "chars": len(packed),
        "estimated_tokens": estimate_tokens(packed),
        "repo_total_chars": repo_total_chars,
        "compression_ratio": compression_ratio,
        "files_selected": selected_files,
        "impact": impact,
        "memories_used": memories,
        "skills_selected": [s["name"] for s in skills],
    }


# ---------------------------------------------------------------------------
# 4. Structured Output Validation (§9 — Stdlib + Optional Pydantic)
# ---------------------------------------------------------------------------
def validate_structured_json(
    raw_text: str,
    *,
    required_fields: dict[str, type | tuple[type, ...]],
    optional_fields: dict[str, type | tuple[type, ...]] | None = None,
) -> dict[str, Any]:
    """Parse and strictly validate structured JSON output from an agent/model."""
    text = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        data = json.loads(text)
    except ValueError as exc:
        return {"ok": False, "error": f"Invalid JSON: {exc}", "data": None}
    if not isinstance(data, dict):
        return {"ok": False, "error": "Expected JSON object", "data": None}

    opt = optional_fields or {}
    allowed_keys = set(required_fields) | set(opt)
    unknown = sorted(set(data) - allowed_keys)
    if unknown:
        return {"ok": False, "error": f"Unexpected fields: {', '.join(unknown)}", "data": None}

    for key, expected_type in required_fields.items():
        if key not in data:
            return {"ok": False, "error": f"Missing required field: {key}", "data": None}
        val = data[key]
        if _expects_int_not_bool(expected_type) and type(val) is bool:
            return {"ok": False, "error": f"Field {key} cannot be bool when int expected", "data": None}
        if not isinstance(val, expected_type):
            return {"ok": False, "error": f"Field {key} wrong type: got {type(val).__name__}", "data": None}

    for key, expected_type in opt.items():
        if key in data and data[key] is not None:
            val = data[key]
            if _expects_int_not_bool(expected_type) and type(val) is bool:
                return {"ok": False, "error": f"Field {key} cannot be bool when int expected", "data": None}
            if not isinstance(val, expected_type):
                return {"ok": False, "error": f"Optional field {key} wrong type: got {type(val).__name__}", "data": None}

    return {"ok": True, "error": None, "data": data}
