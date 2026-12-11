#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
cd "$repo"
if [[ $# -gt 1 || ${1:-} != "" && ${1:-} != --live ]]; then
    echo "Usage: bash scripts/agents/automation/validate_codex_station.sh [--live]" >&2
    exit 2
fi
: "${TEL99_COORDINATION_STATE:?Exporter le chemin du registre CAS utilisé par les agents}"
test -d "$TEL99_COORDINATION_STATE"
python3 -B -m unittest tests.test_codex_station tests.test_codex_model_router -q
codex --version
setpriv --version
nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv
python3 -B -m scripts.agents.automation.ide_coordination engines --state "$TEL99_COORDINATION_STATE"

runner=(python3 -B -m scripts.agents.automation.codex_station)
prompt='Sans lire de fichiers et sans réseau, exécute la commande locale printf "TEL99_RECETTE_OK\n" avec ton outil terminal, puis restitue le marqueur en une phrase.'
"${runner[@]}" --inspect "$prompt"
if [[ ${1:-} != --live ]]; then
    exit 0
fi
first=$("${runner[@]}" "$prompt")
printf '%s\n' "$first"
mission=$(printf '%s\n' "$first" | python3 -c '
import json, sys
r = json.load(sys.stdin)
assert r["status"] == "completed" and r["tool_completed"]
assert "TEL99_RECETTE_OK" in r["answer"]
print(r["mission"])
')
second=$("${runner[@]}" --resume "$mission"     'Restitue le marqueur précédent en une phrase, sans commande ni lecture de fichiers.')
printf '%s\n' "$second" | python3 -c '
import json, sys
r = json.load(sys.stdin)
assert r["status"] == "completed" and "TEL99_RECETTE_OK" in r["answer"]
print("Réception réussie pour le profil sélectionné et la reprise native.")
'
