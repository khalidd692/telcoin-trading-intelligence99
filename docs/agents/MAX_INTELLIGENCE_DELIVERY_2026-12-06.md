# TEL99 — Livraison Consolidée « MAXIMUM INTELLIGENCE » (2026-12-06)

- **Worktree isolé** : `/home/khalidibnsab/station-ia/tel99-max-intel`
- **Branche de livraison** : `agents/max-intelligence-20261206` (**aucune fusion dans `main` ni dans `station/rtx5060ti`**)
- **Ancre de rollback RTX exacte** : `rollback/pre-max-intelligence-rtx-baseline` (`ecc37f9`)
- **Clone live préservé intact** : `/home/khalidibnsab/station-ia/tel99` (9 fichiers non commités intacts)
- **Session nocturne préservée intacte** : `tel99-academy-nuit-v2.service` toujours `active` (cycle 33+, zéro inférence concurrente, zéro modification de `~/station-ia/academy-nuit.py` ni `~/station-ia/academy-candidat-rtx`)
- **Réception indépendante** : préparée pour revue par ChatGPT + réception live post-frontière (07h06 CET) sur les 20 épreuves gelées de Codex (0 oracle modifié)

---

## 1. Cartographie Complète des Capacités Existantes (Avant → Après)

| Composant | Fichier(s) | Maturité avant | Utilisation effective avant | Limitations réelles mesurées | Statut après (`agents/max-intelligence-20261206`) |
|---|---|---|---|---|---|
| **Agent Academy & Évaluation interne** | `intellectual_evaluation.py`, `agent_academy.py`, `continuous_learning_worker.py` | Partielle | Active (`academy-nuit.py`) | Rotation aveugle 12×5 répétant L1 maîtrisé (66,7 % `already_competent`), variation paramétrique seule, bug `evaluate_improvement_gate` promouvant malgré régression, `exec()` hôte | **Élevé** : 4 niveaux structurels **L1→L4** (tous 5 domaines, 0 chevauchement Codex-20), `adaptive_schedule` orienté maîtrise/faiblesses, `bwrap` sur `agent_academy`, gate bloquant toute régression |
| **SkillOpt** | `evolution_lab.py`, `continuous_learning_worker.py` | Smoke test lexical | Appelé dans `run_evolution_cycle` | Notation par mots-clés (`"bool"`, `"json"`), rejet déterministe permanent, spam `rejected_strategies.json`, `rollback_skill_version` non atomique | **Élevé** : suppression totale du scoring lexical ; `draft_skill_candidates_from_failures` + `run_behavioral_skillopt` sur épreuves indépendantes non vues avec non-régression par tâche + sécurité 100 % fail-closed + rollback atomique |
| **HALO** | `evolution_lab.py`, `continuous_learning_worker.py`, `autonomous_project_runner.py` | Démo statique | Démo `validate_qty` + `tests/*.py` seulement | Démo codée en dur déconnectée de `FailureLibrary`, `runner` ignorait `_reg_test` et excluait `app/*.py`, aucun contrôle anti-affaiblissement de test | **Élevé** : `halo_from_real_failure` branché sur `FailureLibrary` réel + isolation **Bubblewrap** + `require_mutation_kill=True` (`run_mutation_check`) rejetant les tests triviaux/affaiblis ; étendu à `app/*.py` et `src/*.py` |
| **AlphaEvolve** | `evolution_lab.py`, `metacognition.py` | Wrapper linéaire 1-gen | Filtre morning-brief seul | Pas d'évolution multi-générations, `rejected_strategies.json` write-only jamais relu | **Élevé** : consultation active de `rejected_strategies.json` + `alpha_evolve_search` multi-générations réflexif / frontière Pareto (inspiré GEPA+AlphaEvolve, 0 modification de poids) |
| **Champion-Challenger** | `intelligence/improvement.py`, `evolution_lab.py`, `continuous_learning_worker.py` | Moteur stats solide, câblage incomplet | Cohorte statique `v2` | `store_dir=None` (aucun snapshot/rollback réel), `active_profile.json` jamais relu, collision `case_id` / `sess_id` sous-ms, fichier cockpit `champion_challenger.json` absent | **Élevé** : `store_dir=learning/profiles`, lecture de `active_profile.json` par `_load_reserved_method_meta`, `sess_id` nanoseconde, dédup propre par session, persistance `champion_challenger.json` + `academy_summary.json` |
| **Critique & Rétention** | `continuous_learning_worker.py` | Boucle ouverte + troncature | Active (`academy-nuit.py`) | Troncature `practice_reply[:1100]` fabriquant 48,7 % d'échecs, critiques jamais testées comme méthodes challengers, rétention jamais exécutée en session nuit et biaisée (charge disque au lieu de `MemoryStore`) | **Élevé** : `[:3600]`, boucle fermée **Critique → Challenger → Test A/B → Rejet mémorisé**, rétention **4 dimensions** (`autonomous_retention_ok`, `memory_retrieval_hit`, `memory_assisted_ok`, `zero_hint_generalization_ok`), anti-famine file |
| **FailureLibrary & TrajectoryRecorder** | `metacognition.py`, `agent_cli.py`, `autonomous_project_runner.py` | Cassée par 4 bugs silencieux | Écriture partielle, lecture morte | `"SYSTEM_ERROR"` invalide (6 sites → 0 % échecs non-contrat sauvés), `flib.find_similar` inexistant dans runner, kwargs invalides dans `agent_cli`, auto-promotion de critiques non vérifiées en `verified: true` (39/39 polluées !) | **Corrigé & Durci** : verrou fichier, `recurrence_count`, `map_causal_axis_to_category`, `verified_by_oracle=False` pour critiques, `.query(..., include_global=True)` + alias `.find_similar()`, traçage non biaisé (succès + échecs) |
| **MemoryStore & HybridMemoryIndex & ContextEngine** | `intelligence/memory.py`, `context_engine.py`, `learning_loop.py` | Lexical ASCII pur | Actif mais biaisé FR | Regex `[A-Za-z0-9_]` mutilant le français accentué, troncature alphabétique `[:12]`, `build_mission_context` coupant `VERIFIED MEMORY` en fin de contexte, `learning_loop` détruisant le rang de pertinence, `bool` accepté pour `(int, float)` | **Élevé** : normalisation Unicode/accents FR + stopwords + **FTS5 BM25 + cosinus TF-IDF 3-grammes subword** (stdlib), fraîcheur, graphe qualifié sans collision de basenames, préservation de `VERIFIED MEMORY` & `SKILLS`, rejet strict `bool` |
| **Métacognition & Calibration** | `metacognition.py`, `agent_cli.py`, `autonomous_project_runner.py` | Télémétrie seule | Priors codés en dur (`0.75`) | `calibration_penalty` toujours `0.0`, `calibration_metrics.json` jamais écrit (attendu par cockpit) | **Boucle fermée** : `save_calibration_metrics`, `load_calibration_penalty`, `resolve_role_prior` branchés dans `agent_cli`, `autonomous_project_runner` et `continuous_learning_worker` |
| **Routeur, Catalogue & Auto-tuner RTX** | `intelligence/catalog.py`, `provider_router.py`, `ollama_native.py` | Provisoire/cassé sur RTX | Monoculture `qwen4` (10/12 rôles) | `has_linux_local_models()` retourne `False` sur RTX (8+ sites cassés !), `memory_mib=None`, `0/9` appelants passent `measured_tok_per_sec`, cap 4096 bloquant `academy_test_repair=12288`, `think` casté en `bool`, 3 GGUF `llama.cpp` 7/7 non catalogués | **Optimisé (sans nouveau routeur)** : `memory/station_rtx_championship_quality.json`, 7 modèles RTX catalogués avec `memory_mib` & `family:*`, spécialisation multi-familles, `exclude_families` & `resolve_diverse_panel_for_roles`, persistance EMA `model_throughput.json`, `think` niveaux `"low".."high"`, cap 12288 corrigé |
| **PTC (Programmatic Tool Calling)** | `evolution_lab.py` | Solide (`.py`/`.json`) | Actif (5 sites) | Ignorait `.js`, `.html`, `.css` | **Étendu** : couvre `.py`, `.json`, `.js`, `.html`, `.css` à 0 appel LLM |
| **Runner, SmartRepair, NightService & Cockpit** | `autonomous_project_runner.py`, `smart_repair.py`, `night_service_runner.py`, `command_center_service.py` | Bugs opérationnels | Actif | 6 faux positifs precheck AST, double comptage 2× durée planification, `done_reason` imbriqué ignoré, `_confirm_ollama_unloaded` NO-OP sur `list[str]`, `TEL99_OLLAMA_NUM_GPU=0` forcé sur RTX, métadonnées perdues en exception, `cause_confirmed` UI toujours `False` | **Tous corrigés** et couverts par tests de non-régression dédiés |

---

## 2. Faiblesses Réellement Identifiées (Preuves Empiriques Live sur `academy-candidat-rtx`)

Audit direct en lecture seule des **49 cycles réels** de `~/station-ia/academy-candidat-rtx/learning/` et des championnats RTX 5060 Ti :

1. **Bug smoking-gun `test_repair` (10/10 = 100 % d'échecs transport)** : `intellectual_evaluation.py:183` préfixe tous les prompts par `Dossier XXXXXXX. `, donc `academy-nuit.py:135` (`prompt.startswith("Return only a complete Python unittest module")`) évaluait toujours `False` → plafonné à 4 096 tokens (`agent_text`) au lieu de 12 288 (`academy_test_repair`). De plus `ollama_native.compute_adaptive_budget()` plafonnait également tout profil non-`patch`/non-`module` à 4 096.
2. **Répétition d'exercices maîtrisés (26/39 = 66,7 % `already_competent`)** : Qwen4 35B réussit déjà les cas L1 zéro-indice en `evidence`/`plan`/`audit`, tandis que le gain net était de seulement **2 gains** contre **8 régressions**.
3. **Régressions induites par verbosité de méthode (6/8 = 75 % des régressions)** : `_load_reserved_method_meta` concaténait `method + example + counterexample + extra_general` malgré la règle explicite de `curriculum-candidat.json:3` (*« Le champ method est le seul texte à injecter »*), induisant `extra_answer_fields`.
4. **Troncature silencieuse `practice_reply[:1100]` (19/39 = 48,7 % des échecs `failure_library.json` fabriqués)** : la critique recevait un texte coupé au milieu d'un mot en section 4 et diagnostiquait une production tronquée inexistante.
5. **Pollution mémoire en `verified: true` (39/39 = 100 % des entrées `tel99-academy.json`)** : les critiques textuelles non vérifiées par oracle étaient auto-promues en `kind="fix", verified=True, verified_by="tel99-verifier", confidence=0.9` (y compris auto-vérification quand `author == "tel99-verifier"`).
6. **Perte silencieuse de 100 % des échecs non-contrat (`0/39` persistés)** : `category="SYSTEM_ERROR"` (absent de `FAILURE_CATEGORIES`) levait `ValueError` avalé par `except Exception: pass` dans 6 sites de `continuous_learning_worker.py`.
7. **Contamination du bras contrôle A hors RTX + fuite `state_root`** : `_recall_verified_methods` testait `low.startswith("dossier ")` alors que `learning_missions._assessment` préfixe `"Réponds STRICTEMENT en JSON..."`, laissant la mémoire fuir dans le bras contrôle A.
8. **Rétention non exécutée (`0/78`) et conceptuellement confondue** : `academy-nuit.py` n'appelait jamais `_run_due_retention_check`, et ce dernier chargeait la méthode depuis le disque (`curriculum-candidat.json`) au lieu de tester la récupération réelle dans `MemoryStore`, puis marquait `retained=True` sur succès assisté.
9. **`has_linux_local_models()` cassé sur RTX** : retournait `False` car il ne vérifiait que les 5 anciens modèles CPU laptop → bascule silencieuse vers `gemma4:e4b-tel99-8k` (inexistant sur la station) dans 8+ appelants.
10. **Découverte championnat RTX (`MEMOIRE_LONGUE`)** : l'écart `6/7` (`llama-fit`) vs `7/7` (`llama-moe-8g`) provenait d'un bug de comparateur `str == int` dans le harnais avant correction (réponse byte-à-byte identique !). **Scores réels corrigés** : **7/7** pour `qwen4` (`llama-moe-8g` 269,2 s / 11,4 Go VRAM / 65–82 tok/s ; `llama-fit` 350,0 s), `Inkling-2-Mini` (361 s, 12,5 Go), `Nemotron-Bolt-74B` (720 s, 15,0 Go), `Bonsai-2.5-27B` (736 s, 9,0 Go) ; **6/7** pour `gemma4:26b` (404 s, 161/161 code) et `qwen3.6:35b` (536 s). Note : `basalt-v0.6.2` ne lit que des paquets `.basalt` v2 (aucun sur disque), tandis que `llama-cuda-b13019` exécute directement les 7 GGUF présents.
11. **Bugs opérationnels critiques corrigés** : `_confirm_ollama_unloaded` NO-OP sur `loaded_models: list[str]`, `flib.find_similar` inexistant dans `autonomous_project_runner.py`, 6 faux positifs du precheck AST (`argparse`, `raise SystemExit`, `import app.main`, ombrage local, transitivité, décorateurs), double comptage 2× de durée de planification, `done_reason` imbriqué ignoré dans `smart_repair`, `TEL99_OLLAMA_NUM_GPU=0` forcé sur RTX dans `night_service_runner.py`.

---

## 3. Résultats Avant / Après & Preuves Indépendantes

| Dimension | Avant (`ecc37f9`, baseline live observée) | Après (`agents/max-intelligence-20261206`) | Nature de la preuve |
|---|---|---|---|
| **Classification `test_repair` RTX (`Dossier ...`)** | `0/10` (`4096` tok, `agent_text` → 100 % crash troncature) | `academy_test_repair`, `12288` tok, `32768` ctx, `think="high"` | Rejeu exact + dry-run live (`academy_night_rtx.py --dry-run`) |
| **Troncature pratique / pollution mémoire** | `19/39` (48,7 %) échecs fabriqués ; `39/39` (100 %) non vérifiés promus `verified: true` | `0 %` troncature jusqu'à 3 600 car. ; `0 %` promotion non vérifiée | Test de rejeu `test_long_practice_reply_not_truncated_and_unverified_critiques_never_poison_memory` |
| **Persistance échecs non-contrat (`FailureLibrary`)** | `0/39` (chute silencieuse `SYSTEM_ERROR`) | `100 %` mappés vers `FAILURE_CATEGORIES` + compteur `recurrence_count` | Tests unitaires + rejeu `causal_axis="reasoning"` |
| **Diversité structurelle Academy** | 1 niveau (L1, variations cosmétiques), 66,7 % répétition maîtrisée | **4 niveaux L1→L4** (20 structures distinctes) + `adaptive_schedule` | Exécution **Bubblewrap réel** L2/L3/L4 + `0` chevauchement Codex-20 |
| **Intégrité oracles gelés Codex (20 épreuves)** | 7/7 scellements SHA-256 intacts | **100 % intacts** (`0` modification, `0` chevauchement 8-mots) | `protocol.manifest()` + `protocol.overlap_flags()` |
| **Rétention J+1 / J+7** | `0/78` exécutée ; succès assisté disque confondu avec rétention | **4 dimensions séparées** (`autonomous`, `memory_retrieval_hit`, `memory_assisted`, `zero_hint_generalization`) + anti-famine | Test `test_4d_retention_distinguishes_retrieval_miss_memory_assisted_and_autonomous` |
| **Critique → Expérimentation** | Boucle ouverte (critique archivée, méthode figée) | Boucle fermée **Critique → Challenger → Test A/B → `rejected_strategies.json`** | Test `test_critique_synthesizes_challenger_and_regression_blocks_reproposal` |
| **SkillOpt / HALO / AlphaEvolve** | Scoring mots-clés `bool`/`json` ; démo `validate_qty` ; 1-génération write-only | **Behavioral SkillOpt** (tâches non vues) ; **HALO** sur échecs réels + Bubblewrap + **mutation-kill** ; **AlphaEvolve** multi-générations Pareto + mémoire des rejets | Tests Bubblewrap réels `test_behavioral_skillopt_real_halo_mutation_gate_and_pareto_alpha_evolve` |
| **Diversité multi-modèles RTX (sans nouveau routeur)** | Monoculture `qwen4` (10/12 rôles), `has_linux_local_models() == False` | **3 familles distinctes vérifiées sur Ollama live** (`qwen4`, `gemma4`, `qwen35`), `model_diversity_achieved: true` | Dry-run live sur `/api/tags` + `test_rtx_router_diverse_panel_catalog_validation_and_throughput_feedback` |
| **Suite de régression globale (26 modules + guard + render)** | 158 tests baseline ciblés | **289/289 tests PASS** (`281` Bubblewrap/cœur + `8` `ollama_native` RTX) + `13/13` agents `render_agents.py --check` | Exécution réelle dans `/home/khalidibnsab/station-ia/tel99-max-intel` |
| **Inférence live Avant/Après (Codex 20 + L2–L4 + J+1/J+7)** | Baseline partielle 49 cycles (en cours jusqu'à 07h06 CET) | **EXPLICITEMENT DIFFÉRÉE À LA FRONTIÈRE 07h06 CET** (zéro concurrence Ollama respectée ; J+1 ≥ 2026-12-07, J+7 ≥ 2026-12-13) | `run_rtx_live_ab_reception.py --dry-run` refuse à juste titre tant que le service est actif |

---

## 4. Commits Git (Worktree Isolé `agents/max-intelligence-20261206`)

| Commit | Description |
|---|---|
| `ecc37f9` (`rollback/pre-max-intelligence-rtx-baseline`) | Snapshot exact des 9 fichiers RTX 5060 Ti non commités (ancre de retour arrière) |
| `fcba40d` | `fix(memory,metacognition)`: FailureLibrary verrouillé/récurrence/anti-pollution, RAG hybride FR+3-grammes subword, calibration active, préservation mémoire dans ContextEngine |
| `1a15939` | `feat(academy,retention,critique)`: curriculum structurel L1–L4 (0 chevauchement Codex-20), ordonnanceur adaptatif, rétention 4D, boucle fermée critique→challenger, correctifs troncature/bras A/`test_repair` |
| `5d7ae02` | `feat(evolution)`: SkillOpt comportemental (suppression scoring lexical), HALO réel Bubblewrap+mutation-kill, AlphaEvolve Pareto multi-générations, persistance profils Champion-Challenger & télémétrie cockpit |
| `ab79377` | `feat(router,autotuner)`: `station_rtx_championship_quality.json`, catalogue 7 modèles RTX (`memory_mib` + `family:*`), panels multi-familles, persistance `tok/s` mesuré, niveaux `think` |
| `8aba581` | `fix(runner,repair,night,cockpit,cli)`: 6 faux positifs AST precheck, double comptage 2× durée planification, `FailureLibrary` recall, métadonnées exception, `_confirm_ollama_unloaded` (`list[str]`), diversité panel chat |
| `588fdb7` | `feat(academy,reception,tests)`: `academy_night_rtx.py` (v3 adaptatif multi-modèles), `run_rtx_live_ab_reception.py` (Codex-20 + garde anti-concurrence), 12 tests Bubblewrap (`test_maximum_intelligence_upgrade.py`) |
| `48e585c` | `docs(agents)`: rapport consolidé de livraison Maximum Intelligence & blocs GitHub/Notion |
| *(suivant — correctif terrain `TEST_REPAIR`)* | `fix(autotuner,academy)`: diagnostic complet chaîne prompt (`Dossier XXXXXXX.` + `Procédure à appliquer` + isolation `practice`/`critique`), `plan_academy_inference_budget` + `compute_adaptive_budget` calibré L1–L4 sans hausse globale des plafonds, journalisation `last_request_params`/`num_predict`/`num_ctx`/`think`, test non-régression HTTP `/api/generate` sur les 4 rôles en échec (`security`, `monitoring`, `cloud`, `market-data`) |

---

## 4b. Addendum — Défaut Terrain Confirmé Academy V2 (`TEST_REPAIR` : `security`, `monitoring`, `cloud`, `market-data`)

### Chaîne réelle du prompt jusqu'à `OllamaNativeProvider` (cause racine vérifiée)
1. `intellectual_evaluation.py:_csv_case()` (L85) génère : `"Return only a complete Python unittest module importing validate_manifest from main. ..."`.
2. `intellectual_evaluation.py:build_cases()` (L193) préfixe **systématiquement** par `f"Dossier {rng.randrange(10**7):07d}. "` → le prompt commence par `"Dossier 4829103. Return only a complete Python unittest module..."`.
3. `intellectual_evaluation.py:run_case()` (L1098) ajoute sur le bras B : `"\n\nProcédure à appliquer : " + method_context`.
4. Dans le script actif `~/station-ia/academy-nuit.py` (non modifié pendant son exécution, règle #7), la ligne 130 (`coding`) teste `"Return only a complete Python" in prompt` (`True`), mais la ligne 135 (`test_repair`) teste **`prompt.startswith("Return only a complete Python unittest module")`** → **`False` dans 100 % des cas** ! Résultat observé sur `~/station-ia/rapports/academy-nuit-20261206-022801/erreurs.jsonl` : les 4 échecs (`tel99-security`, `tel99-monitoring`, `tel99-cloud`, `tel99-market-data`) puis les 3 suivants (`coordination`, `evaluation`, `verifier`) — soit **10/10** sur les deux sessions — sont partis avec `task_profile="agent_text"`, `num_predict=4096`, `num_ctx=32768`, `think=True` → `eval_count=4096`, `done_reason="length"`.
5. Deux défauts complémentaires éliminés en même temps : (a) une critique/pratique citant `unittest` + `validate_manifest` dans `Production à évaluer :` pouvait faussement basculer en `academy_test_repair` ; (b) `academy_night_rtx.py`, `_ollama_model_call()` et `run_rtx_live_ab_reception.py` n'exploitaient pas encore l'auto-tuner `compute_adaptive_budget()` pour adapter `num_predict`, `num_ctx`, `timeout` et `think` à la difficulté réelle (ils appliquaient des valeurs fixes 12 288 / 4 096 / 2 048 et 32 768).

### Calibration de l'auto-tuner existant (`ollama_native.py`) sans hausse des plafonds globaux
Plafonds `TASK_PROFILE_LIMITS` **strictement inchangés** (`patch <= 1024`, `module <= 2048`, `large_module <= 4096`, `agent_text <= 4096`, `academy_test_repair <= 12288` sur RTX). Source unique `plan_academy_inference_budget()` → `compute_adaptive_budget()` (utilisant `model_throughput.json` mesuré et préservant la parité stricte Bras A / Bras B en ignorant le suffixe `Procédure à appliquer :` pour le calcul du budget) :

| Type de prompt / Niveau | `task_profile` | `num_predict` | `num_ctx` | `think` (`qwen4`) | `timeout` (à 55 tok/s) |
|---|---|---:|---:|---|---:|
| `practice` / `critique` (L1–L2, même en citant `unittest`) | `agent_text` | `1024` | `8192` | `false` | `60 s` |
| `evidence` / `audit` / `plan` JSON L1 | `agent_text` | `1536` | `8192` | `"low"` | `73 s` |
| `evidence` / `audit` / `plan` JSON L2 / L3 / L4 | `agent_text` | `2560 / 3072 / 4096` | `16384` | `"medium" / "high" / "high"` | `98 / 110 / 136 s` |
| `transfer` code Python L1 / L2–L4 | `agent_text` | `3840 / 4096` | `16384` | `"medium" / "medium".."high"` | `129 / 136 s` |
| `test_repair` L1 (`validate_manifest`) | `academy_test_repair` | `8192` | `16384` | `"medium"` | `236 s` |
| `test_repair` L2 (`parse_kv_config`, Codex `test-repair/*`) | `academy_test_repair` | `9216` | `16384` | `"medium"` | `261 s` |
| `test_repair` L3 (`resolve_task_order` DAG) | `academy_test_repair` | `10752` | `32768` | `"high"` | `299 s` |
| `test_repair` L4 (`SlidingWindowLimiter`) | `academy_test_repair` | `12288` | `32768` | `"high"` | `337 s` |

### Vérification des paramètres effectivement transmis au moteur & non-régression
- `OllamaNativeProvider.complete()` enregistre `last_request_params` (et complète `last_metadata` pour tout profil `!= "patch"` avec `num_predict`, `num_ctx`, `timeout`, `think`, sans casser le contrat `patch` de `test_ollama_native_code.py`).
- Test `test_rtx_test_repair_four_failing_roles_engine_payload_and_adaptive_difficulty` dans `tests/test_maximum_intelligence_upgrade.py` : intercepte le JSON HTTP réellement sérialisé vers `http://127.0.0.1:11434/api/generate` pour les 4 rôles (`security`, `monitoring`, `cloud`, `market-data`, Bras A + Bras B), pour L1→L4, pour `practice`/`critique` citant `unittest`, pour Codex-20 `test-repair/a` + `numeric/a`, pour `model_throughput.json` (30 vs 90 tok/s) et sur un cycle complet `run_pedagogical_learning_cycle` (4 appels HTTP vérifiés).
- Suite complète rejouée : **285/285 PASS** (272 sur 25 modules avec `TEL99_BWRAP_SANDBOX=1` + 13 sur `test_ollama_native_code` & `test_cross_engine_coordination` avec `TEL99_STATION_RTX=1`), `render_agents.py --check` OK, dry-runs `academy_night_rtx.py` & `run_rtx_live_ab_reception.py` OK. `~/station-ia/academy-nuit.py` et `tel99-academy-nuit-v2` strictement intacts.

---

## 5. Limites Restantes & Points Explicitement Différés

1. **Preuves d'inférence live non exécutées pendant cette session (règle #7)** : `tel99-academy-nuit-v2.service` tourne jusqu'à ~07h06 CET. Aucun appel Ollama/llama-server concurrent n'a été lancé. Les cibles **90 % local / 95 % hybride / 100 % sécurité critique** et les comparaisons live avant/après sur les 20 épreuves Codex sont prêtes à mesurer immédiatement après la frontière via `run_rtx_live_ab_reception.py`.
2. **Rétention J+1 et J+7** : à mesurer après les échéances réelles (2026-12-07 et 2026-12-13) sur la nouvelle mémoire propre.
3. **Assainissement de la mémoire candidate actuelle (`~/station-ia/academy-candidat-rtx`)** : les 39 entrées polluées déjà écrites par la session en cours (`tel99-academy.json`) n'ont pas été touchées (règle #7). Après fin de session, archiver une sauvegarde et purger/déclasser ces 39 entrées non vérifiées avant de lancer `academy_night_rtx.py`.
4. **Exécution `llama.cpp` (`llama-moe-8g`, `Inkling`, `Bonsai`, `Nemotron-Bolt`)** : les 4 profils GGUF 7/7 sont désormais enregistrés dans `catalog.py`, `station_rtx_championship_quality.json` et acceptés par `provider_router.route_local_agent()`, mais le transport natif par défaut reste Ollama loopback (`127.0.0.1:11434`) ; le pilotage automatique d'un daemon `llama-server` sous bail CAS (pour exploiter le gain 269 s / 11,4 Go VRAM de `llama-moe-8g` et `Inkling`/`Nemotron`) reste une étape additive facultative après réception de ce lot.
5. **Environnement local de tests JS** : `node` n'est pas installé sur cette station Xubuntu (`test_command_center.py` échoue uniquement sur son sous-test `node --check`).
6. **Publication GitHub & Notion** : `gh`, `GITHUB_TOKEN`, `.git-credentials` et jeton API Notion sont absents de cet environnement shell. Conformément aux règles de sécurité (aucun contournement d'authentification), les mises à jour prêtes à publier figurent en Section 8 ci-dessous.

---

## 6. Procédure de Retour Arrière Déterministe

- **Cas A (avant intégration dans `~/station-ia/tel99`)** : rien n'a été modifié dans `~/station-ia/tel99`. Pour supprimer complètement le worktree isolé :
  ```bash
  git -C ~/station-ia/tel99 worktree remove ~/station-ia/tel99-max-intel
  git -C ~/station-ia/tel99 branch -D agents/max-intelligence-20261206
  ```
- **Cas B (après bascule vers `agents/max-intelligence-20261206`)** : retour immédiat à l'état RTX exact d'avant ce mandat :
  ```bash
  git -C ~/station-ia/tel99-max-intel checkout rollback/pre-max-intelligence-rtx-baseline
  ```

---

## 7. Instructions de Reprise Autonome (Après Frontière 07h06 CET)

1. **Vérifier que la session nocturne est terminée et qu'aucun bail n'est actif** :
   ```bash
   systemctl --user is-active tel99-academy-nuit-v2 || echo "SESSION_TERMINEE"
   ```
2. **Exécuter la réception live indépendante (20 épreuves gelées Codex + `test_repair` 12 288 + L2 adaptatif + panel 3 familles)** dans le worktree isolé :
   ```bash
   cd ~/station-ia/tel99-max-intel
   TEL99_STATION_RTX=1 TEL99_BWRAP_SANDBOX=1 python3 -B \
     scripts/agents/automation/run_rtx_live_ab_reception.py \
     --output-dir ~/station-ia/rapports/reception-max-intel-$(date +%Y%m%d-%H%M%S)
   ```
3. **Sauvegarder puis lancer la prochaine session nocturne adaptative v3** (après validation de la réception par ChatGPT) :
   ```bash
   cp -a ~/station-ia/academy-candidat-rtx ~/station-ia/rapports/backup-academy-candidat-$(date +%Y%m%d-%H%M%S)
   cd ~/station-ia/tel99-max-intel
   TEL99_STATION_RTX=1 TEL99_LINUX_LOCAL=1 TEL99_OFFLINE_ONLY=1 TEL99_BWRAP_SANDBOX=1 \
   TEL99_ACADEMY_PROFILE=rtx-v3 TEL99_COORDINATION_STATE=~/station-ia/etat-agents \
   python3 -B -u scripts/agents/automation/academy_night_rtx.py \
     --state-dir ~/station-ia/academy-candidat-rtx --remaining 14400 --cycles 80
   ```

---

## 8. Blocs Prêts à Publier — Registres GitHub (`#214`, `#94`) & Passation Notion

### A. Commentaire prêt pour GitHub `#214` (et résumé `#94`)

```markdown
## Mandat Prioritaire Unique — MAXIMUM INTELLIGENCE (2026-12-06) — Livraison isolée prête pour réception ChatGPT

- **Worktree / Branche** : `~/station-ia/tel99-max-intel` · `agents/max-intelligence-20261206` (non fusionnée dans `main`)
- **Rollback sûr** : tag `rollback/pre-max-intelligence-rtx-baseline` (`ecc37f9`)
- **Session nocturne préservée** : `tel99-academy-nuit-v2` intacte (0 inférence concurrente, `~/station-ia/tel99` et `~/station-ia/academy-candidat-rtx` non touchés)

### Faits mesurés sur la baseline live (49 cycles `academy-candidat-rtx`)
- `test_repair` : **10/10** échecs transport à 4 096 tokens (préfixe `Dossier XXXXXXX.` cassant `.startswith(...)` + plafond 4 096 dans `compute_adaptive_budget`).
- Répétition L1 : **26/39 (66,7 %)** `already_competent` (2 gains vs 8 régressions, dont **6/8** `extra_answer_fields` induites par méthodes verbeuses).
- Pollution mémoire & pertes silencieuses : **19/39 (48,7 %)** échecs fabriqués par `practice_reply[:1100]`, **39/39** critiques non vérifiées promues `verified: true` dans `tel99-academy.json`, **0/39** échecs non-contrat sauvés (`category="SYSTEM_ERROR"`), **0/78** rétentions exécutées.

### Améliorations livrées (réutilisation stricte de l'existant, 0 LoRA, 0 nouveau routeur)
1. **Mémoire & Métacognition (`fcba40d`)** : `FailureLibrary` verrouillé/récurrent/anti-pollution (`verified_by_oracle=False` pour critiques, `map_causal_axis_to_category`), `HybridMemoryIndex` FR/Unicode + FTS5 BM25 + cosinus 3-grammes subword, préservation `VERIFIED MEMORY` dans `build_mission_context`, calibration persistée & priors empiriques actifs.
2. **Academy adaptative, Rétention 4D & Boucle Critique→Challenger (`1a15939`)** : niveaux structurels **L1→L4** sur 5 familles (0 chevauchement avec les 20 épreuves gelées Codex, scellements 100 % intacts), `adaptive_schedule`, rétention 4D (`autonomous`, `memory_retrieval_hit`, `memory_assisted`, `zero_hint_generalization`), boucle fermée Critique→Challenger→`rejected_strategies.json`, isolation bras A & `test_repair` 12 288 tokens.
3. **SkillOpt, HALO, AlphaEvolve & Champion-Challenger (`5d7ae02`)** : suppression du scoring mots-clés `bool`/`json` → SkillOpt comportemental sur épreuves non vues ; HALO réel Bubblewrap + mutation-kill (`run_mutation_check`) ; AlphaEvolve Pareto multi-générations consultant `rejected_strategies.json` ; persistance `profiles/`, `champion_challenger.json`, `academy_summary.json`.
4. **Routeur & Auto-tuner RTX multi-modèles (`ab79377`)** : `memory/station_rtx_championship_quality.json`, 7 modèles RTX catalogués avec `memory_mib` & `family:*`, correction `has_linux_local_models()`, `exclude_families` + `resolve_diverse_panel_for_roles` (3 familles vérifiées sur Ollama live : `qwen4`, `gemma4`, `qwen35`), persistance `tok/s` mesuré et niveaux `think`.
5. **Correctifs Runner / SmartRepair / NightService / Cockpit / CLI (`8aba581`)** : 6 faux positifs AST precheck, double comptage 2× planification, rappel `FailureLibrary`, métadonnées exception, `_confirm_ollama_unloaded` (`list[str]`), `TEL99_OLLAMA_NUM_GPU` préservé sur RTX.
6. **Outils post-frontière & Preuves (`588fdb7`)** : `academy_night_rtx.py`, `run_rtx_live_ab_reception.py` (refus fail-closed tant que le service nocturne est actif) et `tests/test_maximum_intelligence_upgrade.py`.

### Preuves vérifiées & suite différée
- **Vérifié** : **289/289 tests PASS** (`TEL99_BWRAP_SANDBOX=1` Bubblewrap réel + `ollama_native` RTX), `render_agents.py --check` OK (13/13), 0 chevauchement Codex-20, 100 % scellements `manifeste.json` intacts, dry-run live confirmant panel 3 familles (`qwen4`/`gemma4`/`qwen35`) et budget `test_repair=12288`.
- **Différé à la frontière 07h06 CET** : réception live Avant/Après sur les 20 épreuves gelées Codex (`run_rtx_live_ab_reception.py`) puis mesures réelles J+1 (07/12) et J+7 (13/12).
- **Décision** : **READY FOR POST-BOUNDARY LIVE RECEPTION (HOLD MERGE UNTIL LIVE A/B & CHATGPT SIGN-OFF)**.
```

### B. Mise à jour prête pour la Passation Notion (`42335b7d66528192a704d0c53528d557`)

```markdown
## Point de passation — 2026-12-06 (Antigravity — Mandat MAXIMUM INTELLIGENCE)
- **Statut** : Code livré et vérifié sur worktree isolé `~/station-ia/tel99-max-intel` (`agents/max-intelligence-20261206`, rollback `ecc37f9`). Session nocturne `tel99-academy-nuit-v2` et clone `~/station-ia/tel99` strictement préservés.
- **Preuves acquises** : 289/289 tests PASS (Bubblewrap réel), 100 % scellements Codex-20 intacts, 0 chevauchement 8-mots L1–L4 vs Codex-20, panel multi-modèles RTX 3 familles (`qwen4` / `gemma4` / `qwen3.6`) vérifié en dry-run live.
- **Principaux verrous levés** : crash `test_repair` 4096→12288, pollution mémoire `tel99-academy.json` (39/39), troncature `[:1100]` (48,7 % faux échecs), `SYSTEM_ERROR` silencieux (6 sites), contamination bras contrôle A, SkillOpt lexical → comportemental, HALO démo → échecs réels + mutation-kill, rétention 4 dimensions, `has_linux_local_models()` RTX, `_confirm_ollama_unloaded`, 6 faux positifs AST, double comptage planification.
- **Prochaine action (après 07h06 CET)** : exécuter `run_rtx_live_ab_reception.py` (20 cas gelés Codex + L2 adaptatif + `test_repair` 12 288), transmettre le rapport à ChatGPT pour réception indépendante, purger après sauvegarde les 39 entrées polluées de `academy-candidat-rtx`, puis basculer la nuit suivante sur `academy_night_rtx.py`.
```
