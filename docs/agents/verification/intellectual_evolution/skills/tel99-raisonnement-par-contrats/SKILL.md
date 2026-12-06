---
name: tel99-raisonnement-par-contrats
description: Vérifier une conclusion dépendant de l’ordre d’événements, comparer des scénarios finis ou trouver une suite d’actions admissible à coût minimal avec le moteur TEL99.
---

# Raisonnement par contrats

## Sélectionner la question

- **Que pouvait-il se passer ?** Utiliser `search` avec tous les événements obligatoires. Deux témoins contraires établissent l’ambiguïté. Utiliser `clarify` pour chercher une relation d’ordre dont les deux réponses donnent des conclusions opposées.
- **Que pourrions-nous choisir ?** Utiliser `plan` avec des actions facultatives, un coût entier dans la même unité pour toutes et un but à atteindre. Un plan exprime la faisabilité prospective dans le modèle.
- Pour une contrainte temporaire, ajouter un fait persistant qui mémorise sa violation si les transitions peuvent le représenter. Sinon, garder un outil adapté à la propriété. Une décision à l’instant final laisse les états intermédiaires ouverts.

## Formaliser puis contrôler

1. Relever les sources, leur instant et leur période de validité. Pour chaque règle décisive, noter le passage qui justifie son ordre, sa garde, son effet ou son coût. Une absence dans un journal partiel laisse la valeur inconnue. Comparer les hypothèses admissibles séparément ou demander la preuve manquante.
2. Écrire `initial`, `events` et `goals`. Chaque événement comporte `id`, `after`, `requires`, `forbids`, `add` et `remove`. Ajouter `cost` en mode `plan`. Les champs autres que `id` et `cost` sont des listes. Un `after` reste obligatoire pour toute action choisie. Rejouer au moins une transition qui autorise la décision et une exception qui pourrait l’invalider.
3. Depuis la racine TEL99, lancer un contrôle borné à partir du JSON. Une légère variation d’ordre, de garde ou de coût permet d’isoler ce qui change le verdict.

```sh
python3 -B -m scripts.agents.research.contract_replay search --strategy projected --budget 512 < contrat.json
python3 -B -m scripts.agents.research.contract_replay clarify --budget 512 < contrat.json
python3 -B -m scripts.agents.research.contract_replay plan --strategy heuristic --budget 512 < plan.json
```

4. Présenter le statut, un témoin ou plan, la portée des hypothèses et le fait manquant utile. Avec `inconclusive`, conserver le plafond et l’inconnue. Un témoin prouve la possibilité d’une exécution admissible. L’optimalité et les verdicts universels dépendent de la complétude du contrôle et de la fidélité des données. Rejouer les témoins sur les données sources avant une décision importante.

## Transférer

Développement et qualité modélisent les étapes de validation et leurs exceptions. Coordination et release comparent les chemins admissibles et leurs coûts. Cloud et monitoring confrontent des états de reprise à des événements tardifs. Quant et market data vérifient l’ordre et la disponibilité des preuves. Mobile et documentation travaillent sur les états de synchronisation et de version. Évaluation et sécurité contrôlent la formalisation et vérifient les cas de défense en lecture seule. La commande traite des données et ses résultats ne déclenchent aucune action.

**Rappel court.** Sépare observation et choix. Trace chaque garde décisive jusqu’à sa preuve. Confie l’exploration au moteur. Rejoue le témoin. Exprime les inconnues qui changent la conclusion.
