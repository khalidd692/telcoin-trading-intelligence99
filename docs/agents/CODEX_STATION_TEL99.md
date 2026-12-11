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

## Collaboration multimodèle et Qwen4 128K

Cette section actualise les limites du pilote décrit plus haut. Le propriétaire a observé Qwen4 à 131 072 tokens dans Codex local et a signalé que ce profil a permis la reprise de la production M2. Le lanceur sonde `tel99-codex-qwen4:128k`, ou le tag exact indiqué par `TEL99_CODEX_QWEN128_ALIAS`. Il vérifie l'installation locale, les outils et `num_ctx`, et plafonne la fenêtre au contexte résident quand Ollama l'annonce. Le test Cloud utilise un inventaire simulé. Le script de réception vérifie le choix du profil et un aller-retour réel de session sur la station, avec une mission courte.

Exemple de campagne séquentielle après libération du GPU.

```bash
python3 -B -m scripts.agents.automation.codex_collaboration --write \
  --delegate 'Analyse les cas limites de la proposition' \
  'Prépare un brouillon technique et ses tests dans cet espace de travail'
```

La production avec `--write` est confinée par Codex à un répertoire neuf et privé sous le registre station, avec mode `workspace-write`, recherche et réseau désactivés, et répertoires temporaires globaux exclus. Le projet reste non approuvé. Les règles du dépôt sont copiées au démarrage. Les autres étapes restent en lecture seule. La campagne choisit les profils via le routeur, utilise un bail GPU exclusif sur toute la séquence et refuse de démarrer si Ollama a déjà un modèle résident, si le port llama.cpp est occupé, si la station signale un processus GPU, ou si une session propriétaire est prioritaire. Cette garantie suppose des clients coopératifs via le CAS. Elle ne s'appuie sur aucune capacité d'annulation d'une mission M2 externe.

Les sous-missions sont données par le propriétaire. Elles excluent la famille du producteur. La vérification finale exclut toutes les familles contributrices et donne un verdict documenté `PASS`, `FAIL` ou `INCONCLUSIVE`. Avec une délégation, il faut au moins trois familles admissibles pour terminer la campagne. Un verdict de modèle reste un avis, sans promotion automatique de connaissances. Chaque production complète reste dans `MemoryStore` sous `codex-private/handoffs`. Le destinataire reçoit des extraits bornés, ainsi que l'espace de travail commun. `--resume ID` reprend au prochain point de contrôle achevé. Après une interruption ou un résultat ambigu, le registre conserve l'état à rapprocher. Le tour potentiellement exécuté n'est pas rejoué automatiquement.

Un dépassement de contexte sans appel d'outil peut sélectionner une fenêtre supérieure, puis un autre moteur si une fenêtre suffisante existe. La reprise interactive de `codex_station` utilise le fil natif tant que son budget le permet. Avant un dépassement prévisible, elle ouvre un fil neuf à partir du bilan enregistré et de la demande de reprise. Ce bilan est borné aux 6 000 derniers caractères de la réponse. La transcription native complète reste disponible pour diagnostic. La passation anticipée et la compression interne Codex sont deux mécanismes distincts. La récupération après un échec opaque de cette compression et la correction automatique après rejet du vérificateur restent à valider.

### Flash Next 180B

Le profil Flash est explicite et local. Fournir un fichier JSON détenu par l'opérateur, avec des chemins absolus vers le binaire installé et le premier GGUF du modèle existant. Exemple de forme. Reporter les réglages réellement validés de la station.

```json
{
  "binary": "/chemin/local/llama-server",
  "model": "/chemin/local/Flash-Next-180B-Q2_0-00001-of-00002.gguf",
  "options": {
    "--flash-attn": "on",
    "--cache-type-k": "q8_0",
    "--cache-type-v": "q8_0"
  }
}
```

Exporter le chemin dans `TEL99_FLASH_PROFILE` et l'alias exact à servir dans `TEL99_CODEX_FLASH_ALIAS`. Le lanceur fixe le bind à `127.0.0.1:8080`, un slot et 65 536 tokens. Il exige un port libre, le GPU inoccupé et un état Ollama vide. Il valide ensuite la santé, le slot et le modèle annoncé, et contrôle la propriété du port avec `ss`. Il ne termine que le processus Flash qu'il a lancé. Si Flash est indisponible ou reçoit un appel Responses incompatible, le résultat de la réception le signale. L'alias autorisé et l'absence de score Flash dans le championnat expliquent le recours à un a priori conservateur du catalogue pour ce profil.

### Une recette, quatre étapes

Lancer les étapes progressivement après export de `TEL99_COORDINATION_STATE`. La recette ne télécharge rien. L'étape sans argument inspecte l'inventaire. Les étapes live prennent le bail partagé et refusent de décharger un modèle qui leur préexistait. Un bail actif ou un modèle Ollama conservé en cache peut donc différer un essai.

```bash
bash scripts/agents/automation/validate_codex_station.sh
bash scripts/agents/automation/validate_codex_station.sh --live
bash scripts/agents/automation/validate_codex_station.sh --qwen128
bash scripts/agents/automation/validate_codex_station.sh --collaborate
bash scripts/agents/automation/validate_codex_station.sh --flash
```

Les deux dernières étapes exigent la création d'un fichier dans le nouvel espace privé, un verdict indépendant et une vérification déterministe du contenu. L'étape `--flash` lance Flash pour la production et sollicite ensuite un vérificateur Ollama. Quitter simplement le lanceur pour revenir au profil Codex habituel.

## Réception de toutes les familles et admission au routeur

Le propriétaire a reçu le commit `4bf49695` sur la station avec Codex CLI 0.176.0 et a rapporté 50/50 tests réussis. Cette réception ne qualifie pas les nouveaux profils individuellement. Les campagnes utilisent désormais **uniquement les profils reçus sur la station**. Le lanceur Codex mono-tour reste disponible pour le diagnostic direct.

Le registre partagé par défaut est `~/station-ia/etat-agents`. Le catalogue découvre les GGUF de Bonsai 27B, Inkling 2 Mini, Nemotron 74B et Qwen4 dans `~/station-ia/modeles`. Pour Qwen4, il peut aussi réutiliser le blob GGUF Ollama reconnu par le catalogue. Le lanceur reprend les réglages existants de placement, d'ajustement VRAM, de KV Q8 et de threads. Il détecte le binaire local dans les répertoires moteur connus. Si l'installation utilise un autre emplacement, exporter `TEL99_LLAMA_SERVER` avec le chemin absolu du binaire existant.

Ollama expose Gemma4, les tags Qwen3.6 standard, 32K optimisé et NVFP4, et les profils Qwen4. Le test utilise le tag local et son digest, demande la fenêtre du profil lors du chargement et contrôle la fenêtre résidente avant et après le tour Responses. Le profil Flash utilise le JSON et l'alias de la section précédente. Le champ `options` accepte les réglages locaux de cache MoE, de chargement, d'ajustement VRAM et de KV. Les paramètres réseau, le modèle et le port restent fixés par le lanceur. Un serveur Flash manuel sur 18090, un autre processus llama.cpp détecté par `ss` ou `ps`, ou un processus GPU existant bloque la prise en charge. Ces contrôles s'ajoutent au bail exclusif et à la garde thermique.

```bash
# Inventaire en lecture seule. La qualification ne télécharge aucun fichier.
bash scripts/agents/automation/validate_codex_station.sh
bash scripts/agents/automation/validate_codex_station.sh --qualify gemma4:26b-a4b-it-qat
bash scripts/agents/automation/validate_codex_station.sh --qualify
bash scripts/agents/automation/validate_codex_station.sh --all
bash scripts/agents/automation/validate_codex_station.sh --collaborate
```

`--qualify` teste les profils détectés, ou chaque tag exact donné en argument. `--all` exige aussi un rapport pour tous les noms listés, y compris les absences. Pour inclure Flash, définir `TEL99_FLASH_PROFILE` et `TEL99_CODEX_FLASH_ALIAS`. Laisser les serveurs et travaux déjà lancés se terminer ou les arrêter uniquement par leur procédure habituelle avant la recette. Le script ne les arrête pas.

La recette vérifie, pour chaque profil, un petit aller-retour Responses avec commande terminal et marqueur unique observé dans la sortie d'outil. Elle conserve une preuve privée sous `codex-private/profiles` liée à la version CLI, à l'empreinte du lanceur, au digest et à la version Ollama, ou à la configuration, au binaire et à chaque fragment GGUF. Un modèle indisponible ou incompatible reste écarté et l'essai se poursuit avec les autres modèles si la station est toujours libre. Une mise à jour des éléments identifiants impose une nouvelle réception du profil. Les preuves individuelles déjà obtenues restent utilisables. Il n'y a pas de nouveau championnat.

Le classement demeure celui de TEL99. Flash reçoit une pénalité croissante avec le contexte estimé, fondée sur le débit plafond rapporté par le propriétaire, soit environ 15,3 tokens/s pour 7 352 tokens en plus de huit minutes. La recette conserve aussi la durée du petit tour réel pour départager les variantes d'un même modèle à fenêtre égale. Cette durée inclut la génération et l'outil. Elle ne sert pas de mesure de préremplissage pour les autres familles.

Pour Flash, le client Responses prévoit un délai d'inactivité proportionnel à la fenêtre et au préremplissage rapporté. La reconnexion automatique du flux Flash est désactivée pour éviter de répéter ce coût sur une coupure.

## Academy V3 autonome sur la station

La formation tourne dans `continuous_learning_worker`, indépendamment d'un chat Codex. Le worker emploie le parc Responses qualifié pour la distillation de mentors, la pratique, la critique, le transfert et la rétention existants. Lancer d'abord la réception des profils sur la station. Le worker sélectionne les mentors selon les compétences mesurées du championnat et répartit les passages du mentor critique entre les familles qualifiées distinctes. Flash peut intervenir comme mentor après sa réception Responses. Sa compétence pédagogique reste un a priori tant que ses résultats n'ont pas été mesurés.

```bash
bash scripts/agents/automation/start_codex_academy.sh --resume
```

Cette commande demande une reprise gardée de l'admission du worker, puis programme des tours bornés via le gestionnaire systemd utilisateur. Elle ne démarre pas les anciennes unités proactives. Si le propriétaire a une mission active ou en attente, ou si un moteur externe occupe la station, la reprise est différée. Sans `--resume`, la commande respecte les marqueurs de pause. Le minuteur transitoire continue après fermeture de Codex tant que le gestionnaire systemd utilisateur reste actif. Après un redémarrage de ce gestionnaire, relancer la même commande. Pour suspendre les prochains tours, utiliser `systemctl --user stop tel99-academy-codex.timer`. Les unités existantes se consultent en lecture seule avec le même script et `--status`. Leur configuration et leur activation restent sous contrôle de l'opérateur.

Chaque appel de modèle prend le CAS en arrière-plan et libère le moteur géré avant l'appel suivant. Quand le propriétaire redemande Codex, son lanceur annonce sa priorité. Un tour d'inférence Academy en cours surveille ce signal, interrompt son propre processus et rend le bail. Un chargement Ollama déjà envoyé peut retarder la reprise jusqu'à sa réponse ou son délai de garde. Les clients externes doivent participer au même registre pour la garantie d'exclusivité.

Les tours traitent les rétentions échues sur des problèmes inédits, puis alternent mentorat et pratique adaptative. Les évaluations réservées utilisent un espace vide, sans outils shell ni mémoire Codex implicite. La méthode et le témoin sont évalués sur le même profil avec la parité prévue par le worker. Seul un gain comparé sans régression autorise la promotion d'une méthode distillée dans la mémoire commune, la mémoire du rôle et les candidats Skill existants. Les fichiers Skill actifs ne sont pas modifiés automatiquement. Les dates de rétention J+1 et J+7 restent des échéances, et un succès assisté ne vaut pas rétention autonome.

Une production privée Codex acceptée par une autre famille peut proposer une leçon transférable. Seul le résumé filtré et une empreinte de provenance entrent dans la file de candidats de la mémoire Academy. Le worker traite ce retour au prochain tour de mentorat disponible, derrière la production propriétaire et la rétention échue. La recette synthétique exclut ces enregistrements et les productions peuvent les désactiver avec `--no-learning`. Les missions réelles de `agent_cli` rappellent les méthodes déjà validées. Les missions revues enregistrent les références rappelées et l'issue de la première revue indépendante, sans conserver le texte de la mission dans cet indicateur. Un rappel observé sur une mission réelle ne mesure pas à lui seul un gain causal.

```bash
bash scripts/agents/automation/start_codex_academy.sh --dashboard
bash scripts/agents/automation/start_codex_academy.sh --once
```

Le tableau de bord terminal, également exportable avec `--dashboard-json`, distingue pratique, succès sans aide, succès assistés, gains A/B, régressions, niveau franchi, généralisation testée, rétention et observations de missions réelles. Des compteurs à zéro indiquent une absence de preuve enregistrée. Les tests Cloud emploient des sorties moteur simulées, des fichiers d'état temporaires et le CAS local. Une première distillation sur la RTX, la libération lors d'une demande propriétaire et les échéances J+1 et J+7 constituent les validations station suivantes. Aucun service n'a été activé depuis le Cloud.

### Reprise après un déchargement différé

Après chaque tour géré, le bail GPU reste détenu pendant la demande de déchargement et l'attente de libération. Pour Ollama, le lanceur vérifie que le modèle qu'il a chargé est le seul résident avant de demander son expiration avec le contexte chargé. Il attend ensuite la disparition du modèle, l'absence de processus de calcul GPU et l'absence de processus ou de port llama.cpp encore actif. Après llama.cpp, le lanceur attend d'abord la sortie de son propre processus, puis utilise les mêmes sondes. Le délai de sondage est de 45 secondes, auquel peut s'ajouter la durée du dernier appel de sondage.

Si cette libération demeure incertaine, le lot s'arrête sur le profil concerné. Le verdict Responses et outil obtenu avant ce blocage est conservé. La relance de `--all` saute les profils déjà qualifiés dont l'empreinte est compatible, notamment la qualification Qwen4 128K obtenue sur le lanceur précédent à version CLI, moteur et modèle identiques. Aucun moteur externe n'est arrêté par cette procédure.

### Renouvellement adaptatif du curriculum

Le cycle Academy réserve un créneau de renouvellement tous les six tours, après les rétentions échues. Les autres créneaux conservent leur déroulement. Le rôle et la famille du mentor proposant tournent parmi les rôles existants et les modèles qualifiés. Le reviewer vient d'une autre famille. La stase, les répétitions, les régressions et la maîtrise des épreuves existantes peuvent déclencher une nouvelle proposition. Un refus rend la main au cycle ordinaire.

Le mentor reçoit des descriptions bornées des leçons de production revues, des catégories d'erreurs confirmées, des domaines de missions propriétaire et des faits qualifiés de la veille. Ces signaux orientent le domaine et la procédure, sans transmettre de transcriptions ni de données métier brutes. Deux types d'oracle démarrent ce renouvellement : tri de preuves sous contraintes et optimisation d'un plan avec prérequis, budget et RAM. Les modèles proposent le domaine, la compétence et la méthode sous forme déclarative. Chaque corrigé est calculé localement à partir d'une graine distincte. Un programme doit passer un contrôle témoin et un contre-exemple déterministes, ainsi qu'une revue par une autre famille avant de rejoindre le curriculum dans le MemoryStore existant.

Les nouveaux programmes commencent au niveau 5. Deux réussites autonomes distinctes au même niveau autorisent la montée suivante. La taille d'une instance reste bornée pour l'oracle local, tandis que les contraintes et les valeurs varient. L'évaluation reprend les reçus A/B avec parité du worker existant. Les méthodes ne rejoignent la mémoire opérationnelle qu'après un gain comparable sans régression. La rétention J+1 et J+7 réutilise le modèle attesté, des graines différentes et une généralisation à une difficulté supérieure. Un mentor ne fournit ni code d'oracle ni corrigé, et ne peut pas approuver seul un programme. Les deux oracles actuels permettent de nouveaux domaines et compétences objectivement mesurables. D'autres modes de vérification devront être ajoutés au code de confiance pour couvrir des exercices qui ne peuvent pas se ramener à ces règles.

`--dashboard` expose les alertes par rôle. `--dashboard-json` fournit aussi les mesures par famille ou programme, les compétences historiques encore non évaluées, la généralisation et les rappels des méthodes du curriculum sur des missions réelles. Une revue indépendante après rappel atteste l'issue de la mission, sans établir à elle seule un effet causal du curriculum.
