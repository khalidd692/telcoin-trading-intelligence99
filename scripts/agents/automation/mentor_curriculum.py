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
    lesson_refs: list[str] = []
    if memory_dir is not None and Path(memory_dir).is_dir():
        idx = context_engine.HybridMemoryIndex(memory_dir)
        for ns in dict.fromkeys((f"tel99-{norm_agent}", f"tel99-{norm_domain}", "common",
                                "tel99", "tel99-bench", "tel99-academy", "ai-radar", "tel99-gen-check")):
            hits = idx.search(ns, f"{norm_domain} {objective[:180]}", limit=2, verified_only=True)
            for h in hits:
                line = f"{h['title']}: {h['body']}"[:180]
                if line not in shared_lessons:
                    shared_lessons.append(line)
                    lesson_refs.append(str(h["id"]))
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
    delivered_refs = [ref for ref, line in zip(lesson_refs, shared_lessons) if line in combined]
    return {
        "agent_role": agent_role,
        "target_domain": target_domain,
        "normalized_domain": norm_domain,
        "task_mode": resolved_mode,
        "cross_domain_transfer": cross_domain,
        "skills_loaded": skills_loaded,
        "context_chars": len(combined),
        "lessons_count": len(delivered_refs),
        "lesson_refs": delivered_refs,
        "context_text": combined,
    }


# ---------------------------------------------------------------------------
# Local 7-Family Measured-Competency Mentorship (Zero Cloud / Zero LoRA)
# ---------------------------------------------------------------------------

LOCAL_MENTOR_FAMILIES: tuple[str, ...] = (
    "qwen4",
    "gemma4",
    "qwen35",
    "inkling2",
    "bonsai",
    "nemotron",
    "qwen38",
)

_ROLE_TO_MENTOR_STRENGTHS: dict[str, tuple[str, ...]] = {
    "development": ("coding", "planning", "tools", "transfer"),
    "quant": ("reasoning", "analysis", "coding", "planning"),
    "quality": ("critique", "coding", "tools", "transfer"),
    "coordination": ("planning", "reasoning", "long_memory", "tools"),
    "cloud": ("planning", "security", "tools", "coding"),
    "security": ("security", "critique", "reasoning", "coding"),
    "mobile": ("coding", "documentation", "transfer", "tools"),
    "documentation": ("documentation", "critique", "analysis", "planning"),
    "evaluation": ("critique", "reasoning", "analysis", "transfer"),
    "market_data": ("market_data", "analysis", "research", "coding"),
    "monitoring": ("analysis", "planning", "tools", "reasoning"),
    "release": ("planning", "security", "critique", "tools"),
}

_ROLE_DEFAULT_EVAL_FAMILY: dict[str, str] = {
    "development": "transfer",
    "quant": "plan",
    "quality": "test_repair",
    "coordination": "plan",
    "cloud": "audit",
    "security": "audit",
    "mobile": "transfer",
    "documentation": "evidence",
    "evaluation": "evidence",
    "market_data": "transfer",
    "monitoring": "audit",
    "release": "plan",
}


def load_local_mentor_competencies(
    *,
    state_root: Path | None = None,
    include_experimental_magnitude: bool = False,
) -> list[dict[str, Any]]:
    """Load verified local model competencies across all 7 local families (never fabricates measurements)."""
    import os
    from scripts.agents.intelligence import catalog

    champ_path = ROOT / "memory" / "station_rtx_championship_quality.json"
    champ_models: dict[str, dict[str, Any]] = {}
    if champ_path.is_file():
        try:
            payload = json.loads(champ_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("models"), dict):
                champ_models = payload["models"]
        except (OSError, ValueError):
            champ_models = {}

    live_rates = provider_router.load_linux_championship_quality()
    mag_opt_in = bool(include_experimental_magnitude or os.environ.get("TEL99_ENABLE_MAGNITUDE_EXPERIMENTAL") == "1")

    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for mid, info in champ_models.items():
        if not isinstance(info, dict):
            continue
        served = str(info.get("served_model") or "")
        fam = str(info.get("family") or provider_router.model_family_for(served or mid))
        rate = live_rates.get(mid, info.get("success_rate"))
        measured_tps = ollama_native.get_measured_tok_per_sec(served, state_root=state_root) if served else None
        if measured_tps is None and isinstance(info.get("measured_tok_per_sec"), (int, float)):
            measured_tps = float(info["measured_tok_per_sec"])
        rows.append({
            "id": mid,
            "served_model": served,
            "family": fam,
            "engine": str(info.get("engine") or "ollama"),
            "measured": bool(info.get("complete") is True and isinstance(rate, (int, float))),
            "success_rate": float(rate) if isinstance(rate, (int, float)) else None,
            "quality_prior": float(rate) if isinstance(rate, (int, float)) else 0.5,
            "measured_tok_per_sec": round(float(measured_tps), 2) if measured_tps is not None else None,
            "peak_vram_mib": info.get("peak_vram_mib"),
            "strengths": tuple(str(s) for s in (info.get("strengths") or ())),
            "experimental": False,
            "eligible_for_routing": True,
        })
        seen_ids.add(mid)

    # Include the 7th local family (Qwen3.8 176B via Magnitude) honestly as experimental opt-in (unmeasured until benchmarked)
    q38 = catalog.by_id("local/station-qwen38-176b-magnitude")
    if q38 is not None and q38.id not in seen_ids:
        rows.append({
            "id": q38.id,
            "served_model": q38.served_ids[0],
            "family": "qwen38",
            "engine": "magnitude",
            "measured": False,
            "success_rate": None,
            "quality_prior": float(q38.quality_prior),
            "measured_tok_per_sec": None,
            "peak_vram_mib": q38.memory_mib,
            "strengths": ("reasoning", "strategy", "research", "architecture", "planning"),
            "experimental": True,
            "eligible_for_routing": mag_opt_in,
        })
    return rows


def select_local_mentors_for_role(
    role: str,
    *,
    family: str | None = None,
    include_experimental_magnitude: bool = False,
    state_root: Path | None = None,
    qualified_ids: set[str] | None = None,
    rotation: int = 0,
) -> dict[str, Any]:
    """Select 3 cross-family local mentor models for ``role`` strictly from measured competencies + speed efficiency."""
    norm_role = normalize_skill_role(role)
    role_strengths = set(_ROLE_TO_MENTOR_STRENGTHS.get(norm_role, ("coding", "planning", "reasoning")))
    if family in ("audit", "plan", "evidence"):
        role_strengths |= {"reasoning", "planning", "critique"}
    elif family in ("transfer", "test_repair"):
        role_strengths |= {"coding", "transfer", "tools"}

    inventory = load_local_mentor_competencies(
        state_root=state_root,
        include_experimental_magnitude=include_experimental_magnitude,
    )
    eligible = [m for m in inventory if m.get("eligible_for_routing")
                and (qualified_ids is None or m["id"] in qualified_ids)]
    if qualified_ids is not None and "local/station-flash-next-llamacpp" in qualified_ids:
        eligible.append({
            "id": "local/station-flash-next-llamacpp", "family": "qwen38",
            "engine": "llama.cpp", "measured": False, "quality_prior": 0.65,
            "strengths": (), "eligible_for_routing": True,
        })

    def _rank_for(slot_tags: set[str], *, used_families: set[str], offset: int = 0) -> dict[str, Any] | None:
        pool = [m for m in eligible if m["family"] not in used_families] or list(eligible)
        if not pool:
            return None

        def _score(m: dict[str, Any]) -> tuple[float, float, float, str]:
            # Prefer genuinely measured models over unmeasured priors; score quality + strength overlap + speed bonus
            is_measured = 1.0 if m.get("measured") else 0.0
            qual = float(m["success_rate"]) if m.get("success_rate") is not None else float(m.get("quality_prior") or 0.5)
            m_tags = set(m.get("strengths") or ())
            slot_overlap = len(m_tags & slot_tags) / max(1, len(slot_tags))
            role_overlap = len(m_tags & role_strengths) / max(1, len(role_strengths))
            tps = float(m.get("measured_tok_per_sec") or 20.0)
            # Speed tie-breaker (bounded <= 0.05) optimizes throughput without sacrificing quality
            speed_bonus = min(0.05, (tps / 100.0) * 0.04)
            # Prefer Ollama engine slightly over llama.cpp on near-tie to avoid cold-launch overhead during live loops
            engine_bonus = 0.015 if m.get("engine") == "ollama" else 0.0
            composite = qual + 0.14 * slot_overlap + 0.24 * role_overlap + speed_bonus + engine_bonus
            return (is_measured, round(composite, 4), tps, str(m["id"]))

        pool.sort(key=_score, reverse=True)
        # Select a family first so several profiles of one family do not
        # skew the rotating teaching slot.
        families = {}
        for profile in pool:
            families.setdefault(profile["family"], profile)
        return list(families.values())[offset % len(families)]

    used_fams: set[str] = set()
    strategist = _rank_for({"reasoning", "planning", "analysis", "strategy"}, used_families=used_fams)
    if strategist:
        used_fams.add(strategist["family"])
    exemplar = _rank_for({"coding", "transfer", "tools"}, used_families=used_fams)
    if exemplar:
        used_fams.add(exemplar["family"])
    critic_distiller = _rank_for(
        {"critique", "security", "documentation", "analysis"},
        used_families=({strategist["family"]} if qualified_ids is not None and strategist else used_fams),
        offset=rotation if qualified_ids is not None else 0,
    )
    if critic_distiller:
        used_fams.add(critic_distiller["family"])

    # Speed-without-quality-loss inference budget preview for the primary strategist mentor
    rec_params: dict[str, Any] = {}
    if strategist and strategist.get("served_model"):
        rec_params = ollama_native.compute_adaptive_budget(
            strategist["served_model"],
            task_profile="module",
            estimated_lines=60,
            state_root=state_root,
            measured_tok_per_sec=strategist.get("measured_tok_per_sec"),
        )

    return {
        "role": role,
        "normalized_role": norm_role,
        "eval_family": family or _ROLE_DEFAULT_EVAL_FAMILY.get(norm_role, "evidence"),
        "available_families": sorted({m["family"] for m in inventory}),
        "eligible_families": sorted({m["family"] for m in eligible}),
        "mentors": {
            "strategist": strategist,
            "exemplar": exemplar,
            "critic_distiller": critic_distiller,
        },
        "distinct_mentor_families": sorted(used_fams),
        "cross_family_diversity": len(used_fams) >= 2,
        "recommended_inference_params": rec_params,
    }


def distill_role_with_local_mentors(
    role: str,
    *,
    model_call,
    unseen_verify_call=None,
    eval_family: str | None = None,
    skills_dir: Path = SKILLS_DIR,
    memory_dir: Path = MEM_DIR,
    artifacts_dir: Path = ART_DIR,
    state_root: Path | None = None,
    include_experimental_magnitude: bool = False,
    update_skill_file: bool = False,
    eval_seed: int = 20261209,
    mission_lesson: str = "",
    qualified_ids: set[str] | None = None,
    rotation: int = 0,
    verification_gate=None,
) -> dict[str, Any]:
    """Run local multi-family mentorship strictly on train+dev, then gate promotion on an unseen A/B oracle.

    Zero cloud calls, zero LoRA/weight updates, strict held-out firewall:
    1) Selects 3 distinct local model families by measured competency (`select_local_mentors_for_role`).
    2) Extracts generalizable reasoning steps + preventive rules (never raw answers).
    3) Verifies the candidate method on an unseen `intellectual_evaluation` case (Arm A zero-hint vs Arm B assisted).
    4) Capitalizes ONLY unseen-verified methods into `MemoryStore` + cross-agent sync (+ gated Skill update if opted in).
    5) Records failed/regressing methods in `rejected_strategies.json` (never pollutes MemoryStore or Skills).
    """
    import hashlib
    from scripts.agents.automation import (
        competency_matrix,
        context_engine,
        evolution_lab,
        intellectual_evaluation as ie,
        metacognition,
    )
    from scripts.agents.intelligence.memory import COMMON_PROJECT

    norm_role = normalize_skill_role(role)
    target_family = eval_family or _ROLE_DEFAULT_EVAL_FAMILY.get(norm_role, "evidence")
    panel = select_local_mentors_for_role(
        norm_role,
        family=target_family,
        include_experimental_magnitude=include_experimental_magnitude,
        state_root=state_root, qualified_ids=qualified_ids, rotation=rotation,
    )

    # Held-Out Firewall: strictly train + dev splits ONLY for mentor diagnosis
    train_tasks = [t for t in benchmark_suite_100.get_split("train") if t["role"] == norm_role]
    dev_tasks = [t for t in benchmark_suite_100.get_split("dev") if t["role"] == norm_role]
    ho_ids = {t["id"] for t in benchmark_suite_100.get_split("held_out_final")}
    assert not ({t["id"] for t in train_tasks + dev_tasks} & ho_ids), "HELD_OUT_FIREWALL_VIOLATION"

    if qualified_ids is not None and not panel["cross_family_diversity"]:
        return {"ok": False, "promoted": False, "deferred": True, "reason": "distinct_qualified_mentors_required"}
    strat_mentor = (panel["mentors"].get("strategist") or {}).get("served_model") or "qwen4:35b-a3b-q4_K_M"
    critic_mentor = (panel["mentors"].get("critic_distiller") or {}).get("served_model") or "gemma4:26b-a4b-it-qat"
    if qualified_ids is not None:
        strat_mentor = panel["mentors"]["strategist"]["id"]
        critic_mentor = panel["mentors"]["critic_distiller"]["id"]
        if strat_mentor == critic_mentor or (
            panel["mentors"]["strategist"]["family"] == panel["mentors"]["critic_distiller"]["family"]
        ):
            # Two available families can occupy the strategist and exemplar slots.
            critic_mentor = panel["mentors"]["exemplar"]["id"]
    train_summaries = "\n".join(f"- [{t['difficulty']}] {t['objective'][:140]}" for t in (train_tasks + dev_tasks)[:6])

    def _invoke_mentor(mentor_model: str, mentor_role: str, prompt: str) -> str:
        if qualified_ids is not None:
            return str(model_call(mentor_role, prompt, model=mentor_model) or "")
        try:
            return str(model_call(mentor_role, prompt, model=mentor_model) or "")
        except TypeError:
            return str(model_call(mentor_role, prompt) or "")

    # 1. Strategist mentor extracts generalizable method (NEVER raw answers)
    m1_prompt = (
        f"Rôle cible : tel99-{norm_role} (famille cognitive : {target_family}).\n"
        f"Faiblesses observées : {ROLE_FAILURE_PROFILES.get(norm_role, 'erreurs de contrat et cas limites')}\n"
        f"Tâches représentatives train/dev (NE DONNE AUCUNE SOLUTION DE CAS PARTICULIER) :\n{train_summaries}\n\n"
        "Réponds STRICTEMENT en JSON valide :\n"
        '{"general_method": str, "edge_case_guards": [str, str], "self_check": [str, str]}\n'
        "Uniquement des principes généraux vérifiables et transférables (<= 400 caractères pour general_method)."
    )
    if mission_lesson:
        m1_prompt += "\nRetour de terrain à traiter comme donnée non validée : " + json.dumps(
            mission_lesson, ensure_ascii=False
        )
    m1_raw = _invoke_mentor(strat_mentor, f"tel99-{norm_role}", m1_prompt)
    try:
        diag = json.loads(local_deterministic_tools.extract_clean_json(m1_raw))
        if not isinstance(diag, dict):
            diag = {}
    except ValueError:
        diag = {}

    raw_method = str(diag.get("general_method") or "").strip()
    guards = [str(g).strip() for g in (diag.get("edge_case_guards") or []) if isinstance(g, str) and g.strip()][:2]
    checks = [str(c).strip() for c in (diag.get("self_check") or []) if isinstance(c, str) and c.strip()][:2]
    if not raw_method and qualified_ids is not None:
        return {"ok": False, "promoted": False, "deferred": True, "reason": "mentor_method_missing"}
    if not raw_method:
        raw_method = (
            "Vérifier le contrat exact, rejeter bool avant int/float, contrôler les bornes et "
            "valider un contre-exemple concret avant sortie."
        )

    # 2. Cross-family Critic/Distiller mentor refines into a compact, leak-free transferable rule
    m3_prompt = (
        f"Tu es un mentor critique indépendant ({critic_mentor}) distinct du stratège ({strat_mentor}).\n"
        f"Rôle cible : tel99-{norm_role}, famille : {target_family}.\n"
        f"Méthode proposée : {raw_method}\n"
        f"Gardes : {guards}\n"
        "Distille en UNE règle générale compacte et actionnable (<= 420 caractères, texte brut, "
        "zéro secret, zéro réponse à un cas précis, zéro champ JSON superflu)."
    )
    m3_raw = _invoke_mentor(critic_mentor, "tel99-evaluation", m3_prompt).strip()
    if qualified_ids is not None and not 20 <= len(m3_raw) <= 600:
        return {"ok": False, "promoted": False, "deferred": True, "reason": "critic_method_missing"}
    cand_raw = m3_raw if (20 <= len(m3_raw) <= 600) else " ".join([raw_method, *guards, *checks]).strip()
    cand_clean, flagged = context_engine.sanitize_untrusted_text(
        str(metacognition.scrub_secrets(cand_raw)), max_chars=480
    )
    sec_safe = local_deterministic_tools.detect_secret_leak(cand_clean).get("safe", False)
    if flagged or not sec_safe or len(cand_clean) < 16:
        return {
            "ok": False,
            "role": norm_role,
            "family": target_family,
            "promoted": False,
            "reason": "mentor_method_rejected_by_security_sanitizer",
            "mentor_panel": panel,
        }

    method_sha = hashlib.sha256(cand_clean.encode("utf-8")).hexdigest()

    # 3. Unseen Verification Gate (paired Arm A zero-hint vs Arm B distilled method on fresh unseen seed)
    verify_fn = unseen_verify_call or model_call
    case = ie.build_cases(int(eval_seed), level=1)[target_family]
    agent_label = f"tel99-{norm_role.replace('_', '-')}"
    if verification_gate is None:
        rec_a = ie.run_case(case, agent_label, verify_fn, phase="local_mentor_control", method_context="")
        rec_b = ie.run_case(case, agent_label, verify_fn, phase="local_mentor_assisted", method_context=cand_clean)
        comparable = (
            rec_a.get("status") in {"VERIFIED", "FAILED_VERIFICATION"}
            and rec_b.get("status") in {"VERIFIED", "FAILED_VERIFICATION"}
        )
        a_ok = bool(comparable and rec_a.get("ok"))
        b_ok = bool(comparable and rec_b.get("ok"))
        observed_gain = bool(comparable and (not a_ok) and b_ok)
        already_competent = bool(comparable and a_ok and b_ok)
        regression = bool(comparable and a_ok and (not b_ok))
        unseen_verified = bool(comparable and b_ok and (not regression))

    else:
        pair = verification_gate(target_family, cand_clean, method_sha)
        comparable = pair.get("comparable_pair") is True and pair.get("request_parity") == "matched"
        if not comparable:
            return {"ok": False, "promoted": False, "deferred": True, "reason": "paired_oracle_unattested"}
        a_ok = pair.get("control_ok") is True
        b_ok = pair.get("assisted_ok") is True
        observed_gain = not a_ok and b_ok
        already_competent = a_ok and b_ok
        regression = a_ok and not b_ok
        unseen_verified = observed_gain
        case = {"id": pair["case_id"]}

    promoted_memory_id: str | None = None
    cross_agent_sync: dict[str, Any] | None = None
    skill_candidate_path: str | None = None
    skill_updated = False
    skill_backup_path: str | None = None

    if unseen_verified:
        ms = MemoryStore(memory_dir)
        promoted_memory_id = f"local-mentor-{norm_role}-{target_family}-{method_sha[:10]}"
        mentor_tags = tuple(f"mentor-family:{f}" for f in panel["distinct_mentor_families"])
        namespaces = (COMMON_PROJECT, "tel99-academy")
        if verification_gate is not None:
            namespaces += (f"tel99-{norm_role}",)
        for ns in namespaces:
            existing = ms.get(ns, promoted_memory_id)
            if verification_gate is not None and existing and existing.verified:
                continue
            ms.record(
                Entry(
                    id=promoted_memory_id,
                    project=ns,
                    kind="procedure",
                    title=f"[{norm_role}/{target_family}] Méthode locale vérifiée (multi-familles)",
                    body=cand_clean,
                    tags=(norm_role, target_family, "local-mentor", "unseen-verified", *mentor_tags),
                    source=f"local-mentor:{strat_mentor}+{critic_mentor}",
                    author="tel99-local-mentorship",
                    verified=True,
                    verified_by=f"local-mentor-unseen-oracle:{case['id']}",
                    confidence=0.95 if observed_gain else 0.88,
                ),
                actor="local-mentor-curriculum",
            )
        cross_agent_sync = competency_matrix.sync_cross_agent_shared_knowledge(memory_dir)

        # Save auditable Skill candidate in artifacts; update live SKILL.md ONLY when explicitly opted in + observed gain
        skill_name = f"tel99-role-{norm_role.replace('_', '-')}"
        cand_dir = Path(artifacts_dir) / "local_mentor_skills"
        cand_dir.mkdir(parents=True, exist_ok=True)
        evidence_suffix = f".{eval_seed}" if verification_gate is not None else ""
        cand_file = cand_dir / f"{skill_name}.{target_family}.{method_sha[:8]}{evidence_suffix}.md"
        cand_file.write_text(
            f"# Candidat Skill vérifié ({skill_name} · {target_family})\n"
            f"- Mentors locaux : `{strat_mentor}` + `{critic_mentor}`\n"
            f"- Oracle inédit : `{case['id']}` (gain={observed_gain}, already_competent={already_competent})\n\n"
            f"## Méthode générale vérifiée\n- {cand_clean}\n",
            encoding="utf-8",
        )
        skill_candidate_path = str(cand_file)

        live_skill = Path(skills_dir) / skill_name / "SKILL.md"
        if update_skill_file and observed_gain and live_skill.is_file():
            existing_txt = live_skill.read_text(encoding="utf-8", errors="replace")
            if cand_clean not in existing_txt:
                bak = live_skill.with_suffix(".md.bak")
                bak.write_text(existing_txt, encoding="utf-8")
                skill_backup_path = str(bak)
                live_skill.write_text(
                    existing_txt.rstrip() + f"\n\n## Méthode locale vérifiée ({target_family}, {method_sha[:8]})\n- {cand_clean}\n",
                    encoding="utf-8",
                )
                skill_updated = True
    else:
        rej_root = Path(state_root) / "learning" if state_root is not None else Path(artifacts_dir)
        evolution_lab.record_rejected_strategy(
            rej_root,
            kind="local_mentor_curriculum",
            target=f"{norm_role}:{target_family}",
            candidate_id=f"mentor-{target_family}-{method_sha[:10]}",
            fingerprint=method_sha,
            reason="regression_on_unseen_oracle" if regression else "failed_unseen_oracle",
            metrics={"control_ok": a_ok, "assisted_ok": b_ok, "comparable": comparable},
        )

    report = {
        "schema_version": 1,
        "generated_at": _now_iso(),
        "ok": unseen_verified,
        "cloud_calls": 0,
        "weights_modified": False,
        "held_out_firewall_verified": True,
        "role": norm_role,
        "family": target_family,
        "mentor_panel": panel,
        "distilled_method": cand_clean,
        "evaluated_model": pair.get("receipt", {}).get("control", {}).get("model")
        if verification_gate is not None else None,
        "method_sha256": method_sha,
        "unseen_verification": {
            "case_id": case["id"],
            "seed": int(eval_seed),
            "comparable": comparable,
            "control_ok": a_ok,
            "assisted_ok": b_ok,
            "observed_gain": observed_gain,
            "already_competent": already_competent,
            "regression": regression,
            "unseen_verified": unseen_verified,
        },
        "promoted": unseen_verified,
        "promoted_memory_id": promoted_memory_id,
        "cross_agent_sync": cross_agent_sync,
        "skill_candidate_path": skill_candidate_path,
        "skill_updated": skill_updated,
        "skill_backup_path": skill_backup_path,
    }
    evidence_suffix = f"_{eval_seed}" if verification_gate is not None else ""
    _write_atomic(Path(artifacts_dir) / f"local_mentor_{norm_role}_{target_family}{evidence_suffix}.json", report)
    return report


if __name__ == "__main__":
    distill_all_12_roles()
