# Recette indépendante TEL99 sous Xubuntu

## État de la livraison vérifiée

**Décision au 30 novembre 2026.** Mise en service détachée et G8 de nuit en attente. L'exclusivité Ollama, la priorité propriétaire et la déduplication G8 échouent sur la dernière capture d'Antigravity. Les scripts de recette travaillent sur une copie de la livraison et des états temporaires.

- Base Git `a82658a9`, tête locale de [PR 216](https://github.com/khalidd692/telcoin-trading-intelligence99/pull/216) et descendante de [PR 215](https://github.com/khalidd692/telcoin-trading-intelligence99/pull/215).
- Capture initiale des modifications suivies sous `scripts/agents` ayant pour SHA-256 `bf975a192b00c29af551d311bafff57152aae328ff3c2b014c6ab6be02a9eeef`. La dernière capture testée `e7ac5df56efdee315aedbd39a32a22aa977b50a0118892b844446b5ad5e04a89` intègre la correction du parseur projet. Le groupe de régression passe ce contrôle et conserve six échecs.
- Capture du lanceur `~/TEL99-LINUX/tel99` ayant pour SHA-256 `15be611bfce903568ccd5c31adc082d4d8a1353e7ecf54dd152bb004411d71cf`.
- Les registres de continuité sont accessibles dans [#94](https://github.com/khalidd692/telcoin-trading-intelligence99/issues/94), [#214](https://github.com/khalidd692/telcoin-trading-intelligence99/issues/214) et [Notion](https://app.notion.com/p/42335b7d66528192a704d0c53528d557).

Sur la copie, les **71 tests existants passent**. Ils couvrent les baux inter-moteurs, la récupération d'un bail orphelin, le projet sur livrables factices, la reprise sans rejeu des missions acceptées, G6, la concurrence entre deux cycles G8 et les mécanismes d'évolution. Les livrables de test et les retours des modèles sont des fixtures. La recette des modèles installés, de Docker, de systemd et d'un cycle nocturne reste à faire sur l'hôte.

| Contrôle indépendant | Résultat observé |
| --- | --- |
| Deux processus Ollama avec le même registre CAS | Le second acquiert le bail `engine:ollama` et remplace celui du premier. |
| Priorité propriétaire déjà signalée, attente d'inférence de zéro seconde | Une demande en arrière-plan obtient le bail malgré le signal d'un autre PID. |
| Priorité dans le registre commun avec `--state-root` G8 distinct | G8 appelle le modèle factice au lieu de rendre `YIELDED_TO_OWNER`. |
| Désactivation G8 juste avant l'écriture d'un cycle du jour | L'écrivain de contrôle efface `daily_executed_keys` du cycle terminé. |
| `--critique --dry-run` | Le CLI appelle `run_reviewed_task`. Le test intercepte cet appel avant toute génération. |
| `--team` sans ancien répertoire mémoire | Le CLI crée et sème la mémoire canonique. Le test utilise un répertoire temporaire. |
| Entrée CLI du projet sur Python 3.14 | La première capture lève une exception à la construction du parseur. Le contrôle passe sur la seconde capture après l'échappement de `%`. |
| Lanceur `project` sans accès Docker | Le lanceur ajoute `--no-sandbox`. Le runner capturé accepte ce repli, qui ne satisfait pas la recette. |
| Lanceur `task`, `project`, `learn` et `proactive` | Le wrapper énergie installé peut appeler automatiquement `sudo -n /usr/local/sbin/tel99-boost`. Les commandes de recette appellent directement les modules Python. |
| Accès système depuis le sandbox Codex | Socket Docker locale refusée. Bus systemd et vérification des unités refusés par l'isolation du sandbox. Le calendrier 02 h 15 est reconnu. |

Le bail commun doit rester exclusif quel que soit le PID ou le nom du moteur. L'admission de l'arrière-plan doit respecter la priorité propriétaire jusque dans la transaction d'acquisition. Les écritures de contrôle et de feedback G8 doivent garder l'état de déduplication du dernier cycle. Les commandes de lecture et les aperçus doivent éviter toute écriture dans la mémoire canonique. La mise en service des projets utilise le bac à sable Docker épinglé par digest avec échec fermé.

## Rejouer les tests sur une copie

Copier le script de recette au même chemin dans une copie isolée de la version d'Antigravity à recevoir. Puis lancer depuis la racine de cette copie.

```bash
git rev-parse HEAD
recette_tmp=$(mktemp -d)
for groupe in existing regressions; do
  env -i PATH=/usr/bin:/bin HOME="$recette_tmp" LC_ALL=C.UTF-8 \
    python3 -B docs/agents/verify_linux_operator_handoff.py "$groupe"
done
bash -n "$HOME/TEL99-LINUX/tel99"
systemd-analyze calendar --iterations=2 '*-*-* 02:15:00'
```

Attendre des résultats verts sur les deux groupes et une preuve que la commande projet ne bascule plus sans bac à sable. Pour la recette hôte, relever la configuration d'Ollama sans lire son environnement, contrôler le digest Docker et le gestionnaire systemd utilisateur.

```bash
systemctl show tel99-ollama.service --property=ActiveState,SubState,FragmentPath,User,AppArmorProfile
pid=$(systemctl show tel99-ollama.service --property=MainPID --value)
test "$pid" -gt 0 && cat "/proc/$pid/attr/current"
swapon --show
ls -l /dev/dri/renderD*
systemctl --user show --property=Version --value
loginctl show-user "$(id -u)" --property=Linger --value
docker --host unix:///var/run/docker.sock image inspect \
  'python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b' \
  --format '{{.Id}}'
```

Avant la validation finale, effectuer une mission courte, puis un mini-projet de recette dans un dossier vide. Vérifier la séparation du producteur et du vérificateur, le journal et le retour des artefacts depuis un nouveau terminal. Suspendre au point de contrôle, vérifier le retour de la demande du propriétaire, reprendre puis contrôler que les identifiants `ACCEPTED` restent inchangés. Pour G8 effectuer un cycle borné et un rejeu du même jour sur un bac d'essai autorisé, puis vérifier le brief, la déduplication, l'absence de concurrence et la conservation de la mémoire. Laisser le timer désactivé pendant ces essais.

## Commandes après validation de la livraison

L'exemple utilise le checkout Linux et le registre partagé déjà sélectionnés par défaut dans la capture. Confirmer le registre et le commit avec Antigravity au moment du transfert, puis employer les mêmes valeurs pour tous les points d'entrée et le timer.

```bash
repo="$HOME/TEL99-LINUX/integration"
project="$HOME/TEL99-LINUX/projets/recette-autonome"
cd "$repo"
state=$(/usr/bin/python3 -B -c 'from scripts.agents.automation.ide_coordination import default_coordination_state_root; print(default_coordination_state_root())')
printf '%s\n' "$state"
# Le manifeste de réception doit identifier cette même racine.
export TEL99_COORDINATION_STATE="$state"
export TEL99_LINUX_LOCAL=1
unset TEL99_DISABLE_INFERENCE_LEASE

python3 -B -m scripts.agents.automation.agent_cli --team
python3 -B -m scripts.agents.automation.agent_cli --status
python3 -B -m scripts.agents.automation.agent_cli --task 'Rédige une note de prise en main du projet.' --role documentation --dry-run
python3 -B -m scripts.agents.automation.agent_cli --task 'Rédige une note de prise en main du projet.' --role documentation --confidential
python3 -B -m scripts.agents.automation.autonomous_project_runner --project "$project" \
  --task 'Prépare un calculateur Python minimal avec tests unitaires et README.' --confidential
python3 -B -m scripts.agents.automation.autonomous_project_runner --project "$project" --progress
```

Utiliser le runner installé directement pour garantir le bac à sable dans la commande projet. Les types de données de test restent synthétiques. Le résultat d'un projet se lit dans `artifacts/delivery_report.json`, son avancement dans `progress`, et l'apprentissage et le brief G8 dans la sortie du worker.

```bash
python3 -B -m scripts.agents.automation.continuous_learning_worker --state-root "$state" --action status
python3 -B -m scripts.agents.automation.autonomous_project_runner --project "$project" --control pause
python3 -B -m scripts.agents.automation.autonomous_project_runner --project "$project" --control resume
python3 -B -m scripts.agents.automation.autonomous_project_runner --project "$project" --control stop
```

Après arrêt par marqueur, attendre que `progress` indique `runner_active: false`. Garder le dossier du projet et le plan scellé. Une reprise conserve les paramètres d'origine du périmètre, en particulier `--confidential` et l'éventuel `--role`.

```bash
python3 -B -m scripts.agents.automation.autonomous_project_runner --project "$project" \
  --resume-process --confidential
```

Pour un projet approuvé à poursuivre en arrière-plan, lancer la reprise une seule fois sous le gestionnaire utilisateur. La commande présuppose une session utilisateur active et un plan scellé. La persistance après déconnexion se vérifie avec `loginctl`.

```bash
systemd-run --user --unit=tel99-owner-project --collect \
  --working-directory="$repo" \
  --setenv=TEL99_COORDINATION_STATE="$state" --setenv=TEL99_LINUX_LOCAL=1 \
  --property=UnsetEnvironment=TEL99_DISABLE_INFERENCE_LEASE \
  -- /usr/bin/python3 -B -m scripts.agents.automation.autonomous_project_runner \
    --project "$project" --resume-process --confidential
journalctl --user -u tel99-owner-project.service -n 50 --no-pager
python3 -B -m scripts.agents.automation.autonomous_project_runner --project "$project" --progress
```

Pour un incident isolé, inspecter d'abord le projet et son état durable, puis reprendre via le plan scellé. Si la mission est bloquée par une cause d'infrastructure confirmée, `recovery_tool` peut remettre cette mission seule en `ACK`.

```bash
campaign="$project/state/campaign-recette-autonome"
python3 -B -m scripts.agents.automation.recovery_tool inspect --state "$project/state"
python3 -B -m scripts.agents.automation.recovery_tool requeue-infra \
  --state "$campaign" --mission-id "$mission_id"
```

## Planification G8 désactivée

Une fois la recette finale signée, utiliser l'ordonnanceur utilisateur pour appeler le worker G8 existant. Le créneau local est à 02 h 15, sans réveil forcé ni rattrapage après une extinction. Une condition locale couvre les reprises de veille hors de la fenêtre 02 h–06 h. L'environnement impose le chemin avec bail. Le worker continue d'appliquer ses limites de ressources et son dédoublonnage par date. L'exemple reprend la racine par défaut de la seconde capture sous Linux. Aligner cette valeur sur celle du manifeste de réception si le propriétaire utilise une racine explicite.

`~/.config/systemd/user/tel99-g8.service`

```ini
[Unit]
Description=TEL99 G8, cycle proactif local

[Service]
Type=oneshot
WorkingDirectory=%h/TEL99-LINUX/integration
Environment=TEL99_COORDINATION_STATE=%h/TEL99-LINUX/state
Environment=TEL99_LINUX_LOCAL=1
UnsetEnvironment=TEL99_DISABLE_INFERENCE_LEASE
NoNewPrivileges=yes
UMask=0077
ExecCondition=/usr/bin/python3 -B -c 'from datetime import datetime; raise SystemExit(not 2 <= datetime.now().hour < 6)'
ExecStart=/usr/bin/python3 -B -m scripts.agents.automation.continuous_learning_worker --action run-proactive-live --trigger systemd_user_timer
```

`~/.config/systemd/user/tel99-g8.timer`

```ini
[Unit]
Description=TEL99 G8, créneau nocturne local

[Timer]
OnCalendar=*-*-* 02:15:00
Persistent=false
WakeSystem=false

[Install]
WantedBy=timers.target
```

Après validation explicite de la recette et installation des deux fichiers par le propriétaire.

```bash
systemd-analyze --user verify "$HOME/.config/systemd/user/tel99-g8.service" "$HOME/.config/systemd/user/tel99-g8.timer"
systemctl --user daemon-reload
systemctl --user enable --now tel99-g8.timer
systemctl --user list-timers tel99-g8.timer
journalctl --user -u tel99-g8.service -n 50 --no-pager
```

Pour suspendre les prochains déclenchements, exécuter `systemctl --user disable --now tel99-g8.timer`. Pour suspendre G6 et G8 au niveau de l'application, appeler `continuous_learning_worker --state-root "$state" --action pause`. La commande `--action resume` rétablit l'admission. Attendre la fin du point de contrôle si un cycle est actif avant de changer de version ou de restaurer la mémoire.
