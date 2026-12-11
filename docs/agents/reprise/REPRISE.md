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

## Consolidation des trois conversations — complément du 11 décembre au soir

Point d'entrée unique : ce fichier. La comparaison GitHub du 11/12 confirme que la branche de reprise contient entièrement `chatgpt/productivite-academy-20261211` (un commit de documentation supplémentaire avant ce complément). La branche `plan/optimisation-flash-locale-20261211` est divergente : ne pas la fusionner comme du code. Son plan complet est conservé ci-dessous, avec sa source intacte. Aucune nouvelle branche n'est nécessaire.

### Ordre d'exécution sur la tour (une seule priorité active)
1. Réception technique isolée existante : inventaire des dépôts, services, modèles et rapports locaux, préservation de l'état et des commits non publiés, puis `TEL99-reception-tour.sh` selon les conditions ci-dessus. Ne pas répéter les tests historiques sauf nécessité de réception, régression ou changement de matériel. Les tests de réception ne sont pas un déploiement.
2. Sur un environnement isolé et avec autorisation propriétaire, qualifier le meilleur environnement agentique pour Qwen4 déjà disponible : Codex local est la référence fonctionnelle selon le propriétaire. Qwen Code est désormais mis de côté (directive plus récente, prévaut sur les mentions anciennes). Claude Code local en premier, puis Pi et DeepSeek Harness si leur existence, licence, version, compatibilité API locale et installation sont vérifiées; OpenHands SDK seulement si besoin concret et réutilisation possible. Ne pas remplacer l'environnement fonctionnel sans preuve.
3. Vérifier la version d'Ollama, le nom exact du modèle (`ollama list`), le serveur local et la disponibilité de Claude Code. Exemple conditionnel, si les versions supportent l'API Anthropic locale : `ANTHROPIC_AUTH_TOKEN=ollama ANTHROPIC_API_KEY="" ANTHROPIC_BASE_URL=http://127.0.0.1:11434 claude --model qwen4:35b-a3b-q4_K_M`. Vérifier les appels outils, sous-agents, skills, hooks et MCP un par un; aucune garantie de parité avec Claude cloud. Éviter les accès externes non nécessaires et toute permission générale sans contrôle. Ne pas télécharger de poids.
4. Comparaison courte et discriminante sur les mêmes missions inédites TEL99, même modèle/quantification/contexte et budget comparable : production multi-fichiers, analyse, réparation avec tests indépendants, outils structurés, autonomie, temps total, tokens, RAM/VRAM, erreurs, coût et protections. Conserver les preuves; benchmarks externes indicatifs, non validation locale. Un seul moteur GPU actif à la fois. Ne pas créer un routeur, une mémoire, une Academy ou une équipe parallèle; intégrer le gagnant éventuel au routeur existant. Ne pas lancer un championnat intégral si les preuves existantes suffisent.
5. Optimisation Flash : quatre priorités P1–P4 ci-dessous, séquentielles, uniquement si un gain concret pour les agents est plausible. Ne pas retarder la production professionnelle pour tester tous les outils. Une fois la réception et un environnement fonctionnel établis, traiter une demande professionnelle avec contrôle qualité, capitalisation Academy, puis opportunité économique réelle autorisée. Aucune action commerciale externe automatique; STOP_ECONOMY, DRAFT_ONLY, thermique et sécurité restent actifs.
6. Solar Mini 4.5 : simple piste cloud éventuellement gratuite temporairement, non qualifiée localement, conditions d'accès et disponibilité à revérifier; pas prioritaire face au travail local, aucun abonnement ou transfert de données sans accord.

Le propriétaire souhaite une seule procédure Bash de reprise quand il est sur la tour, pas trois commandes concurrentes ni trois conversations à retrouver. Ne pas inventer l'état de la machine. La procédure doit commencer par lecture seule, conserver les sources locales et s'arrêter sur tout blocage. Aucun déploiement ni installation effectué par cette mise à jour documentaire.

### Plan Flash complet conservé (source GitHub : plan/optimisation-flash-locale-20261211/docs/roadmap/FLASH-LOCAL-20261211.md)

Les références à Qwen Code dans le document historique suivant sont uniquement pour l'inventaire; sa réactivation n'est pas demandée. La séquence globale ci-dessus prévaut, P1–P4 demeurent l'ordre interne du chantier Flash.

# TEL99 — Reprise sur la tour : optimisation Flash locale (11 décembre 2026)

Statut : plan approuvé par le propriétaire ; aucune installation ni activation effectuée. Base : codex/tel99-codex-multimodele, 831ab73c42d6e9268c327e2f89267dde5dfdeb57. Ne pas fusionner automatiquement.

## Mandat
Optimiser l'intelligence des 12 agents locaux sans achat, abonnement supplémentaire, dépendance aux quotas ou duplication de l'existant. Une seule priorité active à la fois. Conserver le routeur intelligent, la mémoire, Agent Academy, le profil énergétique adaptatif, les protections thermiques, STOP_ECONOMY, DRAFT_ONLY, les autorisations et le contrôle qualité. L'économie autonome et la production utile restent l'objectif. Aucun engagement commercial externe sans autorisation. GPT-OSS hors priorité. Lenovo facultatif, pas d'infrastructure distribuée à construire.

## État connu (à corroborer sur la tour)
- Warrior Fury : Ryzen 7 8700F, RTX 5060 Ti 16 Gio, 32 Gio DDR5, Kingston NV3 1 To ; Xubuntu.
- Qwen3.8 Flash Next GSQ-RCO Q2_0 ~70 Go déjà téléchargé, ~28 tok/s rapportés avec Magnitude ; réflexion parfois excessive. Vérifier shards, empreintes, version, API et reçus existants.
- Qwen4 35B, Ollama et Magnitude déjà disponibles ; Strata déjà expérimenté. Ne rien réinstaller par défaut.
- Nemotron Bolt 74B GGUF déjà téléchargé, SHA256 vérifié dans historique ; essai préliminaire 43,05 tok/s, 14,66 Gio VRAM, 3/3 réponses terminées. Ce n'est pas une preuve de qualité sur missions réelles. Le propriétaire indique que son championnat et celui de Tencent Hy4 Flash étaient non concluants et que les modèles sont déjà possédés. Retrouver les reçus précis de Tencent, modèle/quantification et emplacement (local ou cloud) avant toute décision ; aucune supposition sur la présence physique des poids Tencent.
- Ne pas recréer le championnat, ne pas effacer de modèles, ne pas relancer des épreuves identiques sans cause.

## Les quatre priorités ordonnées
### P1 — Qwen3.8 Flash Next : optimiser l'existant
1. Inventaire en lecture seule des services, chemins et versions, GGUF, VRAM/RAM/SSD disponibles, reçus de championnat, routeur et intégrations Qwen Code/Codex. Ne jamais afficher de secrets.
2. Réutiliser les mesures Magnitude/Strata exploitables ; si nécessaires, mesurer seulement les cas manquants sous paramètres équivalents. Garder Qwen4 et le service opérationnel ; pas de concurrence GPU ni changement global de dépendances.
3. Vérifier code/licence/release CUDA Linux Blackwell, compatibilité exacte Q2_0 et shards/engram de tandem.cpp et NInfer avant installation isolée. Aucun téléchargement de nouveaux poids. Conversion locale non destructive seulement si place suffisante et justifiée ; MTP facultatif, pas de téléchargement automatique. Tester sans MTP puis avec tête existante si compatible. Les éventuels téléchargements de poids ou tête auxiliaire nécessitent accord préalable.
4. Comparer à Magnitude et Strata déjà installés : débits prefill et decode, TTFT froid/chaud, latence multi-tour, 8K/32K et 20K si utile, mémoire max, E/S SSD, stabilité, appels outils JSON, patches validés, durée totale, réussite et qualité sur quelques missions représentatives inédites du protocole existant. Réutiliser contrôles indépendants. Distinguer vitesse, coût et exactitude. Pas de mode approximatif sans validation de qualité. Arrêt si absence de gain utile ; aucun remplacement sur seul chiffre tok/s. Intégrer le gagnant éventuel au routeur existant après validation.
5. Alternatives de réserve : Lean-QwenFlash exige EXL3 (~85 Go + ~47 Go de store), pas de téléchargement ; Abyss, Project Maya, PolyStrata, Infernix (RAM exigée élevée) seulement si blocage concret et compatibilité démontrée. NInfer est un concurrent direct, pas un deuxième routeur.

### P2 — Nemotron 3.5 Bolt 74B
Retrouver résultat complet du championnat existant et causes des échecs. Rejouer uniquement les tests discriminants si nouveau moteur, réglage ou défaut de mesure documenté. Utiliser les poids existants. Maintenir en réserve si qualité inférieure au champion Qwen4 ; ne pas confondre vitesse et intelligence.

### P3 — Tencent Hy4 Flash
Retrouver reçus, modèle exact, format, disponibilité locale et causes de non-conclusion. Étudier uniquement la correction d'un obstacle identifiable (moteur compatible, mémoire SSD, outils) ; Project Maya/PolyStrata éventuels. Aucun nouveau téléchargement, aucune répétition intégrale du championnat. Si aucun gain plausible, rester en réserve.

### P4 — DeepSeek V4.1 Flash
Recherche documentaire et diagnostic de compatibilité seulement : tandem.cpp, anciennes versions compatibles Strata, Project Maya, SGLang et autres pistes SSD. Vérifier preuves sur 16 Gio VRAM + 32 Gio RAM, CUDA/PCIe/SSD et espace requis, quantification et contexte, licence, qualité. Aucun téléchargement massif (environ 230–280 Go), aucun achat RAM, pas de swap forcé. Seuil provisoire avant essai : preuve reproductible proche de notre matériel, perspective >=5 tok/s soutenus, idéalement 10–15, contexte 32K, utilité supérieure à Qwen4 pour missions agentiques ; autorisation explicite avant transfert de poids. Les essais à 64 Go ne prouvent pas la faisabilité performante à 32 Go.

## Sources externes vérifiées le 11 décembre (benchmarks tiers, pas résultats TEL99)
- https://github.com/ewhacc/tandem.cpp/blob/main/docs/results.md : RTX 5070 Ti 16 Go + RAM limitée à 32 Go, Qwen3.8 IQ3_S + MTP 78 Gio, 20K : 52,4 tok/s tandem vs 30,2–35,4 Strata. Strata plus rapide au premier token sur prompt 15,7K (27–31 s vs 52–54 s). Quantification différente de notre Q2_0 ; GPU plus puissant. Essais DeepSeek à 64 Go, pas de preuve à 32 Go.
- https://github.com/iamwavecut/ninfer-all/blob/master/docs/qwen3-8-flash-next.md et https://git.mitgai.net/iamwavecut/ninfer-all/blob/master/docs/performance/small-cards-2026-10.md : Q2_0, experts sur disque, RTX 3060 12 Go ~22,9–23,5 tok/s, ~1,2 Gio mémoire hôte pic moteur, cache disque préchauffé. Conversion/compatibilité locale à vérifier, pas de garantie de vitesse.
- https://github.com/MaxDevv/lean-qwenflash : RTX 4090 limitée à 16 Gio VRAM, ~8 Go RAM, 262K, 20 tok/s ; RTX 3080 Laptop 16 Go, 100K, 17,6–20,9 tok/s. EXL3 et store séparés, non prioritaire.
- https://github.com/zephel01/Abyss ; https://github.com/mw00/project-maya ; https://github.com/simplexai-labs/PolyStrata ; https://github.com/Wallawalla47/Infernix : veille ciblée, pas de gagnant démontré sur notre configuration.

## Reprise
À la demande « on reprend sur la tour », commencer P1 par l'inventaire en lecture seule, confronter la branche aux travaux locaux plus récents, conserver toutes les modifications non commitées, restituer résultats et décider du seul essai utile. Ne pas changer de branche de travail active, fusionner, déployer ou arrêter un service sans contrôle. Documenter les résultats et le motif GO/NO-GO dans les rapports existants. P2/P3/P4 restent en attente jusqu'à clôture de P1. Aucun travail asynchrone présumé.


## État de reprise sur la tour — 11 décembre 2026, soirée

Progression rapportée par le propriétaire dans les sorties terminal, non vérifiée à distance sur la machine :
- Réception isolée dans ~/TEL99-RECEPTION-TOUR-Vco5Ml/checkout. Base locale 5bae912befe2cd412bdcfee69844dc3a07271770, candidat Academy 70b5ffaa7449a529cc82f1b71aa5ac732e4cad05. Conflit intellectual_evaluation.py résolu dans 827e925 en conservant déduplication, progression, rotation et stagnation. 37 fichiers M2/M3 intégrés, candidat 5448c86cc987bd798193005a0f8d435c1cfd8bf1 ; branche locale reception/tel99-20261211-validee. Ne pas refaire la fusion ni les 142 tests de réception réussis. Aucun déploiement. La mémoire active et les services n'ont pas été modifiés par la réception. Le SHA local n'est pas présumé disponible sur GitHub.
- 33 tests économiques supplémentaires : 31 réussis, deux non validés car nécessitant Internet dans bwrap sans réseau (EconomicProactivityTests.test_03_live_autonomous_economic_radar_cooldown_and_owner_queue et NearMarketWorkerTests.test_01_live_public_near_readonly_and_openapi). Total 173 réussis / 175 exécutés. Ne pas les déclarer tous validés. economic_proactivity.py et near_market_worker.py présents, economic_link.py absent : vérifier les raccordements effectifs, ne pas recréer sur la seule absence de ce nom.
- Claude Code 2.1.332 installé, Ollama 0.40.21. Réponse OK 58 s, puis oui 23 s avec tel99-codex-qwen4:32k, sortie limitée 2048 et outils Read. Ancienne configuration Qwen4 standard a donné HTTP 400 contexte trop court. Journal : reload 11,30 s, prefill 2540 tokens ~6,08 s, CPU/GPU 51/49, VRAM ~15,4/16,3 Gio. Pas de preuve d'appel outil réussi ni d'absence complète de trafic externe. Claude conservé, Pi prochain candidat ; Codex reste référence, Qwen Code écarté.
- Node système v22.22.1, npm absent. Installation isolée Node 24 + npm, Pi, DSH et récupération tandem.cpp/NInfer lancée par procédure proposée, résultat pas encore reçu. Ne pas présumer les outils installés.
- Prochaines actions : en parallèle sans inférence supplémentaire, ancrer/sauvegarder le candidat local, vérifier les écarts et les sources effectives des services et des checkouts locaux non intégrés ; préparer un déploiement contrôlé avec retour arrière, sans écraser productions/mémoire. Séparer les deux tests réseau, vérifier leur code et limiter aux appels publics en lecture seule. Qualifier Pi puis DSH si installés, mêmes missions utiles avec un seul moteur GPU à la fois, puis Flash P1-P4 selon plan. Ne pas retarder la production professionnelle pour accumuler des outils. STOP_ECONOMY, DRAFT_ONLY, thermique et autorisations restent en vigueur.


### Directive propriétaire — Gemma4 en réserve (11 décembre, 21:46)
Mettre Gemma4 de côté : ne plus le sélectionner pour les missions TEL99 courantes ni les essais en cours. Conserver les poids existants et l'historique des résultats ; aucune suppression. Privilégier Qwen4 et limiter les changements de modèle/contexte ; utiliser le routeur et les mécanismes de réservation existants. Vérifier les sélections explicites, Academy, fallbacks et tâches actives avant modification ciblée ; ne pas interrompre une mission en cours ni affaiblir STOP_ECONOMY, DRAFT_ONLY, les protections thermiques ou les validations. Pi 1.9.1 ouvert avec Qwen4 32K, première réponse correcte rapportée rapide (non chronométrée), appel read encore à confirmer ; DSH installé, NInfer sources présentes, tandem.cpp non récupéré au dernier rapport. 213 tests réussis, un ignoré et deux réseau non validés ; sauvegarde bundle locale vérifiée. Le journal Ollama montre une alternance Gemma4/Qwen4 et une requête /v1/chat/completions de 70 s dont ~14,2 s de traitement/génération ; attribution détaillée des surcoûts non établie. Ne pas relancer les benchmarks Gemma sans demande explicite.
