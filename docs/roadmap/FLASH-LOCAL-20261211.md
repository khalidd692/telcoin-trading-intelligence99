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
