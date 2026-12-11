# Codex local et routeur TEL99 sur Xubuntu

## Démarrage

Depuis la racine d'un checkout de la branche `codex/tel99-codex-multimodele`, exporter une fois `TEL99_COORDINATION_STATE` avec le **même répertoire absolu** que les agents, le lanceur Linux et les services de la station. Le lanceur dépend de Python 3, de Codex CLI, de `setpriv` et de `nvidia-smi` pour admettre un chargement à froid. Attendre la fin des travaux déjà actifs, notamment M2, si un des clients de la station ne réserve pas le GPU via ce registre.

```bash
python3 -B -m scripts.agents.automation.codex_station
```

Saisir une mission, puis continuer avec le même identifiant et le même profil. Quitter avec une ligne vide ou Ctrl-D. Le lanceur exécute des tours Codex non interactifs et présente lui-même la conversation dans le terminal. Pour un appel automatisé, passer la mission en argument ou sur stdin. Le résultat JSON fournit l'identifiant de mission, le modèle, le moteur, le contexte, la durée et les compteurs d'usage lorsqu'ils sont disponibles.

```bash
python3 -B -m scripts.agents.automation.codex_station --inspect 'Analyse le plan de test.'
python3 -B -m scripts.agents.automation.codex_station --resume IDENTIFIANT 'Poursuis la vérification.'
```

Le pilote travaille en lecture seule et applique STOP_ECONOMY et DRAFT_ONLY. Codex garde ses outils intégrés et les instructions de dépôt qu'il charge en mode projet non approuvé. Le pilote isole son `CODEX_HOME`, écarte les jetons et proxys de l'environnement du CLI et désactive la recherche web. La configuration utilisateur, les MCP et plugins du profil personnel sont exclus de ce pilote. Leur réintégration demande une mesure de la taille des schémas et une vérification des permissions et des destinations. Le bac à sable en lecture seule autorise la lecture de fichiers accessibles localement. Utiliser un checkout sans secrets. Les métadonnées et sessions restent dans `$TEL99_COORDINATION_STATE/codex-private`. Ce répertoire doit appartenir à l'utilisateur et être privé.

## Réutilisation

| Composant | Usage et preuve |
| --- | --- |
| `intelligence/router.py` et `catalog.py` | Le lanceur fournit des profils vérifiés par les services loopback au classement TEL99 existant. L'éligibilité par difficulté, qualité, confidentialité, outils et contexte passe par `router.route`. |
| `provider_router.py` et `memory/station_rtx_championship_quality.json` | Le lanceur réutilise le lecteur des taux mesurés et les résultats agrégés du championnat station. Les résultats d'origine sont documentés à 32K. Les mesures de la génération native ne prouvent pas le fonctionnement de Responses. Le fichier fournit des points forts et des taux agrégés. Il ne contient pas de matrice chiffrée détaillée par domaine, ni de mesure des watts. |
| `ide_coordination.py` | Registre CAS commun, ressource `inference:local-gpu-ram`, priorité propriétaire, RAM minimale existante et récupération d'orphelins. Un renouvellement atomique maintient la réservation pendant les tours actifs. L'annulation vise uniquement le groupe de processus lancé par cette invocation. |
| `codex_model_router.py` et `protocol/store.py` | Extraction existante de l'usage CLI et écritures atomiques des états de mission. La session Codex conserve l'historique natif. Le registre conserve la liaison du profil, le statut et les observations de chaque tour. |
| Agents, Academy et mémoire collective | La base `dbc9bcfe` contient déjà `agent_academy.py`, les rôles et le transfert via `MemoryStore`. `provider_router.route_local_agent` et `resolve_diverse_panel_for_roles` fournissent les routes et l'exclusion de familles pour les agents. Le pilote Codex rejoint la coordination commune. Ses transcriptions privées ne sont pas publiées dans la mémoire collective et aucun résultat Codex ne vaut preuve de compétence. |

## Décisions de fonctionnement

- Ollama doit annoncer le tag exact et la capacité outils. Le lanceur lit le `num_ctx` configuré, la capacité du catalogue ou de l'alias Qwen4 et le contexte résident lorsqu'Ollama l'expose. Une variante distante ou un profil inconnu est écarté.
- llama.cpp doit être déjà lancé sur 8080, répondre à `/health`, exposer les slots et servir un identifiant reconnu du catalogue. Le profil est borné par le plus petit contexte de slot et la limite du catalogue. La prise en charge des appels d'outils de Responses reste à vérifier par la recette hôte. Flash Next 180B n'a pas d'identifiant llama.cpp Codex validé dans ce catalogue. Son profil et les fichiers de modèles restent intacts. Le profil expérimental Magnitude est un autre transport.
- Une mission mobilise un seul moteur. Seul un profil déjà admissible, ou un tag Ollama local disponible quand le GPU est libre, peut être lancé. Le lanceur ne démarre pas de service ni ne tente d'arrêter llama.cpp. Il ne décharge qu'un tag Ollama qui était absent au début de sa propre tentative, après un échec admissible et sous bail. Tous les clients qui sollicitent la station doivent respecter le CAS pour garantir cette exclusivité. Ollama n'expose pas dans ces sondes les requêtes actives des clients externes.
- L'estimation initiale repose sur les octets UTF-8 et une marge de 16 384 tokens pour Codex et la réponse. Le seuil de compression demandé à Codex garde 8 192 tokens de réserve. Un contexte déclaré de 128K reste non éligible sans validation de la capacité du profil. La marge de démarrage est une hypothèse opérationnelle, surtout si les instructions de projet sont volumineuses. Les causes des cas à 11 000 et 164 503 tokens et des générations après compression restent indéterminées sans traces de ces sessions.
- Une erreur déclarée de contexte, une réponse vide ou une consommation de zéro ou un token sans outil autorise une seule relance sur un profil admissible. L'erreur de contexte exige une fenêtre plus grande. Un échec après usage d'outil, une interruption ou une erreur API ambiguë laisse un point de contrôle sans rejeu automatique. La reprise native exige un tour terminé, le même répertoire, le même profil et un budget connu. Après une tentative interrompue, les sessions Codex et les observations restent disponibles pour rapprochement.
- Le passage entre deux moteurs actifs, le changement de modèle au milieu d'un tour, les délégations Codex MCP ou sous-agents vers d'autres familles, et un test de bout en bout de la compression suivie d'une migration de session restent à valider. Les tours longs renouvellent le bail. Le pilote ne fixe pas de durée maximale ni de profil Turbo. Il mesure le temps des tentatives. Il ne sait pas encore distinguer une longue génération productive d'une boucle ou d'un flux bloqué avant la fin du tour.

## Réception locale

Exécuter sans argument pour inspecter les profils et le bail sans soumettre de mission aux modèles. Pour tester en vrai le profil automatiquement sélectionné, attendre que la station soit disponible, puis lancer la recette avec `--live`. Elle exécute un appel d'outil local inoffensif via Responses et reprend le tour sans outil pour vérifier le rappel du marqueur. Tester séparément les moteurs déjà servis par la station au fil de leurs créneaux, avec le même script. Aucun téléchargement de modèle, aucun changement de service, aucun benchmark du championnat.

```bash
bash scripts/agents/automation/validate_codex_station.sh --live
```

Le test de transport optionnel vérifie la CLI installée et une reprise sur un serveur Responses synthétique. Le test standard couvre les cas d'échec et le CAS avec des résultats moteur simulés.

```bash
TEL99_TEST_CODEX_CLI=1 python3 -B -m unittest tests.test_codex_station_cli -v
```

## Retour arrière

Quitter le lanceur TEL99 et rouvrir Codex avec la commande et le profil locaux habituels. Le lanceur n'installe aucun composant, ne change aucun fichier de configuration utilisateur ni service, et ne modifie aucun modèle. Pour retirer son code du checkout, revenir à la branche précédemment utilisée. Conserver `codex-private` pour les sessions et le diagnostic. Ne modifier ni le registre CAS partagé ni les répertoires mémoire des agents.
