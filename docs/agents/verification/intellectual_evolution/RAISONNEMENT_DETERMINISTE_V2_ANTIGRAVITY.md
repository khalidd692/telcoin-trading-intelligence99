# Extension du raisonnement déterministe — réception Antigravity

**Décision au 6 décembre 2026.** Le moteur étend la recherche par contrats à la planification à coût minimal et réduit les états examinés sur deux réserves indépendantes. La correction A/B coupe le rappel implicite aux points d’appel réservés et retire des comparaisons les reçus sans parité attestée. Ces preuves justifient un pilote isolé avant toute promotion. La compréhension des contrats par les modèles, le temps jusqu’à décision vérifiée et la généralisation des douze rôles restent à mesurer.

| Composant | Commit |
| --- | --- |
| Base station disponible | `a31545a8dda3d2c5cf1b66a4703df21684ed9262` |
| Livraison précédente, comprise dans le bundle | `4d41cadd0eed673c98ef260125eb41481fb6c09f` |
| Moteur scellé pour la seconde réserve | `d746933b05cb5afbaeedc54a4f469f88f64dd8de` |
| Correction A/B candidate | `2631981a85965588ef698000a8262facb69a5102` |

## Deux leviers algorithmiques

1. **Projection exacte des faits.** `search --strategy projected` conserve dans la clé de déduplication les événements déjà exécutés, les faits du but et ceux que les événements restants lisent. Les lectures incluent les gardes positives et négatives. Une variable que personne ne lira encore ne peut modifier ni un successeur ni le verdict final. Le témoin reste un ordre concret exécutable. `selective` reste la stratégie par défaut de la première livraison.
2. **Planification guidée par une borne.** `plan --strategy heuristic` reprend la validation et les transitions du rejeu. Les événements deviennent des actions facultatives, exécutables une fois, avec un coût entier de 0 à 10 000. Les prérequis `after` et les gardes concrètes restent applicables. A* privilégie les voies selon le coût engagé additionné à une borne inférieure. Cette borne `h_max` omet les suppressions, gardes négatives et contraintes d’ordre, puis prend le maximum des coûts des sous-buts afin de ne pas facturer deux fois un même producteur. Si même ce problème relâché ne peut atteindre le but, la branche est impossible dans le modèle complet. La stratégie `uniform` utilise la même projection et une borne nulle. L’optimum est certifié à la sortie du but de la file. Un arrêt sous plafond peut rester `inconclusive`. [Haslum et Geffner, heuristiques admissibles](https://cdn.aaai.org/AIPS/2000/AIPS00-015.pdf)

Les deux opérations bornent l’entrée CLI à 64 Kio, les événements à 24, les faits à 128 et les expansions à 20 000. La planification ajoute une limite de 60 000 entrées pour les labels et pour la file. Le terminal retourne `optimal`, `unreachable` ou `inconclusive`, avec le plan et son coût seulement si un optimum est établi. Les coûts portent sur une même unité additive. Les événements répétés, actions réellement concurrentes, ambiguïtés de mesure et objectifs probabilistes demandent une autre représentation. Le raisonnement causal ici teste des interventions déclarées sur un modèle. Il laisse ouverte l’identification causale à partir de données observationnelles.

```json
{
  "initial": [],
  "events": [
    {"id":"inspect","after":[],"requires":[],"forbids":[],"add":["ready"],"remove":[],"cost":0},
    {"id":"approve","after":["inspect"],"requires":["ready"],"forbids":[],"add":["accepted"],"remove":[],"cost":3},
    {"id":"fallback","after":[],"requires":[],"forbids":[],"add":["accepted"],"remove":[],"cost":7}
  ],
  "goals": ["accepted"]
}
```

```sh
python3 -B -m scripts.agents.research.contract_replay plan --strategy heuristic --budget 16 < plan.json
```

La référence publique ci-dessus a pour optimum `inspect`, `approve`, coût 3. Pour analyser un historique, utiliser les événements constatés et considérer les ordres complets en `search`, sans `cost`. Les cas réservés couvrent notamment planification, contraintes et logique discrète, décision alternative, tests de workflow de programmation et sensibilité à un ordre imposé. La couche exécutable traite exclusivement des données déclaratives. La [compétence candidate](skills/tel99-raisonnement-par-contrats/SKILL.md) associe l’outil à des tâches des douze rôles. La recette précédente reste la référence pour les vingt épreuves et les cinq fiches existantes. [Recette de la première livraison](REJEU_CONTRATS_ANTIGRAVITY.md)

## Comparaison indépendante

Le vérificateur a scellé deux réserves avant le commit du moteur. Il énumère individuellement les permutations complètes pour le rejeu, et les préfixes exécutables jusqu’au premier but pour la planification. Il valide les chemins, les coûts et les verdicts indépendamment des transformations du moteur. Critères fixés avant essai : aucun verdict ou témoin erroné, aucun recul aux trois budgets, tous les cas résolus à 20 000 et au moins un gain de couverture au budget ciblé de chaque expérience.

| Expérience | Budget par cas | Référence | Candidat |
| --- | ---: | --- | --- |
| Projection | 512 | 12/13, 585 expansions | 13/13, 328 expansions |
| Projection | 20 000 | 13/13, 698 expansions | 13/13, 328 expansions |
| Planification | 16 | 13/14, 54 expansions | 14/14, 35 expansions |
| Planification | 512 et 20 000 | 14/14, 167 expansions | 14/14, 35 expansions |

162 exécutions CLI sur 27 cas scellés. Zéro écart aux oracles, zéro recul. Chaque expérience a un cas déterminant. Hors ce cas, les expansions à haut budget passent de 73 à 72 pour la projection et de 38 à 33 pour la planification. Le chronométrage agrégé des processus à haut budget est de 772,1 à 743,7 ms pour la projection et de 811,5 à 817,6 ms pour la planification. Il ne démontre pas d’accélération globale. Un contrôle exploratoire défini après le gel ajoute **4 096 appels moteur sur 512 graines**, sans écart. La première réserve de 17 cas a également été rejouée sur ce moteur, avec les mêmes agrégats. Aucune inférence locale n’a été exécutée.

| Fichier réservé au vérificateur | SHA-256 |
| --- | --- |
| `holdout.json` | `20893176ada081cdf5b8270c7e1b6f9adf71c25060c1a009d36e494f75cd40ec` |
| `verify_phase2.py` | `cd5d9afe734a3c813ae6fe5950f74e1798cc55897f6a1751780c73ab6f3a2f45` |
| `results.json` | `26eb72de187173b701124961299e625adaf3e9774b8e1041f5102a33c4d91f5b` |
| `random_crosscheck.py` | `837faadcf9d5d2fee0d677bf4d7392ae7a17dd28d5b595a41f70d724114f53cd` |
| `random-results.json` | `bdcbcaf9bfb44a5f9ad1308ccb6c0869c6112a4c192b194a07d5143e20493d6e` |

## Correction A/B et compatibilité station

Sur `a31545a8`, des consignes JSON préfixées entraient en rappel implicite en A. Sur le diff actif lu au début de la mission, Antigravity protège déjà les prompts JSON de la station via un marqueur textuel et son schéma. La correction candidate fournit au callback synchrone la famille de l’essai par `ContextVar`, limitée à cet appel. Le bras A rejette une méthode explicite. Les deux bras excluent le rappel implicite et utilisent leur transport d’origine d’après la famille. Les mots de la fiche en B ne choisissent ni le profil ni le mode de génération. Le candidat ne réessaie pas sur un autre modèle pendant un essai réservé. Les protections natives de transport, du bail et des oracles restent applicables.

L’empreinte par bras est calculée à partir des paramètres utilisés pour construire la requête native, hors prompt utilisateur. Elle couvre le système, le tag, le schéma, les options, le profil et le plafond de temps configuré. Le reçu garde séparément l’empreinte du prompt. Sans deux empreintes concordantes, la paire est enregistrée mais exclue des gains et comparaisons. Le chargeur Academy relit aussi les empreintes des bras pour exclure les reçus historiques sans attestation des agrégats. Les reçus existants sont conservés. Une interruption de session laisse un reçu partiel et restaure le contexte.

**Portée de l’attestation.** Elle établit la parité des paramètres de requête et la stabilité de la consigne système dans le chemin testé. Le digest des poids, la quantification, le délai réellement disponible après attente du bail et l’absence de troncature d’entrée doivent être qualifiés séparément au pilote avec `protocol.pair_issues`. Le tableau de bord lit directement l’historique et doit distinguer les anciennes lignes lors de sa propre intégration. L’exclusivité Academy et les scripts de transport de la station n’ont pas été activés ici.

**Coexistence vérifiée hors ligne.** Sur une copie détachée du diff station visible, le cherry-pick du correctif provoque un conflit dans la condition de rappel. Pour le résoudre, conjuguer `reserved_family is None` avec `not reserved` dans cette condition. Conserver le schéma JSON et la configuration de la station. Pour les essais disposant du nouveau contexte, sélectionner le schéma station à partir de `is_json_discovery`; le détecteur textuel reste disponible pour les appels sans contexte. Dans cette copie conciliée, 17 tests ciblés passent sous `TEL99_STATION_RTX=1`. Un contrôle du callback simulé confirme le schéma station pour PLAN, l’absence de format JSON pour TRANSFER et la possibilité d’un contexte de 24 576 jetons dans ce profil.

## Suite de recherche à faible coût

- **Une formalisation, plusieurs vérifications.** Faire citer l’instant et la preuve de chaque garde décisive dans la même génération qui fournit le JSON. Réutiliser ce JSON pour rejouer la décision, varier une hypothèse et calculer un contre-exemple sans appels supplémentaires. Fixer la fidélité de la formalisation comme critère séparé. Les travaux 2026 sur la formalisation sous contraintes et les petits modèles outillés justifient ce pilote. Les gains publiés dépendent des modèles et jeux testés. [Huang et al., ACL 2026](https://aclanthology.org/2026.acl-long.624/) · [Ramírez Ovalle et Alvarez, prépublication](https://arxiv.org/abs/2606.27281)
- **Moins de synthèse aveugle.** Rendre le premier défaut sous la forme « événement, fait requis, instant, preuve qui manque ». Une correction ciblée reçoit ce signal uniquement si le solveur peut corriger sa formalisation. Une décision opérationnelle doit toujours passer ses propres contrôles. [Liu et al., ToolGate](https://arxiv.org/abs/2601.04688)
- **Mesurer les abandons utiles.** Tester d’abord A/A, puis comparer deux bras avec une seule génération chacun, dont un seul bénéficie du solveur. Compter la fidélité du contrat, le verdict, la validité du témoin, les nouvelles résolutions, les erreurs, les jetons et le coût complet. Isoler l’effet de la compétence pédagogique dans une paire distincte. Exemple public de mise en difficulté. Un extrait de journal prouve la compilation et ne mentionne aucune révocation. La publication historique reste conditionnelle à une preuve d’absence de révocation. Un plan prospectif peut chercher cette preuve avant de considérer la publication. Avec Academy, répéter sur des familles inédites dans le créneau existant, puis mesurer le transfert et la rétention. Invoquer la compétence au pilote uniquement pour les familles compatibles et sous contrôle du vérificateur.

## Reproduction

Depuis un clone de réception détenant la base, importer la branche `codex/cognitive-reasoning-v2-20261206` du bundle. Examiner séparément le moteur et `2631981`. Laisser les archives privées hors de l’historique, du répertoire des solveurs et de leurs mémoires. Antigravity décidera de l’intégration.

```sh
git bundle verify /chemin/tel99-cognitive-reasoning-v2-20261206.bundle
git fetch /chemin/tel99-cognitive-reasoning-v2-20261206.bundle codex/cognitive-reasoning-v2-20261206:refs/heads/review/cognitive-v2
```

Sur le checkout de livraison, utiliser un état de test temporaire et exécuter les contrôles ci-dessous. Le test de code réservé simule son transport et son résultat de sandbox, tandis que les oracles et contrôles natifs existants gardent leur portée.

```sh
python3 -B -m unittest -v tests.test_contract_replay tests.test_contract_planning \
  tests.test_reserved_request_isolation tests.test_intellectual_protocol \
  tests.test_intellectual_evaluation tests.test_intellectual_mission_receipts \
  tests.test_intellectual_mission_regressions tests.test_night_session_regressions \
  tests.test_continuous_learning_worker tests.test_agent_intelligence tests.test_bwrap_security_equivalence
```

La suite donne **136 réussites et 3 contrôles ignorés**. Pour reproduire le défaut avant correction, exécuter `python3 -B -m docs.agents.verification.intellectual_evolution.contract_replay_diagnosis` sur `4d41cad`; le bras A capte la fiche du magasin temporaire. Sur la correction, `tests.test_reserved_request_isolation` vérifie les cinq familles dans les deux ordres, l’exclusion des reçus non attestés et l’interruption.

Dans le dossier privé, utiliser un checkout propre et détaché du candidat scellé `d746933b05cb5afbaeedc54a4f469f88f64dd8de` et des chemins de résultats neufs.

```sh
python3 -IB verify_phase2.py --root /chemin/candidat --candidate-sha d746933b05cb5afbaeedc54a4f469f88f64dd8de --output rejeu-phase2.json
python3 -EBs random_crosscheck.py /chemin/candidat d746933b05cb5afbaeedc54a4f469f88f64dd8de rejeu-generatif.json
```

Les tests natifs Ollama historiques dépendent d’un capteur thermique absent de ce bac à sable, y compris sur la base. Leurs huit cas hors ligne passent avec capteurs simulés et les transports substitués par leurs doubles de test. Les namespaces utilisateur requis pour Bubblewrap restent indisponibles dans cette session. La recette native, une CI distante et le pilote sur modèles restent à réaliser dans le périmètre d’Antigravity.
