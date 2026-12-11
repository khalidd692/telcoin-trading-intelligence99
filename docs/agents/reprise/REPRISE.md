# TEL99 — POINT DE REPRISE UNIQUE — 11 décembre 2026

**Lire ce fichier avant toute action sur la tour.** Cette branche de passation est séparée du candidat testé sur Lenovo pour ne pas déplacer sa référence pendant les tests. Elle contient la procédure de réception isolée et toutes les décisions utiles. Ne pas fusionner cette branche de documentation comme si elle était le code de production.

## Versions et preuves

- Candidat technique : 70b5ffaa7449a529cc82f1b71aa5ac732e4cad05, branche `chatgpt/productivite-academy-20261211`, 24 commits supplémentaires par rapport à `831ab73c42d6e9268c327e2f89267dde5dfdeb57` (PR 220).
- `43b28634be21cdba84b2e4f7113abd841e642615` : 105 tests réussis sur Lenovo (rapport utilisateur).
- `ab28b22a9ec532e1d8d6fd1ba3a0db44a86af7f2` : 42 tests réussis, dont 5 nouveaux correctifs ciblés. Rapport utilisateur du 11/12 15:54 CET.
- `6f0dbc30255cae7bb18f0f8840511b6cd95e17fd` : leçons des missions revues redirigées vers l'Academy avant promotion.
- `70b5ffaa7449a529cc82f1b71aa5ac732e4cad05` : mode professionnel du collaborateur Codex, manifeste et empreintes des fichiers, contrôle indépendant, 8 contrats types documentés dans `docs/agents/PRODUCTION_PROFESSIONNELLE.md`. **Résultat de la dernière campagne Lenovo non reçu à la rédaction.** Ne pas déclarer ces deux derniers commits testés.
- Les rapports Lenovo restent locaux dans `~/TEL99-CONSOLIDATION-*`, `~/TEL99-FINAL-LENOVO-*` et `~/TEL99-PRODUCTION-PRO-*`. Le code GitHub permet de reconstruire les patches; les logs de test ne sont pas sauvegardés sur GitHub par la présente passation.

## Priorité unique

TEL99 Autonomous Economy : intelligence généraliste, raisonnement, apprentissage ciblé à partir de demandes professionnelles réelles et production par les 12 agents locaux. Premier paiement réel, puis objectifs progressifs 100/500/1000 EUR nets mensuels non garantis. Explorer largement (logiciels, automatisation, données, IA, QA, documentation, recherche, infrastructure, sécurité défensive, Web3, B2B) mais sélectionner une seule opportunité réalisable et rentable à la fois. M2/M3 sont des points de départ, pas une restriction.

## État des chantiers

1. Productivité Academy et formation corrective ciblée : code testé sur Lenovo, efficacité réelle à mesurer.
2. Exploitation multimodèle et GPU : qualification native et réutilisation bornée des paires; pilote opt-in, pas de qualification RTX réelle démontrée. Priorité locale, Codex cloud/Antigravity selon disponibilité et quotas. GPT-OSS en attente. Aucun téléchargement supplémentaire.
3. Intelligence collective : leçons candidates privées, transfert sur problème distinct, rétention; pas de promotion basée uniquement sur un avis modèle. Les anciens apprentissages actifs sont à préserver.
4. Production professionnelle : mode optionnel existant `codex_collaboration --professional --write`; exige fichiers privés et revue. L'intégrité ne prouve pas la correction fonctionnelle. Les tests indépendants par contrat, les performances et les nouveaux gains restent à démontrer. Pour projets complexes, réutiliser autonomous_project_runner et le routeur existant.
5. Économie : consolider le radar existant (12 canaux), registre et pont local sans duplication. M2 PME Data Shield Kit (22/22 tests rapportés), M3 Contract Diff Auditor (23/23), démo 12 contrôles rapportés. M2 audit CSV/données sensibles, rapport, corrections bornées; prix hypothétique 49 EUR. M3 comparaison contrats JSON, incompatibilités, tests et migration; prix hypothétique 79 EUR, YAML et anyOf/oneOf/allOf hors périmètre v1. Pas de garantie RGPD intégrale. NEAR, Apify, ComeUp, Upwork : pistes à revalider en direct; aucun contrat acquis. Dernier revenu rapporté 0 EUR.
6. Autonomie permanente : vérifier service/timer effectifs, reprise et état après reboot réel; ne pas assimiler timer transitoire à permanence.

## Tour : étape suivante

RTX 5060 Ti 16 Go, Ryzen 8700F, RAM 32 Go. Dépôt `~/station-ia/tel99-max-intel`, état `~/station-ia/etat-agents`. Des travaux locaux Codex/Antigravity peuvent être absents de GitHub (notamment bfebc11, 5bae912 et checkout cloture-tel99-2RV6FO). **Ne pas remplacer le dépôt local par GitHub.** Vérifier les sources des services et préserver toute modification ou historique local, même non publié.

Lancer `bash docs/agents/reprise/TEL99-reception-tour.sh` depuis une copie de la branche de passation sur la tour. Ce script prépare un clone consolidé, contrôle les sources identifiées et exécute des tests ciblés seulement avec bwrap hors réseau. Il ne déploie rien. En cas de conflit, dépôt sale, isolement absent ou test en échec, conserver le rapport et le clone. Examiner la couverture des services et des dépôts locaux avant tout déploiement, même si les tests passent.

Puis, sur la base du rapport réel : intégration contrôlée avec sauvegarde et rollback, qualification des modèles existants, réutilisation du pont économique existant, mission professionnelle sur données synthétiques puis demande réelle autorisée, mesure avant/après des 12 agents, test de reprise après reboot. STOP_ECONOMY, DRAFT_ONLY, protections thermiques, priorité propriétaire, CAS et état mémoire sont impératifs. Aucun compte, paiement, proposition, publication ou engagement externe sans autorisation. Ne pas désactiver les protections pour faire passer un test.

Pour retrouver le contexte dans une nouvelle conversation : « Reprise TEL99 sur la tour — lis docs/agents/reprise/REPRISE.md dans la branche chatgpt/reprise-tour-20261211. »
