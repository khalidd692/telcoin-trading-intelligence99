# Intégration Google AI Pro, Colab CLI et Gemini API (TEL99 Xubuntu)

## 1. Résumé & Décisions d'Architecture

- **Un seul routeur** : extension de [`provider_router.py`](../../scripts/agents/automation/provider_router.py) via le module dédié [`google_ai_pro.py`](../../scripts/agents/automation/google_ai_pro.py) (aucun routeur concurrent).
- **Priorité locale maintenue** : Ollama local reste prioritaire (`local-first`, `fail-closed`).
- **Générations API payantes désactivées** : `BILLING_PAID_API_DISABLED`, `allow_paid_api=False`, mode simulation contrôlé (`simulation_mode=True`) avec plafond local dur (`4,00 €` < plafond indicatif Google `5,00 €`) et compatibilité `CloudBudgetLedger`.
- **Accélérateurs GPU/TPU préparés mais désactivés** : `cpu-standard` et `cpu-highmem` actifs ; `gpu-t4`, `gpu-l4`, `gpu-a100`, `gpu-h100`, `gpu-g4`, `tpu-v5e1`, `tpu-v6e1` préparés avec temporisation 503 (`AcceleratorCooldownStore`) et désactivés par défaut.
- **Sécurité & Trousseau** : clé Gemini API via `SecretService` (`keyring`) uniquement — échec sécurisé (`GeminiKeyringError`) si verrouillé, aucun stockage en clair. Contournement `OAUTHLIB_RELAX_TOKEN_SCOPE=1` limité strictement aux sous-processus `colab`.
- **Propriété des sessions Colab** : suivi exclusif des sessions `tel99-mission-*` (`ColabSessionTracker`, `reconcile_colab_sessions()`), aucune action sur les sessions étrangères (ex. `m-s-euw4b6-asawxp45g726`).
- **Championnat 10 dimensions** : `GENERALIST_DIMENSIONS_10` et `build_hybrid_provider_comparison()` ajoutés à [`competency_matrix.py`](../../scripts/agents/automation/competency_matrix.py), sans fabrication de métriques ni entraînement LoRA.

## 2. Preuves & Tests Exécutés

- **P1 Colab CLI CPU réel** (`colab 0.8.0`) :
  - `colab usage` : `181.82 compute units` avant et après test (coût < `0.01` unité).
  - `tel99-p1-cpu-xfer` : création, upload `content/p1_input.json`, exécution Python `3.13.18` (2 vCPU, 12,7 Go RAM), download `content/p1_colab_result.json`, arrêt propre (`Session terminated`).
  - Limite constatée : `google.colab.ai` échoue en headless CLI (`TimeoutException: MODEL_PROXY_API_KEY ... Secrets can only be fetched when running from the Colab UI`).
- **Tests automatisés** (`tests/test_google_ai_pro_integration.py`, `tests/test_provider_router.py`, `tests/test_competency_matrix.py`) : **17/17 OK**.

## 3. Fichiers Modifiés / Créés

- `scripts/agents/automation/google_ai_pro.py` (nouveau)
- `scripts/agents/automation/provider_router.py` (étendu)
- `scripts/agents/automation/competency_matrix.py` (étendu)
- `tests/test_google_ai_pro_integration.py` (nouveau)
- `docs/agents/GOOGLE_AI_PRO_INTEGRATION.md` (nouveau)

## 4. Étapes Restantes (soumises à validation propriétaire)

1. Validation de la PR isolée sur `tel99/linux-integration`.
2. Activation manuelle éventuelle de `allow_paid_api=True` ou d'un profil GPU/TPU après levée des erreurs 503.
3. Mise à jour manuelle de la page Notion de passation si aucun connecteur Notion CLI/MCP n'est configuré dans la session locale.
