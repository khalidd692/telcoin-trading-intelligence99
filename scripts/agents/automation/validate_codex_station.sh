#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
cd "$repo"
export TEL99_COORDINATION_STATE="${TEL99_COORDINATION_STATE:-$HOME/station-ia/etat-agents}"
test -d "$TEL99_COORDINATION_STATE"
python3 -B -m unittest tests.test_codex_station tests.test_codex_collaboration tests.test_codex_fleet tests.test_codex_model_router -q
codex --version
nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv

fleet=(python3 -B -m scripts.agents.automation.codex_fleet)
runner=(python3 -B -m scripts.agents.automation.codex_collaboration)
mode=${1:-}
if [[ $# -gt 0 ]]; then
    shift
fi
case "$mode" in
    "") "${fleet[@]}" ;;
    --qualify) "${fleet[@]}" --qualify "$@" ;;
    --all)
        : "${TEL99_FLASH_PROFILE:?Chemin du profil Flash Next local requis}"
        : "${TEL99_CODEX_FLASH_ALIAS:?Alias Flash Next local requis}"
        "${fleet[@]}" --qualify \
            Ternary-Bonsai-2.5-27B-Q2_0.gguf Inkling-2-Mini-UD-IQ3_XXS.gguf Nemotron-Bolt-74B.gguf \
            gemma4:26b-a4b-it-qat qwen3.6:35b tel99-codex-qwen36:32k qwen36-nvfp4-test:latest \
            qwen4:35b-a3b-q4_K_M qwen4-35b-a3b-q4_K_M.gguf \
            tel99-codex-qwen4:32k tel99-codex-qwen4:64k \
            "${TEL99_CODEX_QWEN128_ALIAS:-tel99-codex-qwen4:128k}" "$TEL99_CODEX_FLASH_ALIAS" ;;
    --live) "${runner[@]}" --smoke 32768 ;;
    --qwen128) "${runner[@]}" --smoke 131072 ;;
    --collaborate|--flash)
        options=()
        if [[ "$mode" == --flash ]]; then
            : "${TEL99_FLASH_PROFILE:?Chemin du profil Flash Next local requis}"
            : "${TEL99_CODEX_FLASH_ALIAS:?Alias Flash Next local requis}"
            options+=(--flash-first)
        fi
        result=$("${runner[@]}" "${options[@]}" --write --no-learning \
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
    *) echo "Etape inconnue · $mode" >&2; exit 2 ;;
esac
