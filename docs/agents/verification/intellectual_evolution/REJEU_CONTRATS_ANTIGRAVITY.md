# Raisonnement sur l’ordre des événements — recette Antigravity

**Décision au 6 décembre 2026.** Les deux commandes sont candidates à un pilote isolé. Le gain démontré porte sur les expansions de la recherche déterministe et sur une résolution supplémentaire à budget fixé. La compréhension des énoncés, le temps jusqu’à un livrable accepté, le transfert des douze agents et la rétention restent à mesurer.

| Référence | Identité |
| --- | --- |
| Base de la station, historique local superficiel | `a31545a8dda3d2c5cf1b66a4703df21684ed9262` |
| Candidat exécuté après le gel indépendant | `bb9d8e8304e3ac94272678f71fd642e92ea84ff3` |
| Branche de livraison dans le dépôt Git isolé | `codex/cognitive-replay-20261206` |

## Réemploi et angle de recherche

Le [lot Cognitif Codex](RECETTE_VERIFICATEUR.md), le [manifeste des vingt épreuves](manifeste.json), les [cinq fiches pédagogiques](curriculum.md), le [protocole de comparaison](protocol.py) et le correcteur `cases.py` fournissent les contrôles de régression et la matrice des rôles. La nouvelle réserve traite une autre structure. Un même ensemble d’événements peut mener à des états opposés selon leurs gardes, leurs effets et les relations d’ordre connues. Une conclusion valable requiert donc d’examiner l’ensemble des exécutions admissibles ou de produire les deux témoins qui suffisent à établir l’ambiguïté. Les cas `plan` existants demandent de sélectionner une route. Ici, plusieurs ordres peuvent rester possibles après la lecture du contrat, et choisir un seul ordre ne suffit pas à vérifier un résultat universel. [Livraison Codex dans #214](https://github.com/khalidd692/telcoin-trading-intelligence99/issues/214#issuecomment-7352680082) · [Réception Antigravity](https://github.com/khalidd692/telcoin-trading-intelligence99/issues/214#issuecomment-7355571484) · [Contrats AST, Smart Repair et méthodes v2](https://github.com/khalidd692/telcoin-trading-intelligence99/issues/214#issuecomment-7364984418)

### Recherche appliquée à la station

| Méthode étudiée | Décision pour ce lot |
| --- | --- |
| Budget d’inférence adaptatif et recherche délibérée. Les résultats publiés dépendent du problème et de la qualité du vérificateur. [Snell et al.](https://arxiv.org/abs/2408.03314) · [Tree of Thoughts](https://arxiv.org/abs/2305.10601) · [Revue des vérificateurs](https://arxiv.org/abs/2508.16665) | Déplacer les branches du raisonnement temporel dans Python. Arrêter lorsque deux témoins prouvent l’ambiguïté ou lorsque le budget est atteint. Évaluer une correction ciblée à budget égal uniquement si un premier défaut est localisé par un contrôle objectif. |
| Vérification par contre-exemple et validation de la formalisation. Les invariants seuls peuvent sous-spécifier l’intention. [Cunha, 2026](https://arxiv.org/abs/2607.15718) · [Solve–Detect–Verify](https://arxiv.org/abs/2505.11966) | Vérifier les témoins et éprouver les changements de verdict sous deux ordres imposés. Évaluer séparément la fidèle traduction de la consigne et le calcul sur le modèle traduit. |
| Métacognition. L’auto-correction sans preuve externe peut dégrader les réponses. Les travaux récents sur le suivi de confiance sont encore exploratoires. [Huang et al.](https://openreview.net/forum?id=IkmD3fKBPQ) · [Theron, 2026](https://arxiv.org/abs/2611.31228) | Déclencher l’abstention sur une limite mesurée ou une information manquante. Utiliser `compute_calibration_metrics` sur les réponses déjà annotées et garder la confiance déclarée hors du verdict. |
| Mémoire procédurale. Les fiches ciblées aident dans certaines configurations, et la transférabilité dépend du contexte d’évaluation. L’invocation automatique reste une question expérimentale distincte. [SkillsBench v4](https://arxiv.org/abs/2602.12670v4) · [AFTER](https://arxiv.org/abs/2606.23127) · [SkillBuffBench, protocole en cours](https://arxiv.org/abs/2611.22017) | Réutiliser une seule carte pertinente via Mentor Curriculum. Mesurer le rappel choisi avant d’évaluer la sélection automatique. Séparer exécution avec aide, transfert sans aide et rétention. |
| Collaboration. Le rendement varie selon la décomposabilité et le coût de coordination. [Kim et al., v3](https://arxiv.org/abs/2512.08296v3) | Un producteur formule le contrat. Un vérificateur indépendant arbitre sur les preuves. Éprouver le conseil existant seulement sur des tâches où deux lectures peuvent produire des preuves indépendantes et modifier la décision à coût total égal. |

Le prototype utilise Python standard et le validateur strict de TEL99. La génération parallèle, les juges neuronaux supplémentaires, les arbres LLM et l’entraînement ajoutent un coût sans avantage établi pour ce contrat. Les sorties de `search` et `clarify` sont calculées sans appel modèle. Le budget borne les expansions, avec au plus 24 événements, 128 faits, 64 Kio d’entrée CLI et 20 000 expansions. Un essai exploratoire sur 16 événements et 112 faits a atteint le plafond en **0,38 s** et **75 548 Kio** de RSS maximale dans le bac à sable, interpréteur compris. Cette seule mesure dimensionne un exemple CPU. La station, le GPU et la latence du pipeline complet restent à mesurer.

## Exécution et sémantique

Depuis la racine du checkout isolé, créer par exemple ce fichier de développement public.

```json
{
  "initial": [],
  "events": [
    {"id":"publish","after":[],"requires":[],"forbids":[],"add":["current"],"remove":[]},
    {"id":"expire","after":[],"requires":[],"forbids":[],"add":[],"remove":["current"]}
  ],
  "goals": ["current"]
}
```

```sh
python3 -B -m scripts.agents.research.contract_replay search --strategy exhaustive --budget 512 < contrat.json
python3 -B -m scripts.agents.research.contract_replay search --strategy selective --budget 512 < contrat.json
python3 -B -m scripts.agents.research.contract_replay clarify --budget 512 < contrat.json
```

`after` indique les événements précédents requis. Les gardes `requires` et `forbids` portent sur les faits à l’instant précédant l’événement. Les effets `add` et `remove` produisent l’état suivant. Chaque événement survient une fois dans une exécution complète. Seules les exécutions complètes ont un verdict terminal. L’ordre dans le JSON n’impose aucune chronologie.

| Sortie `search` | Signification |
| --- | --- |
| `guaranteed` | Au moins une exécution complète. Toutes satisfont le but final. |
| `violated` | Au moins une exécution complète. Toutes échouent à satisfaire le but final. |
| `ambiguous` | Une exécution complète pour chaque résultat. Les deux témoins suffisent à trancher. |
| `inconsistent` | Aucune exécution complète admissible. |
| `inconclusive` | Une exploration supplémentaire est requise. Les témoins trouvés restent utilisables. |

Les deux stratégies parcourent en profondeur dans le même ordre stable. La référence explore les préfixes. La stratégie sélective mémorise la paire `(événements exécutés, faits présents)`. Tout ordre futur et tout but terminal dépendent exclusivement de cette paire dans le modèle choisi. La mémorisation réutilise donc les suffixes équivalents, y compris si certains préfixes sont bloqués. Des états avec les mêmes événements et des faits différents restent distincts.

`clarify` compare les deux ordres d’une paire d’événements. Il émet `clarify` uniquement si l’un force `guaranteed` et l’autre `violated`, avec une exécution complète pour chaque branche. Le budget est partagé entre la recherche de base et ces interventions. Dans l’exemple, demander si la publication a précédé l’expiration suffit. `no_question_found` signifie que chaque relation admissible dans la recherche exhaustive des inversions entre les deux témoins a été examinée et qu’aucune ne sépare les résultats. `inconclusive` couvre la limite de budget ou de huit relations. `not_ambiguous` transmet le résultat de base déjà établi. Toute question est conditionnelle à la fidélité du contrat et à la disponibilité de la preuve d’ordre. Forcer un ordre dans le modèle ne prouve aucun effet causal mesuré dans le monde réel.

La portée est limitée aux faits booléens finis, à des événements décrits exactement une fois et à une propriété terminale. Les violations transitoires exigent une représentation explicitement persistante. Les répétitions, horloges, probabilités, variables cachées et effets non inscrits dans les faits demandent une autre représentation. Même avec déduplication, le nombre d’états peut croître exponentiellement. En cas d’ordre inconnu, conserver les branches autorisées. En cas de modèle incomplet ou de budget épuisé, rapporter la limite exacte et le prochain contrôle possible.

### Procédure à essayer avec une fiche existante

1. Fixer la revendication, le moment, les sources et les définitions avec la fiche **preuves contradictoires**. Relever séparément les faits de départ, dépendances confirmées, gardes, effets et but. Associer chaque donnée décisive à un identifiant de passage. Inscrire les hypothèses que la source laisse ouvertes.
2. À partir du contrat transcrit, rejouer les ordres. Pour un résultat ambigu, exhiber deux témoins et tester l’inversion qui peut changer le verdict. Pour un résultat universel, conserver le statut et le reçu du calcul. Pour un graphe incohérent, localiser le prérequis, la garde ou l’oubli avant toute révision.
3. Avec la fiche **oracle de test**, construire un scénario valide de référence puis un seul changement contrôlé dans une garde, un effet ou un ordre. Vérifier que le changement attendu apparaît. Avec la fiche **planification**, reporter un cas trop gros et consigner le coût du prochain contrôle. Transférer la procédure sur un autre domaine sans réutiliser les valeurs ni les conclusions.

## Preuve indépendante et limites

Un vérificateur distinct a figé les données et le script avant le commit candidat. Son oracle énumère les permutations complètes et rejoue les gardes et effets indépendamment. Il exigeait la compatibilité des verdicts, la polarité et l’admissibilité des témoins, le respect du plafond, zéro régression à chaque budget et au moins un cas supplémentaire résolu au budget de 512. La réserve contient 17 cas, huit contextes, des variantes métamorphiques et des interventions sur les ordres. Les cas de développement publics étaient séparés. Les variantes partagent une structure et ne constituent pas 17 réplications indépendantes d’un effet statistique.

| Budget par cas | Exhaustif résolus | Sélectif résolus | Expansions exhaustives / sélectives |
| ---: | ---: | ---: | ---: |
| 1 | 2/17 | 2/17 | 17 / 17 |
| 16 | 16/17 | 16/17 | 98 / 86 |
| 512 | 16/17 | 17/17 | 594 / 199 |
| 20 000 | 17/17 | 17/17 | 18 822 / 199 |

Aucun écart à l’oracle ni régression. Le cas de suffixes convergents explique l’unique décision ajoutée au budget de 512. À haut budget ce cas passe de 18 740 à 129 expansions. Hors ce cas, le total passe de 82 à 70. La latence agrégée sur une seule passe, dominée par le lancement des processus Python, ne permet pas de conclure à une accélération pratique. Les tests exploratoires de `clarify` définis après le gel ont effectué 36 contrôles sur 18 cas. Trois questions ont été vérifiées sur les deux réponses et un cas ambigu ne disposait d’aucune question binaire concluante. Aucun appel Ollama et aucun candidat modèle évalué dans cette expérience.

| Fichier du dossier vérificateur | SHA-256 |
| --- | --- |
| `holdout.json` scellé | `c61877a48372a8c26e0c4bec604e855ad4d1fcbf4c95fb3c5c04e7e24119b48f` |
| `verify_holdout.py` scellé | `e45589bad5a562f838d909900454ba874c18406a0d56b348e4336ceaa6a63d5b` |
| `results.json` | `53a16a5267e45758f42af33d833d30db06eefd7e11c3f8af9926e2ec9c7809ef` |
| `verify_clarify.py` exploratoire | `385e633c50b2793291447ce2115815cffde9146e55525d64797691176d9f22c4` |
| `clarify-results.json` | `07ae1afb5de1ded2b7b3d1cef24ba9120864eb10b42773e8229c1eb1c2475fb5` |

Le dossier vérificateur se transmet séparément, hors historique Git et hors contexte solveur. Les reçus détaillés contiennent des témoins. Après ouverture, les cas révélés servent à la régression. Le pilote réel requiert de nouveaux cas narratifs et des sources réservées.

## Angle mort observé dans l’A/B de la base

Le [diagnostic exécutable](contract_replay_diagnosis.py) utilise un MemoryStore temporaire avec une fiche synthétique vérifiée et remplace intégralement le transport Ollama par un double de test. Sur le cas PLAN, `_assessment` préfixe l’énoncé avant `_ollama_model_call`. Le contrôle du rappel dans `_recall_verified_methods` n’identifie donc plus le préfixe `Dossier` au début du texte. Dans cette exécution de test, A reçoit la fiche implicite dans le message système, B en reste exempt grâce à son marqueur explicite, et le reçu classe pourtant la paire comme comparable. Les empreintes de paramètres effectifs par bras, le digest du modèle, la quantification, le contexte et le budget effectif n’apparaissent pas dans les reçus de bras. L’empreinte commune du créneau existe. Le test établit un chemin de contamination possible sur la base, et laisse ouvertes la fréquence en exploitation et l’attribution des résultats historiques.

```sh
python3 -B -m docs.agents.verification.intellectual_evolution.contract_replay_diagnosis
```

Pour le pilote, transmettre l’identité de l’essai hors du texte avec les mécanismes de l’évaluateur existant. Désactiver le rappel implicite dans les deux bras d’essai, appliquer une seule intervention explicite en B, puis qualifier les reçus avec `protocol.pair_issues` et les empreintes des paramètres effectivement servis. Tester d’abord A/A, y compris message système, mémoire, profil, digest, options effectives, transport et budgets. Le résultat des méthodes V1/V2 ne devient attribuable qu’une fois ces contrôles satisfaits. Les preuves dont les métadonnées sont incomplètes peuvent rester utiles au diagnostic.

## Passage à l’essai contrôlé

1. Examiner les deux commits de la livraison dans une branche de réception propre. Exécuter les tests ci-dessous. Antigravity tient le rôle de l’intégrateur et planifie les éventuels appels dans un créneau Academy séquentiel avec l’exclusivité déjà prévue. L’oracle indépendant et Bubblewrap restent requis pour tout code généré exécuté. Le prototype de rejeu ne traite que des données JSON et peut servir hors sandbox d’exécution de code généré.
2. Avec `protocol.pilot_plan()` et le catalogue Academy, conserver la rotation des douze rôles et l’ordre AB/BA. Commencer par quatre rôles en deux ordres équilibrés sur des cas narratifs scellés : données tardives, versions contradictoires, rappel de lots, et arrivée asynchrone d’une autorisation documentaire. Inclure une exception de portée, un préfixe compatible qui ne peut se terminer, un cas indécidable avec les preuves disponibles et un résultat stable malgré des changements d’ordre. Demander une preuve par conclusion et une clarification seulement si sa réponse change la décision. Le vérificateur rédige un contrat de référence indépendant et vérifie aussi la correspondance avec l’énoncé. Poser en réserve au moins une tâche où le problème demande de choisir une autre abstraction, par exemple un état transitoire dont l’effet terminal a disparu.
3. Isoler l’effet de l’outil en premier. Faire produire aux deux bras le même format structuré en un appel chacun, avec le même modèle, le même temps maximal et une conversation neuve. Conserver en A le verdict proposé. En B, recalculer le verdict sur le contrat produit par le modèle, à budget CPU fixe et sans appel de synthèse supplémentaire. Évaluer en aveugle avec le contrat de référence. Mesurer la fidélité de la formalisation, le verdict, la validité des témoins, l’utilité de la question, l’abstention et le temps jusqu’à preuve. Tester ensuite l’effet d’une fiche par une autre paire qui maintient l’accès à l’outil fixe. Comparer un contre-exemple vérifié à une seconde génération à coût égal uniquement sur des cas où un deuxième appel est autorisé en A comme en B.
4. Réutiliser `TrajectoryRecorder` pour une preuve résumée et `FailureLibrary` pour le premier défaut localisé par le contrôle indépendant. Conserver la décision et l’empreinte des preuves dans les reçus privés. Étendre aux douze rôles si les premiers essais fournissent un gain confirmé et aucune régression critique. Rapporter séparément amélioration, compétence déjà présente, régression, double échec et incidents de transport. Contrôler le transfert sur un domaine structurellement nouveau et sur un second modèle déjà installé. À J+7, évaluer sans rappel puis sous rappel dans des cas différents pour dissocier capacité retenue et aide apportée. Seule l’évaluation indépendante pourra justifier une promotion dans MemoryStore et la qualification avec Champion-Challenger. Les résultats du lot présent ne déclenchent aucune écriture de production.

### Tests de réception

```sh
python3 -B -m unittest -v tests.test_contract_replay tests.test_intellectual_protocol \
  tests.test_intellectual_evaluation tests.test_intellectual_mission_receipts \
  tests.test_intellectual_mission_regressions tests.test_bwrap_security_equivalence \
  tests.test_agent_intelligence
```

Depuis un clone de réception qui possède la base indiquée, importer le bundle dans une branche de revue. Garder un checkout propre du SHA candidat pour le vérificateur scellé.

```sh
git bundle verify /chemin/tel99-cognitive-replay-20261206.bundle
git fetch /chemin/tel99-cognitive-replay-20261206.bundle codex/cognitive-replay-20261206:refs/heads/review/cognitive-replay-20261206
git worktree add --detach /chemin/tel99-candidate bb9d8e8304e3ac94272678f71fd642e92ea84ff3
```

Depuis le dossier vérificateur extrait, utiliser des chemins de résultats neufs.

```sh
python3 -IB verify_holdout.py --root /chemin/tel99-candidate \
  --candidate-sha bb9d8e8304e3ac94272678f71fd642e92ea84ff3 --output replay-holdout.json
python3 -EBs verify_clarify.py --root /chemin/tel99-candidate \
  --candidate-sha bb9d8e8304e3ac94272678f71fd642e92ea84ff3 --output replay-clarify.json
```

La suite locale a exécuté 94 contrôles dont **91 réussis** et **3 ignorés**, l’environnement de cette session interdisant les namespaces utilisateur nécessaires à Bubblewrap. Les contrôles natifs sur la station, une CI distante de ce lot et la recette des modèles restent ouverts. La consultation du site et de son JSON a échoué depuis ce contexte. L’historique public des runs planifiés et les rapports #60/#61 ne qualifient ni l’état actuel des alertes ni une exécution de ce lot. [Historique Actions](https://github.com/khalidd692/telcoin-trading-intelligence99/actions/workflows/monitor.yml) · [Incident #60](https://github.com/khalidd692/telcoin-trading-intelligence99/issues/60) · [Passation #61](https://github.com/khalidd692/telcoin-trading-intelligence99/issues/61)

Pour le pilote, retirer le prototype de la sélection d’outils si les reçus sont inexploitables, si le contrat ne couvre pas la portée du problème ou si le coût total dégrade la mission. Les résultats expérimentaux existants restent auditables. La reprise et l’intégration demeurent du ressort d’Antigravity.
