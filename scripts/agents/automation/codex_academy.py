"""Translate reviewed Codex work into the existing Academy memory namespace."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from scripts.agents.automation import benchmark_unseen_v3, local_deterministic_tools, mentor_curriculum
from scripts.agents.intelligence.memory import Entry, MemoryStore

PROJECT = "tel99-academy"
CANDIDATE_TAG = "codex-reviewed-work"
PREFIX = "TEL99_LESSON: "
KINDS = {"procedure", "fix", "fact", "decision"}
REVIEW_INSTRUCTIONS = (
    "Pour une production réussie et réellement utile à d'autres missions, propose au plus une leçon "
    "transférable. Avant la ligne de verdict, écris TEL99_LESSON: suivi d'un objet JSON à une ligne "
    'avec exactement les propriétés role, kind et lesson, par exemple '
    '{"role":"development","kind":"fix","lesson":"Décrire la correction générique et son contrôle."}. '
    "Les types permis sont procedure, fix, fact, decision. Évite secrets, noms de clients, chemins, "
    "code source, réponses particulières ou transcriptions. Omet la ligne si aucune leçon n'est justifiée."
)


def eligible_lesson(text):
    return (
        isinstance(text, str) and 24 <= len(text) <= 480 and text == text.strip()
        and not any(ord(ch) < 32 for ch in text)
        and "```" not in text
        and local_deterministic_tools.detect_prompt_injection(text).get("safe") is True
        and local_deterministic_tools.detect_secret_leak(text).get("safe") is True
    )


def capture(root, state, review):
    """Preserve a portable candidate, never the source task, reply or artifacts."""
    if (state["status"] != "completed" or state.get("verdict") != "PASS"
            or not state["job"].get("write") or not state["job"].get("learn")):
        return None
    phases = state["completed"]
    reviewer = phases[-1]
    if not reviewer.get("family") or reviewer["family"] in {p["family"] for p in phases[:-1]}:
        return None
    lines = [line.removeprefix(PREFIX) for line in review.splitlines() if line.startswith(PREFIX)]
    if len(lines) != 1 or len(lines[0]) > 1200:
        return None
    try:
        payload = json.loads(lines[0])
    except ValueError:
        return None
    if not isinstance(payload, dict) or set(payload) != {"role", "kind", "lesson"}:
        return None
    role, kind, lesson = (payload[key] for key in ("role", "kind", "lesson"))
    if not isinstance(role, str) or not isinstance(kind, str) or kind not in KINDS:
        return None
    evidence = hashlib.sha256(review.encode("utf-8")).hexdigest()
    return capture_reviewed_lesson(
        root / "learning" / "memory", entry_id=f"codex-work-{state['id']}",
        role=role, kind=kind, lesson=lesson, producer_family=phases[0].get("family"),
        reviewer_family=reviewer["family"],
        source=f"codex-collaboration:{state['id']}:sha256:{evidence}",
        actor="codex-collaboration",
    )


def capture_reviewed_lesson(memory_root, *, entry_id, role, kind, lesson,
                            producer_family, reviewer_family, source, actor):
    """Single Academy intake for independently reviewed production.

    A review is candidate evidence, not proof of transferable learning.
    The existing Academy paired oracle and retention path decide promotion.
    """
    if (not isinstance(role, str) or not isinstance(kind, str) or kind not in KINDS
            or not isinstance(producer_family, str) or not producer_family
            or not isinstance(reviewer_family, str) or not reviewer_family
            or producer_family == reviewer_family or not eligible_lesson(lesson)):
        return None
    role = mentor_curriculum.normalize_skill_role(role)
    if role not in benchmark_unseen_v3.ROLES_12:
        return None
    memory = MemoryStore(memory_root)
    if memory.get(PROJECT, entry_id) is None:
        memory.record(Entry(
            id=entry_id, project=PROJECT, kind=kind,
            title=f"Retour de mission · {role}", body=lesson,
            tags=(CANDIDATE_TAG, role, f"producer-family:{producer_family}",
                  f"reviewer-family:{reviewer_family}"),
            source=source, author=actor, confidence=0.5,
        ), actor=actor)
    return entry_id


def _production_pending(worker):
    if any(item.get("source") == "owner" and item.get("status") in ("PENDING", "RUNNING", "RETRY")
           for item in worker.list_mission_queue().get("items", []) if isinstance(item, dict)):
        return True
    from scripts.agents.automation import ide_coordination as cas
    return bool(cas.owner_interactive_priority_active(worker.state_root))


def _ready(worker):
    ok, reason = worker.can_run_background(probe_engines=False)
    if not ok or _production_pending(worker):
        raise local_deterministic_tools.SessionYielded(reason if not ok else "owner production pending")


def _flash_profile():
    import os
    from pathlib import Path
    from scripts.agents.automation import codex_collaboration as team
    configured = os.environ.get("TEL99_FLASH_PROFILE")
    return team.flash_command(Path(configured)) if configured else None


def _academy_model_call(worker, cwd, flash):
    from scripts.agents.automation import academy_direct, codex_fleet, codex_station, continuous_learning_worker

    from contextlib import contextmanager

    known_families = {}
    direct_budgets = {}
    pair = None

    @contextmanager
    def pair_scope():
        nonlocal pair
        if not academy_direct.pair_reuse_enabled():
            yield
            return
        if pair is not None:
            raise codex_station.StationBlocked("Nested native pair")
        pair = academy_direct.PairedNativeSession(worker.state_root, lambda: _ready(worker))
        try:
            yield
        finally:
            try:
                pair.close()
            finally:
                pair = None

    def call(role, prompt, *, model=None, exclude_model=None):
        _ready(worker)
        from scripts.agents.automation.provider_router import model_family_for
        excluded = {known_families.get(exclude_model, model_family_for(exclude_model))} if exclude_model else set()
        use_pair = pair is not None and not pair.closed and (pair.calls == 0 or model is not None)
        if pair is not None and not use_pair:
            pair.close()
        scope = pair.reservation() if use_pair else codex_fleet._lease(worker.state_root, priority="background")
        with scope as reservation:
            _ready(worker)
            result = academy_direct.dispatch(
                role, prompt, root=worker.state_root, reservation=reservation,
                excluded=excluded, flash=flash, model=model, budgets=direct_budgets,
                **({"activation": pair.activate} if use_pair else {}),
            )
            if result is None:
                if academy_direct.enabled():
                    raise codex_station.StationBlocked("Aucun profil natif compatible qualifié.")
                result = codex_fleet.dispatch(
                    prompt, {}, root=worker.state_root, cwd=cwd, reservation=reservation,
                    excluded=excluded, flash=flash, write=False, model=model, background=True,
                )
        if not result or result["status"] != "completed":
            raise codex_station.StationBlocked("Inférence Academy Responses incomplète.")
        binding = result["attempt"]["binding"]
        catalog_id = (result["attempt"].get("decision") or {}).get("chosen")
        if catalog_id:
            known_families[binding[1]] = model_family_for(catalog_id)
        if "direct_settings_sha256" in result:
            settings_hash = codex_fleet.signature([
                result["profile_proof"], binding, role, "academy-native",
                result["direct_settings_sha256"],
            ])
        else:
            settings_hash = codex_fleet.signature([result["profile_proof"], binding, role, "academy-tool-free"])
        return continuous_learning_worker._OllamaReply(
            result["answer"], binding[1], request_settings_sha256=settings_hash,
        )
    call.pair_scope = pair_scope
    return call


def _candidate(memory):
    for entry in sorted(memory.all_entries(PROJECT, include_common=False),
                        key=lambda e: (e.created_at, e.id)):
        if (CANDIDATE_TAG in entry.tags and not entry.verified and not entry.superseded_by
                and eligible_lesson(entry.body) and memory.get(PROJECT, "assessed-" + entry.id) is None):
            return entry
    return None


def run_tick(worker):
    """Run one existing Academy turn under the autonomous worker's own lock."""
    import time
    from uuid import uuid4
    from scripts.agents.automation import academy_direct, codex_collaboration as team, codex_fleet, codex_station
    from scripts.agents.automation import intellectual_evaluation as ie, ide_coordination as cas
    from scripts.agents.automation.local_codex import Blocked, exclusive

    try:
        with exclusive(worker.learning_dir / "autonomous_session.lock"):
            _ready(worker)
            team._owner_idle(worker.state_root)
            flash = _flash_profile()
            # The direct pilot never silently falls back to tool-enabled Codex.
            # Production still uses its existing Responses qualification.
            profiles = (
                academy_direct.qualified_profiles(worker.state_root) if academy_direct.enabled()
                else codex_fleet.qualified_profiles(worker.state_root, flash)
            )
            qualified = {profile.id for profile, _, _ in profiles}
            if len({team.provider_router.model_family_for(model) for model in qualified}) < 2:
                return {"ok": True, "status": "deferred", "reason": "distinct_qualified_families_required"}
            workspace = team._private(team._private(worker.state_root / "codex-private") / "workspaces")
            # No checkout or test fixtures in the working directory. Codex shell
            # tools are disabled for assessment as an additional oracle boundary.
            cwd = team._private(workspace / uuid4().hex)
            if any(cwd.iterdir()):
                raise ValueError("Academy workspace must be empty")
            call = _academy_model_call(worker, cwd, flash)
            memory = MemoryStore(worker.memory_root)
            pending = _candidate(memory)
            retention = worker._run_due_retention_check(
                model_call=call, pinned_model_call=call, test_generalization=True,
            )
            if retention is not None:
                return {"ok": True, "status": "retention", "result": retention.get("retention_check")}
            # Retention is counted by its own receipts; it must not consume
            # every sixth curriculum renewal or an ordinary role rotation.
            state = worker.load_state()
            counter = int(state.get("codex_academy_turn") or 0)
            state["codex_academy_turn"] = counter + 1
            worker.save_state(state)
            receipts = worker._load_comparable_reserved_receipts()
            target = ie.adaptive_schedule(receipts, round_number=counter)
            from scripts.agents.automation import academy_curriculum as curriculum
            if counter and counter % curriculum.RENEWAL_INTERVAL == 0:
                turn = counter // curriculum.RENEWAL_INTERVAL - 1
                roles = ie.schedule(turn)
                role = roles[turn % len(roles)][0]
                health = curriculum.diagnostics([r for r in receipts if r.get("role") == role])
                panel = mentor_curriculum.select_local_mentors_for_role(
                    role, state_root=worker.state_root, qualified_ids=qualified, rotation=turn,
                )["mentors"]
                # Rotate the proposing family as well as consulting a qualified
                # strategist. The reviewer always belongs to another family.
                families = {}
                for model in sorted(qualified):
                    families.setdefault(team.provider_router.model_family_for(model), model)
                proposer = list(families.values())[turn % len(families)]
                reviewer = next(
                    (m["id"] for m in (panel["strategist"], panel["critic_distiller"], panel["exemplar"])
                     if m and m["family"] != team.provider_router.model_family_for(proposer)), None,
                )
                if reviewer:
                    renewal = curriculum.renew(worker, memory, call, role=role,
                                               mentors=(proposer, reviewer), health=health, counter=turn)
                    if renewal is not None:
                        return renewal
            if counter % 2:
                result = worker.run_pedagogical_learning_cycle(
                    model_call=call, pinned_model_call=call,
                    critic_model_call=lambda role, prompt, **kw: call(role, prompt, **kw),
                    adaptive=True,
                )
                return {"ok": True, "status": "practice", "role": result.get("role", target["role"]),
                        "comparable": result.get("comparable_pair", False),
                        "practice_review_status": (result.get("pedagogical_cycle") or {}).get("practice_review_status"),
                        "acquisition_verified": result.get("acquisition_verified", False),
                        "regression": result.get("regression", False)}
            role = target["role"]
            if pending:
                wanted = pending.tags[1]
                role = next((name for name, _ in ie.schedule(counter)
                             if mentor_curriculum.normalize_skill_role(name) == wanted), role)
                target = ie.adaptive_schedule(worker._load_comparable_reserved_receipts(),
                                              round_number=counter, target_role=role)
            seed = time.time_ns() & ((1 << 53) - 1)

            def gate(family, method, digest):
                return worker.run_reserved_intellectual_slot(
                    model_call=call, pinned_model_call=call, override_role=role,
                    override_family=family, method_override=method, override_seed=seed,
                    method_version_override="codex-academy-" + digest[:12],
                    difficulty_level=target["difficulty_level"], advance_cursor=True,
                )

            report = worker.run_local_mentor_distillation_step(
                role=role, family=target["family"], model_call=call, qualified_ids=qualified,
                eval_seed=seed, mission_lesson=pending.body if pending else "",
                rotation=counter // 2, verification_gate=gate,
            )
            if report.get("promoted"):
                method_sha = report["method_sha256"]
                worker._schedule_retention_checks(
                    role=role, family=target["family"], method_sha256=method_sha,
                    method_version="codex-academy-" + method_sha[:12], base_seed=seed,
                    promoted_memory_id=report["promoted_memory_id"],
                    evaluated_model=report.get("evaluated_model"),
                    difficulty_level=target["difficulty_level"],
                )
            if pending and not report.get("deferred") and report.get("unseen_verification", {}).get("comparable"):
                memory.record(Entry(
                    id="assessed-" + pending.id, project=PROJECT, kind="fact",
                    title="Évaluation Academy du retour Codex",
                    body=json.dumps({"case": report["unseen_verification"]["case_id"],
                                     "promoted": report.get("promoted_memory_id")}),
                    source=pending.source, author="tel99-academy",
                ), actor="continuous-learning-worker")
            return {"ok": True, "status": "mentorship", "role": role, "result": report}
    except (Blocked, cas.LeaseConflict, codex_station.StationBlocked, local_deterministic_tools.SessionYielded) as exc:
        return {"ok": True, "status": "deferred", "reason": str(exc)}


def run_session(worker, *, max_turns=1):
    """Bounded batch using the existing turn/lock/thermal/CAS mechanisms.

    No parallel model use; stop on the first deferred/failed turn. Leave
    individual receipts and state checkpoints to run_tick.
    """
    if type(max_turns) is not int or not 1 <= max_turns <= 4:
        raise ValueError("Academy batch must contain 1..4 turns")
    if max_turns == 1:
        return run_tick(worker)
    reports = []
    for _ in range(max_turns):
        try:
            if local_deterministic_tools.bounded_timeout(180) < 180:
                return {"ok": True, "status": "batch_budget", "turns": reports}
            report = run_tick(worker)
        except (local_deterministic_tools.SessionDeadlineReached,
                local_deterministic_tools.SessionYielded):
            return {"ok": True, "status": "batch_yielded", "turns": reports}
        reports.append(report)
        if not report.get("ok") or report.get("status") not in (
            "retention", "practice", "mentorship", "curriculum",
        ) or (report.get("result") or {}).get("deferred"):
            return {"ok": bool(report.get("ok")), "status": "batch_stopped", "turns": reports}
    return {"ok": True, "status": "batch_completed", "turns": reports}


def resume_guarded(worker):
    from scripts.agents.automation import codex_collaboration as team, codex_fleet, codex_station
    from scripts.agents.automation import ide_coordination as cas
    from scripts.agents.automation.local_codex import Blocked, exclusive
    try:
        with exclusive(worker.learning_dir / "autonomous_session.lock"):
            if _production_pending(worker):
                raise codex_station.StationBlocked("Mission propriétaire en attente ou active.")
            with codex_fleet._lease(worker.state_root, priority="background"):
                team._owner_idle(worker.state_root)
                return {"ok": True, "status": "resumed", "worker": worker.resume()}
    except (Blocked, cas.LeaseConflict, codex_station.StationBlocked) as exc:
        return {"ok": False, "status": "deferred", "reason": str(exc)}


def _recent_receipt(receipt, now):
    value = receipt.get("at")
    if not isinstance(value, str):
        return False
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            return False
        return now - timedelta(hours=24) <= stamp <= now
    except (ValueError, OverflowError):
        return False


def dashboard(worker):
    """Project the existing receipts and retention schedule, without inference."""
    from scripts.agents.automation import agent_academy

    roles = {
        row["name"]: {"paired": 0, "unaided_passes": 0, "assisted_passes": 0,
                      "observed_gains": 0, "regressions": 0, "highest_unaided_level": None,
                      "retention_scheduled": 0, "retention_autonomous_passes": 0,
                      "retention_assisted_passes": 0, "generalization_tests": 0,
                      "generalization_passes": 0, "work_observations": 0,
                      "work_independent_passes": 0, "practice_attempts": 0,
                      "practice_passes": 0, "observed_gains_24h": 0,
                      "paired_24h": 0, "regressions_24h": 0,
                      "autonomous_passes_24h": 0, "observed_gains_per_elapsed_hour_24h": 0.0,
                      "practice_review_outcomes": {}, "practice_independent_passes": 0}
        for row in agent_academy.audit_12_roles_curriculum()["curriculum"]
    }
    from scripts.agents.automation import academy_curriculum, intellectual_evaluation
    receipts = worker._load_comparable_reserved_receipts()
    now = datetime.now(timezone.utc)
    for name, row in roles.items():
        relevant = [receipt for receipt in receipts if receipt.get("role") == name]
        diagnostic = academy_curriculum.diagnostics(relevant)
        row.update(diagnostic)
        # diagnostics.regressions is a recent-window count, not the lifetime total.
        row["recent_regressions"] = diagnostic["regressions"]
        row["regressions"] = 0
        row["curriculum_trials"] = len({
            r["case_id"] for r in relevant
            if r.get("case_id") and r.get("comparable_pair") is True
            and r.get("request_parity") == "matched"
            and str(r.get("family", "")).startswith("curriculum-")
        })
        row["competencies"] = {
            family: academy_curriculum.diagnostics([r for r in relevant if r.get("family") == family])
            for family in sorted({str(r.get("family")) for r in relevant if r.get("family")})
        }
        row["unassessed_legacy_competencies"] = [
            family for family in intellectual_evaluation.FAMILIES if family not in row["competencies"]
        ]
        row["curriculum_work_observations"] = 0
        row["curriculum_work_independent_passes"] = 0
    counted_cases = set()
    for receipt in receipts:
        role = roles.get(receipt.get("role"))
        if role is None or receipt.get("request_parity") != "matched" or receipt.get("comparable_pair") is not True:
            continue
        case_id = receipt.get("case_id")
        if isinstance(case_id, str) and case_id:
            key = (receipt.get("role"), receipt.get("family"), case_id)
            if key in counted_cases:
                continue
            counted_cases.add(key)
        role["paired"] += 1
        role["unaided_passes"] += int(bool((receipt.get("control") or {}).get("ok")))
        role["assisted_passes"] += int(bool((receipt.get("assisted") or {}).get("ok")))
        role["observed_gains"] += int(receipt.get("observed_gain") is True)
        role["regressions"] += int(receipt.get("regression") is True)
        if _recent_receipt(receipt, now):
            role["paired_24h"] += 1
            role["observed_gains_24h"] += int(
                receipt.get("observed_gain") is True and receipt.get("regression") is not True)
            role["regressions_24h"] += int(receipt.get("regression") is True)
            role["autonomous_passes_24h"] += int(bool((receipt.get("control") or {}).get("ok")))
            role["observed_gains_per_elapsed_hour_24h"] = round(role["observed_gains_24h"] / 24, 4)
        if (receipt.get("control") or {}).get("ok"):
            role["highest_unaided_level"] = max(role["highest_unaided_level"] or 0,
                                               int(receipt.get("difficulty_level") or 1))
    path = worker.learning_dir / "retention_schedule.json"
    try:
        schedule = json.loads(path.read_text(encoding="utf-8")).get("items", []) if path.is_file() else []
    except (OSError, ValueError, AttributeError):
        schedule = []
    for row in schedule:
        role = roles.get(row.get("role")) if isinstance(row, dict) else None
        if role is None:
            continue
        role["retention_scheduled"] += int(row.get("status") in ("PENDING", "SCHEDULED"))
        role["retention_autonomous_passes"] += int(row.get("autonomous_retention_ok") is True)
        role["retention_assisted_passes"] += int(row.get("memory_assisted_ok") is True)
        generalization = row.get("zero_hint_generalization_ok")
        if row.get("generalization_case_id"):
            role["generalization_tests"] += 1
            role["generalization_passes"] += int(generalization is True)
    memory = MemoryStore(worker.memory_root)
    entries = memory.all_entries(PROJECT, include_common=False)
    for entry in entries:
        if "academy-work-observation" in entry.tags:
            role = roles.get(entry.author)
            if role:
                role["work_observations"] += 1
                role["work_independent_passes"] += int("independent-pass" in entry.tags)
                try:
                    references = json.loads(entry.body).get("references", [])
                except (ValueError, AttributeError):
                    references = []
                if any(isinstance(ref, str) and ref.startswith("curriculum-") for ref in references):
                    role["curriculum_work_observations"] += 1
                    role["curriculum_work_independent_passes"] += int("independent-pass" in entry.tags)
    cycles = worker.learning_dir / "pedagogical_cycles.jsonl"
    if cycles.is_file():
        with cycles.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                role = roles.get(row.get("role")) if isinstance(row, dict) else None
                if role is not None and type(row.get("practice_ok")) is bool:
                    role["practice_attempts"] += 1
                    role["practice_passes"] += int(row["practice_ok"])
                    outcome = row.get("practice_review_status", "legacy_unclassified")
                    if outcome not in ("legacy_unclassified", "no_production", "invalid_or_missing_review",
                                       "independence_unconfirmed", "pass", "revise"):
                        outcome = "legacy_unclassified"
                    counts = role["practice_review_outcomes"]
                    counts[outcome] = counts.get(outcome, 0) + 1
                    role["practice_independent_passes"] += int(
                        outcome == "pass" and row.get("model_diversity_achieved") is True
                        and row["practice_ok"] is True)
    return {
        "ok": True, "roles": roles, "academy_turns": worker.load_state().get("codex_academy_turn", 0),
        "reviewed_work_candidates": sum(CANDIDATE_TAG in row.tags for row in entries),
        "reviewed_work_assessed": sum(row.id.startswith("assessed-codex-work-") for row in entries),
        "paused": worker.pause_flag.exists(), "stopped": worker.stop_flag.exists(),
    }


def record_application(memory_root, agent, task, references, *, passed):
    """Record real reviewed work with recalled Academy references, without task content."""
    digest = hashlib.sha256(json.dumps([agent, task, references], ensure_ascii=False).encode()).hexdigest()
    memory = MemoryStore(memory_root)
    key = "work-use-" + digest
    if memory.get(PROJECT, key) is None:
        memory.record(Entry(
            id=key, project=PROJECT, kind="fact", title="Rappel Academy sur mission réelle",
            body=json.dumps({"references": references, "independent_pass": passed}),
            tags=("academy-work-observation", "independent-pass" if passed else "unconfirmed"),
            source=f"agent-cli-reviewed:sha256:{digest}", author=agent,
        ), actor="agent-cli-reviewed")
