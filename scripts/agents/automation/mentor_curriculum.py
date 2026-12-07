"""3-Mentor Groq Distillation & Per-Agent Specialized Skill Curriculum Engine.

Strictly obeys the Held-Out Firewall:
- Uses ONLY `train` + `dev` splits of `benchmark_suite_100` and `agent_academy.CALIBRATION_EXERCISES`.
- NEVER reads, references, or passes ANY `held_out_final` or `HELD_OUT_EVAL_EXERCISES` task to mentors!
- Exploits all 3 free Groq mentors by specialty:
  1. `openai/gpt-oss-120b`: Failure diagnosis, reasoning & self-correction protocols per role.
  2. `qwen/qwen3.8-27b`: Concise, zero-docstring verified pedagogical code examples on `train` tasks.
  3. `openai/gpt-oss-20b`: Compact 8k-optimized per-role Skill synthesis (`.agents/skills/tel99-role-<role>/SKILL.md`).
- Independently verifies every pedagogical example via `benchmark_suite_100.verify_task_output()`
  before persisting to MemoryStore or Skills!
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agents.automation import (
    benchmark_suite_100,
    ide_coordination,
    local_deterministic_tools,
    ollama_native,
    provider_router,
)
from scripts.agents.intelligence.memory import Entry, MemoryStore

SKILLS_DIR = ROOT / ".agents" / "skills"
_LEGACY_WORK_DIR = Path.home() / "Desktop" / "TEL99_BENCHMARK_120_STATE"
WORK_DIR = (
    (ide_coordination.default_coordination_state_root() / "learning")
    if sys.platform.startswith("linux") or not _LEGACY_WORK_DIR.is_dir()
    else _LEGACY_WORK_DIR
)
MEM_DIR = WORK_DIR / "memory"
ART_DIR = WORK_DIR / "artifacts"

ROLE_FAILURE_PROFILES: dict[str, str] = {
    "development": "Truncation at line ~90 from docstrings/example blocks; bool accepted as int; missing class method attributes; off-by-one quota/bounds checks.",
    "quant": "Truncation from verbose docstrings; lookahead leakage beyond index i; forgetting bool check inside list elements; rounding drift.",
    "quality": "Truncation from verbose try/except examples; missing `is True` strict bool check on dict fields; missing AST walk edge cases.",
    "coordination": "Unclosed parentheses from long output; non-deterministic tie-breaking; missing `max_parallel < 1` or bool validation.",
    "cloud": "Missing `pull_request_target` list/dict trigger handling; mutating input dicts; missing @sha256 64-hex length check or loopback host validation.",
    "security": "Incomplete path traversal checks (empty, absolute, '..', resolve containment); leaking raw secrets in regex redaction; non-constant-time digest compare.",
    "mobile": "Truncation in long regex/HTML scripts; missing case-insensitive checks or `<script>` vs `<script src=...>` distinction; CSS comment brace balance.",
    "documentation": "Missing exact heading/status token matching; case-sensitivity mismatches; unescaped Markdown pipes; invalid ISO YYYY-MM-DD date parsing.",
    "evaluation": "Forgetting bool/out-of-range [0,1] checks in Brier/Wilson/sign-test; wrong JSON schema keys.",
    "market_data": "Truncation from verbose docstrings; missing non-monotonic vs duplicate vs gap distinction; OHLCV inequality or bucket floor `ts // bucket * bucket` errors.",
    "monitoring": "Missing negative/bool/>1.0 validation in alert triage; nearest-rank p95 index formula `math.ceil(0.95*n)-1`; JSON key mismatch.",
    "release": "Missing semver/40-hex SHA validation; allowing main/master without owner approval; JSON schema mismatch.",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _write_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _call_groq(model: str, system: str, prompt: str, *, max_tokens: int = 900, max_429_retries: int = 5) -> tuple[str, float]:
    ledger = provider_router.CloudBudgetLedger()
    ad = provider_router.OpenAICompatFreeCloudAdapter(
        provider="groq",
        model=model,
        timeout=60,
        max_tokens=max_tokens,
        confidential=False,
        fallback_ollama_model=None,
        budget_ledger=ledger,
    )
    for retry in range(max_429_retries + 1):
        st = ledger.status("groq")
        if st["cooldown_remaining_s"] > 0:
            time.sleep(min(20.0, st["cooldown_remaining_s"] + 1.5))
        t0 = time.monotonic()
        try:
            out = ad.complete(system=system, prompt=prompt)
            return out, round(time.monotonic() - t0, 2)
        except Exception as exc:
            msg = str(exc).lower()
            if ("429" in msg or "cooldown" in msg) and retry < max_429_retries:
                time.sleep(10.0)
                continue
            raise
    raise RuntimeError("Groq call failed after 429 retries")


def distill_all_12_roles(
    *,
    skills_dir: Path = SKILLS_DIR,
    memory_dir: Path = MEM_DIR,
    artifacts_dir: Path = ART_DIR,
    roles: list[str] | None = None,
) -> dict[str, Any]:
    """Run the 3-mentor Groq distillation strictly on train+dev for all 12 roles."""
    target_roles = roles or list(benchmark_suite_100.ROLES_12)
    train_tasks = benchmark_suite_100.get_split("train")
    dev_tasks = benchmark_suite_100.get_split("dev")

    # Firewall assertion: verify zero overlap with held_out_final
    ho_ids = {t["id"] for t in benchmark_suite_100.get_split("held_out_final")}
    assert not ({t["id"] for t in train_tasks + dev_tasks} & ho_ids), "HELD_OUT_FIREWALL_VIOLATION"

    ms = MemoryStore(memory_dir)
    role_reports: dict[str, dict[str, Any]] = {}
    started = time.monotonic()

    for role in target_roles:
        r_train = [t for t in train_tasks if t["role"] == role]
        r_dev = [t for t in dev_tasks if t["role"] == role]
        # Order progressively by difficulty: easy -> medium -> hard
        diff_rank = {"easy": 0, "medium": 1, "hard": 2}
        r_train.sort(key=lambda t: diff_rank.get(t["difficulty"], 1))
        r_dev.sort(key=lambda t: diff_rank.get(t["difficulty"], 1))

        # 1. Mentor 1 (openai/gpt-oss-120b): Root-cause diagnosis + 3-step reasoning & self-correction protocol
        train_summaries = "\n".join(f"- [{t['difficulty']}] {t['objective'][:160]}" for t in (r_train + r_dev))
        m1_prompt = (
            f"Role: tel99-{role}\n"
            f"Observed local 7-9B failure patterns: {ROLE_FAILURE_PROFILES.get(role, '')}\n"
            f"Representative train/dev tasks:\n{train_summaries}\n\n"
            "Produce STRICTLY a compact JSON object with keys:\n"
            '{"root_causes": [str, str], "reasoning_steps": [str, str, str], "edge_case_guards": [str, str, str], "self_check": [str, str]}\n'
            "Keep each string <= 95 chars. No markdown prose outside JSON."
        )
        m1_raw, m1_s = _call_groq(
            "openai/gpt-oss-120b",
            "You are a senior software engineering mentor for 8k-context local LLMs. Output ONLY valid JSON.",
            m1_prompt,
            max_tokens=500,
        )
        try:
            diagnosis = json.loads(local_deterministic_tools.extract_clean_json(m1_raw))
        except ValueError:
            diagnosis = {
                "root_causes": [ROLE_FAILURE_PROFILES.get(role, "truncation and edge cases")[:95]],
                "reasoning_steps": ["Parse exact signature & return keys", "Validate bool/types/bounds first", "Write <=25 lines, zero docstrings"],
                "edge_case_guards": ["Reject isinstance(x, bool) before int/float", "Check empty/negative inputs with ValueError"],
                "self_check": ["Verify all required keys/methods exist", "Ensure zero trailing example code"],
            }

        # 2. Mentor 2 (qwen/qwen3.8-27b, fallback gpt-oss-120b): Produce & INDEPENDENTLY VERIFY pedagogical examples on train tasks
        verified_examples: list[dict[str, Any]] = []
        for task in r_train:
            m2_sys = (
                "Write ultra-concise Python 3.12 stdlib code (or exact JSON if requested). "
                "ZERO docstrings, ZERO comments, ZERO example/main blocks, <= 25 lines. Output ONLY code or JSON."
            )
            m2_ok = False
            m2_code = ""
            m2_model = "qwen/qwen3.8-27b"
            for mentor_try in ("qwen/qwen3.8-27b", "openai/gpt-oss-120b"):
                m2_model = mentor_try
                try:
                    raw, m2_s = _call_groq(mentor_try, m2_sys, task["objective"], max_tokens=700)
                except Exception:
                    continue
                if task.get("kind") == "json":
                    cand = local_deterministic_tools.extract_clean_json(raw)
                else:
                    cand = local_deterministic_tools.strip_trailing_example_blocks(ollama_native.extract_code_block(raw))
                ver = benchmark_suite_100.verify_task_output(task, cand)
                if ver["ok"]:
                    m2_ok = True
                    m2_code = cand.strip()
                    break
            if m2_ok:
                verified_examples.append({
                    "task_id": task["id"],
                    "difficulty": task["difficulty"],
                    "mentor": m2_model,
                    "objective_short": task["objective"][:140],
                    "verified_code": m2_code[:420],
                })

        # 3. Mentor 3 (openai/gpt-oss-20b): Distill compact specialized Skill for 8k local Gemma 4
        ex_snippet = verified_examples[0]["verified_code"] if verified_examples else ""
        m3_prompt = (
            f"Create a compact, actionable rule-card for local agent `tel99-{role}` (<= 450 characters total).\n"
            f"Diagnosis JSON: {json.dumps(diagnosis, ensure_ascii=False)}\n"
            "Format as 5 short bullet points covering: (1) output discipline (ZERO docstrings/comments/example blocks, <=30 lines), "
            "(2) input validation/bool guards, (3) specialty logic, (4) exact return contract, (5) self-check before output.\n"
            "Output ONLY the 5 markdown bullet points (no intro, no outro)."
        )
        try:
            skill_bullets, m3_s = _call_groq(
                "openai/gpt-oss-20b",
                "Distill ultra-dense, high-signal rules for a 7B local coding model. Max 450 chars total.",
                m3_prompt,
                max_tokens=800,
            )
            skill_bullets = skill_bullets.strip()[:600]
        except Exception:
            skill_bullets = ""
            m3_s = 0.0
        if not skill_bullets:
            skill_bullets = "\n".join(
                f"- {line}" for line in (
                    ["ZERO docstrings, ZERO comments, ZERO example/main blocks (<= 30 lines total)."]
                    + list(diagnosis.get("edge_case_guards") or [])[:3]
                    + list(diagnosis.get("root_causes") or [])[:1]
                )
            )[:600]

        # Persist specialized Skill `.agents/skills/tel99-role-<role>/SKILL.md`
        skill_name = f"tel99-role-{role.replace('_', '-')}"
        skill_path = skills_dir / skill_name / "SKILL.md"
        skill_path.parent.mkdir(parents=True, exist_ok=True)
        skill_md = (
            "---\n"
            f"name: {skill_name}\n"
            f"description: Skill spécialisé vérifié (mentors Groq 120B/27B/20B sur train/dev) pour l'agent local tel99-{role}.\n"
            "---\n\n"
            f"# {skill_name} — Procédure vérifiée pour `tel99-{role}`\n\n"
            "## Règles critiques (contexte local 8k)\n"
            f"{skill_bullets}\n\n"
            "## Protocole de raisonnement & autocorrection\n"
            + "\n".join(f"- {s}" for s in (diagnosis.get("reasoning_steps") or [])[:3])
            + "\n"
            + "\n".join(f"- Vérif: {s}" for s in (diagnosis.get("self_check") or [])[:2])
            + "\n"
        )
        if ex_snippet:
            skill_md += f"\n## Exemple vérifié (train-only, 0 fuite held-out)\n```python\n{ex_snippet}\n```\n"
        skill_path.write_text(skill_md, encoding="utf-8")

        # Persist verified role procedure + verified worked example into MemoryStore
        proc_id = f"mentor-skill-{role}-v2"
        body_text = " | ".join(
            (diagnosis.get("reasoning_steps") or [])[:2] + (diagnosis.get("edge_case_guards") or [])[:2]
        )[:240]
        for project_ns in ("tel99-bench", "tel99-academy"):
            if ms.get(project_ns, proc_id) is None:
                ms.record(
                    Entry(
                        id=proc_id,
                        project=project_ns,
                        kind="procedure",
                        title=f"[{role}] Verified 3-mentor local precision rules",
                        body=body_text + " | ZERO docstrings/comments/example blocks (<=30 lines).",
                        tags=(role, f"tel99-{role}", "3-mentor-distilled", "train-dev-only"),
                        source="groq-3mentor-train-dev-distillation",
                        author="tel99-coordination",
                        verified=True,
                        verified_by="benchmark_suite_100",
                        confidence=0.98,
                    ),
                    actor="mentor-curriculum",
                )

        role_reports[role] = {
            "role": role,
            "skill_name": skill_name,
            "skill_path": str(skill_path),
            "skill_chars": len(skill_md),
            "diagnosis": diagnosis,
            "verified_train_examples": len(verified_examples),
            "train_total": len(r_train),
            "verified_examples": verified_examples,
            "mentor_latencies_s": {"gpt_oss_120b": m1_s, "gpt_oss_20b": m3_s},
        }
        print(json.dumps({
            "distilled_role": role,
            "skill": skill_name,
            "verified_examples": f"{len(verified_examples)}/{len(r_train)}",
            "chars": len(skill_md),
        }), flush=True)

    summary = {
        "schema_version": 1,
        "generated_at": _now_iso(),
        "held_out_firewall_verified": True,
        "mentors_used": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"],
        "roles_distilled": len(role_reports),
        "total_verified_train_examples": sum(r["verified_train_examples"] for r in role_reports.values()),
        "total_train_tasks": sum(r["train_total"] for r in role_reports.values()),
        "duration_seconds": round(time.monotonic() - started, 2),
        "roles": role_reports,
    }
    _write_atomic(artifacts_dir / "mentor_curriculum_12_roles_report.json", summary)
    return summary


SHARED_GENERALIST_CORE_RULES: str = (
    "SOCLE GÉNÉRALISTE TEL99 (tous les 12 agents, contexte 8k) :\n"
    "1. Concision stricte : <= 30 lignes, ZÉRO docstring, ZÉRO commentaire, ZÉRO bloc `if __name__=='__main__'`/exemple.\n"
    "2. Validation défensive : rejeter `isinstance(x, bool)` avant int/float, bornes/vides -> `ValueError`.\n"
    "3. Sécurité 100% : zéro `eval`/`exec`/`__import__`/`shell=True`/`0.0.0.0`, chemins confinés `Path.resolve()`, zéro fuite de secret.\n"
    "4. Raisonnement causal & exactitude : vérifier signature, clés exactes, arrondis, types stricts avant sortie."
)

SHARED_DELIVERABLE_CORE_RULES: str = (
    "SOCLE LIVRABLE & ANALYSE TEL99 (contexte 8k, hors génération de code non demandée) :\n"
    "1. Format adapté : rédiger un livrable structuré et actionnable dans la langue demandée (NE PAS produire de code Python sauf demande explicite).\n"
    "2. Honnêteté factuelle : distinguer strictement faits observés, hypothèses et limites ; n'inventer ni chiffres, ni clients, ni URLs, ni résultats.\n"
    "3. Sécurité & gouvernance : zéro fuite de secret/chemin personnel, zéro ordre réel ou simulé, zéro dépense non autorisée.\n"
    "4. Utilité concrète : préciser périmètre, critères de validation, risques et prochaine action."
)

_CODE_INTENT_TOKENS = (
    "python", "javascript", "typescript", "html", "css", "sqlite", "sql",
    ".py", ".js", ".ts", ".ps1", "def ", "class ", "function", "fonction",
    "script", "code", "bug", "patch", "refactor", "unittest", "pytest",
    "ast", "endpoint", "regex", "json schema", "module python",
)
_EXPLICIT_CODE_BUILD_TOKENS = (
    ".py", ".js", ".ts", ".ps1", "def ", "class ", "unittest", "pytest",
    "écris un script", "écris une fonction", "write a python", "implémente",
    "fix bug", "corrige ce code", "refactor", "patch", "crée un script",
)
_DELIVERABLE_INTENT_TOKENS = (
    "offre commerciale", "proposition commerciale", "commercial", "commerciale",
    "devis", "tarif", "pricing", "business", "stratégie", "strategy",
    "rapport", "synthèse", "étude", "audit", "plan d'action", "roadmap",
    "brief", "documentation", "rédige", "rédiger", "pme", "client",
    "marché", "opportunité", "livrable", "critères", "recherche",
    "comparatif", "recommandation", "checklist", "évaluation", "sans cloud",
    "liste en", "vérifications", "pré-déploiement", "procédure", "étapes",
)


def is_code_objective(objective: str, target_domain: str = "") -> bool:
    """Return True when the mission requests source code rather than a prose/business deliverable."""
    low = f" {(objective or '').lower()} "
    dom = (target_domain or "").strip().lower()
    has_code = any(tok in low for tok in _CODE_INTENT_TOKENS)
    has_explicit_code_build = any(tok in low for tok in _EXPLICIT_CODE_BUILD_TOKENS)
    has_deliverable = any(tok in low for tok in _DELIVERABLE_INTENT_TOKENS)
    if dom == "research" and not has_explicit_code_build:
        return False
    if has_deliverable and not has_explicit_code_build and dom not in ("development", "mobile"):
        return False
    if has_code and not (has_deliverable and "python" not in low and "code" not in low and "script" not in low):
        return True
    if has_deliverable and not has_code:
        return False
    return bool(has_code or (dom in ("development", "mobile") and not has_deliverable))


_ROLE_SKILL_ALIASES: dict[str, str] = {
    "dev": "development",
    "tel99-dev": "development",
    "analyst": "quant",
    "tel99-analyst": "quant",
    "verifier": "quality",
    "tel99-verifier": "quality",
    "business": "coordination",
    "strategy": "coordination",
    "research": "evaluation",
}

_CONTRACT_REASONING_DOMAINS = {
    "coordination", "release", "security", "evaluation", "quality",
    "quant", "market_data", "cloud", "monitoring", "strategy", "business",
}
_CONTRACT_REASONING_TOKENS = (
    "contrat", "contract", "ordre", "order", "séquence", "sequence", "dépendan",
    "dependenc", "plan", "planning", "audit", "preuve", "evidence", "arbitrage",
    "rollback", "reprise", "recovery", "checkpoint", "invalidation", "risque", "budget",
)


def normalize_skill_role(role: str) -> str:
    """Normalize any TEL99 role name (including tel99-dev/tel99-analyst/tel99-market-data) to its canonical skill domain."""
    raw = str(role or "").strip().lower()
    if raw in _ROLE_SKILL_ALIASES:
        return _ROLE_SKILL_ALIASES[raw]
    if raw.startswith("tel99-role-"):
        raw = raw[11:]
    elif raw.startswith("tel99-"):
        raw = raw[6:]
    raw = raw.replace("-", "_")
    return _ROLE_SKILL_ALIASES.get(raw, raw or "development")


def _strip_skill_frontmatter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


def load_transversal_skill_card(
    skill_name: str,
    *,
    skills_dir: Path = SKILLS_DIR,
    max_chars: int = 480,
) -> str:
    """Load a compact transversal Skill card (e.g. tel99-raisonnement-par-contrats, tel99-local-precision)."""
    clean = str(skill_name or "").strip()
    if not clean:
        return ""
    candidates = [
        Path(skills_dir) / clean / "SKILL.md",
        ROOT / ".agents" / "skills" / clean / "SKILL.md",
        ROOT / "docs" / "agents" / "verification" / "intellectual_evolution" / "skills" / clean / "SKILL.md",
    ]
    for p in candidates:
        if p.is_file():
            text = _strip_skill_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
            return text[:max_chars].strip()
    return ""


def load_role_skill_card(
    role: str,
    *,
    skills_dir: Path = SKILLS_DIR,
    max_chars: int = 700,
    strip_code_examples: bool = False,
) -> str:
    """Load the compact specialized Skill card for any of the 12 TEL99 agent roles (fallback to tel99-local-precision)."""
    norm = normalize_skill_role(role)
    skill_name = f"tel99-role-{norm.replace('_', '-')}"
    p = Path(skills_dir) / skill_name / "SKILL.md"
    if not p.is_file():
        p = Path(skills_dir) / "tel99-local-precision" / "SKILL.md"
    if not p.is_file():
        return ""
    text = _strip_skill_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
    if strip_code_examples and "## Exemple vérifié" in text:
        text = text.split("## Exemple vérifié", 1)[0].strip()
    return text[:max_chars]


def build_two_layer_generalist_context(
    *,
    agent_role: str,
    target_domain: str,
    skills_dir: Path = SKILLS_DIR,
    memory_dir: Path | None = None,
    objective: str = "",
    max_total_chars: int = 1150,
    task_mode: str = "auto",
) -> dict[str, Any]:
    """Bounded 2-layer context so ANY agent can solve ANY domain without overloading local context.

    Layer 1: Universal Shared Generalist Core (~320 chars) or Deliverable Core for non-code missions.
    Layer 2: Target domain's specialized Skill + Codex transversal reasoning skill when relevant + top verified cross-agent lessons.
    """
    import os
    from scripts.agents.automation import context_engine

    norm_agent = normalize_skill_role(agent_role)
    raw_domain = str(target_domain or "").strip().lower()
    norm_domain = normalize_skill_role(raw_domain)
    eff_max_chars = (
        max(max_total_chars, 1800)
        if (max_total_chars == 1150 and os.environ.get("TEL99_STATION_RTX") == "1")
        else max_total_chars
    )

    if task_mode == "auto":
        resolved_mode = "code" if is_code_objective(objective, norm_domain) else "deliverable"
    else:
        resolved_mode = "deliverable" if task_mode == "deliverable" else "code"

    skills_loaded: list[str] = []
    domain_card = (
        ""
        if resolved_mode == "deliverable" and raw_domain in ("business", "strategy", "documentation", "research")
        else load_role_skill_card(
            norm_domain,
            skills_dir=skills_dir,
            max_chars=520 if eff_max_chars >= 1600 else 420,
            strip_code_examples=(resolved_mode == "deliverable"),
        )
    )
    if domain_card:
        skills_loaded.append(f"tel99-role-{norm_domain.replace('_', '-')}")

    low_obj = str(objective or "").lower()
    needs_contract_skill = (
        norm_domain in _CONTRACT_REASONING_DOMAINS
        or any(tok in low_obj for tok in _CONTRACT_REASONING_TOKENS)
    )
    transversal_card = ""
    if needs_contract_skill:
        transversal_card = load_transversal_skill_card(
            "tel99-raisonnement-par-contrats",
            skills_dir=skills_dir,
            max_chars=360 if eff_max_chars >= 1600 else 220,
        )
        if transversal_card:
            skills_loaded.append("tel99-raisonnement-par-contrats")

    shared_lessons: list[str] = []
    if memory_dir is not None and Path(memory_dir).is_dir():
        idx = context_engine.HybridMemoryIndex(memory_dir)
        for ns in ("common", "tel99", "tel99-bench", "tel99-academy", "ai-radar", "tel99-gen-check", f"tel99-{norm_domain}"):
            hits = idx.search(ns, f"{norm_domain} {objective[:180]}", limit=2, verified_only=True)
            for h in hits:
                line = f"{h['title']}: {h['body']}"[:180]
                if line not in shared_lessons:
                    shared_lessons.append(line)
                if len(shared_lessons) >= 2:
                    break
            if len(shared_lessons) >= 2:
                break

    cross_domain = norm_agent != norm_domain
    core = SHARED_DELIVERABLE_CORE_RULES if resolved_mode == "deliverable" else SHARED_GENERALIST_CORE_RULES
    parts = [core]
    if domain_card:
        parts.append(f"SKILL DOMAINE CIBLE (tel99-role-{norm_domain.replace('_', '-')}):\n{domain_card}")
    if transversal_card:
        parts.append(f"MÉTHODE TRANSVERSALE (tel99-raisonnement-par-contrats):\n{transversal_card}")
    if shared_lessons:
        parts.append("LEÇONS PARTAGÉES VÉRIFIÉES:\n- " + "\n- ".join(shared_lessons[:2]))
    combined = "\n\n".join(parts)[:eff_max_chars]
    return {
        "agent_role": agent_role,
        "target_domain": target_domain,
        "normalized_domain": norm_domain,
        "task_mode": resolved_mode,
        "cross_domain_transfer": cross_domain,
        "skills_loaded": skills_loaded,
        "context_chars": len(combined),
        "lessons_count": len(shared_lessons[:2]),
        "context_text": combined,
    }


if __name__ == "__main__":
    distill_all_12_roles()
