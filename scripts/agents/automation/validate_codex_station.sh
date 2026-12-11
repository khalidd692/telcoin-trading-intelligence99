#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
cd "$repo"
if [[ $# -gt 1 ]]; then
    echo "Usage: bash scripts/agents/automation/validate_codex_station.sh [--live|--qwen128|--collaborate|--flash]" >&2
    exit 2
fi
: "${TEL99_COORDINATION_STATE:?Exporter le chemin du registre CAS utilisé par les agents}"
test -d "$TEL99_COORDINATION_STATE"
python3 -B -m unittest tests.test_codex_station tests.test_codex_collaboration tests.test_codex_model_router -q
codex --version
nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv
python3 -B -m scripts.agents.automation.ide_coordination engines --state "$TEL99_COORDINATION_STATE"

runner=(python3 -B -m scripts.agents.automation.codex_collaboration)
case "${1:-}" in
    "") python3 -B -m scripts.agents.automation.codex_station --inspect 'Inventaire lecture seule.' ;;
    --live) "${runner[@]}" --smoke 32768 ;;
    --qwen128) "${runner[@]}" --smoke 131072 ;;
    --collaborate|--flash)
        options=()
        if [[ ${1:-} == --flash ]]; then
            : "${TEL99_FLASH_PROFILE:?Chemin du profil Flash Next local requis}"
            : "${TEL99_CODEX_FLASH_ALIAS:?Alias Flash Next local requis}"
            options+=(--flash-profile "$TEL99_FLASH_PROFILE" --flash-first)
        fi
        result=$("${runner[@]}" "${options[@]}" --write \
            'Crée uniquement recette.txt dans cet espace de travail. Vérifie que le fichier contient exactement TEL99_RECETTE_OK. La vérification indépendante doit lire ce fichier et rendre son verdict.')
        printf '%s\n' "$result"
        printf '%s\n' "$result" | python3 -c '
import json, os, sys
from pathlib import Path
r = json.load(sys.stdin)
path = Path(os.environ["TEL99_COORDINATION_STATE"]) / "codex-private" / "workspaces" / r["id"] / "recette.txt"
if (r.get("verdict") != "PASS" or path.is_symlink() or not path.is_file()
        or path.read_bytes().strip() != b"TEL99_RECETTE_OK"):
    raise SystemExit("Recette refusée · livrable ou preuve indépendante invalide.")
'
        ;;
    *) echo "Etape inconnue · $1" >&2; exit 2 ;;
esac
