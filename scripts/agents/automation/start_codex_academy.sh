#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
cd "$repo"
export TEL99_COORDINATION_STATE="${TEL99_COORDINATION_STATE:-$HOME/station-ia/etat-agents}"
export TEL99_STATION_RTX=1
test -d "$TEL99_COORDINATION_STATE"
# Optional pilot knobs. Keep the existing defaults until station reception.
pause_interval=${TEL99_ACADEMY_PAUSE_SECONDS:-300}
batch_turns=${TEL99_ACADEMY_BATCH_TURNS:-1}
direct_mode=${TEL99_ACADEMY_DIRECT:-0}
pair_reuse=${TEL99_ACADEMY_PAIR_REUSE:-0}
case "$pause_interval" in 120|180|240|300) ;; *) echo "Pause Academy: 120, 180, 240 ou 300 secondes" >&2; exit 2 ;; esac
case "$batch_turns" in 1|2|3|4) ;; *) echo "Tours Academy: 1..4" >&2; exit 2 ;; esac
case "$direct_mode" in 0|1) ;; *) echo "Mode direct Academy: 0 ou 1" >&2; exit 2 ;; esac
case "$pair_reuse" in 0|1) ;; *) echo "Réutilisation paire Academy: 0 ou 1" >&2; exit 2 ;; esac
worker=(python3 -B -m scripts.agents.automation.continuous_learning_worker --state-root "$TEL99_COORDINATION_STATE")
case "${1:-}" in
    --status)
        systemctl --user show tel99-academy-codex.timer tel99-g8.timer tel99-academy-nuit-v2.service \
            --property=Id,LoadState,ActiveState,SubState
        exit
        ;;
    --dashboard-json) exec "${worker[@]}" --action academy-dashboard ;;
    --dashboard)
        "${worker[@]}" --action academy-dashboard | python3 -c '
import json, sys
data = json.load(sys.stdin)
print("{:<22} {:>9} {:>9} {:>9} {:>5} {:>4} {:>9} {:>9} {:>8} {:>8}  {}".format("Rôle", "Pratique", "Autonome", "Assisté", "Gains", "Niv.", "Rét. auto", "Rét. aide", "Génér.", "Travail", "Diagnostic"))
for label, row in data["roles"].items():
    practice = "{}/{}".format(row["practice_passes"], row["practice_attempts"])
    unaided = "{}/{}".format(row["unaided_passes"], row["paired"])
    assisted = "{}/{}".format(row["assisted_passes"], row["paired"])
    generalized = "{}/{}".format(row["generalization_passes"], row["generalization_tests"])
    work = "{}/{}".format(row["work_independent_passes"], row["work_observations"])
    flags = ", ".join(label for key, label in (
        ("missing_competency", "à démontrer"), ("stagnation", "stagnation"),
        ("mastery", "maîtrise"), ("ceiling", "plafond historique"), ("regressions", "régression"),
        ("unproductive_repetition", "répétition improductive"), ("repetitions", "doublons")) if row[key])
    print("{:<22} {:>9} {:>9} {:>9} {:>5} {:>4} {:>9} {:>9} {:>8} {:>8}  {}".format(
        label, practice, unaided, assisted, row["observed_gains"], row["highest_unaided_level"] or "-",
        row["retention_autonomous_passes"], row["retention_assisted_passes"], generalized, work, flags or "-"))
'
        exit
        ;;
    --once) exec "${worker[@]}" --action run-academy-live --minutes 45 ;;
    --resume)
        systemctl --user show-environment >/dev/null
        "${worker[@]}" --action resume-guarded
        ;;
    "") ;;
    *) echo "Usage · bash scripts/agents/automation/start_codex_academy.sh [--resume|--once|--dashboard|--dashboard-json|--status]" >&2; exit 2 ;;
esac
if systemctl --user is-active --quiet tel99-academy-codex.timer; then
    echo "Planification Academy active."
    exit 0
fi
# Forward only the local station settings this worker needs.
variables=(--setenv="PATH=$PATH" --setenv=TEL99_STATION_RTX=1 --setenv="TEL99_COORDINATION_STATE=$TEL99_COORDINATION_STATE"
           --setenv="TEL99_ACADEMY_DIRECT=$direct_mode" --setenv="TEL99_ACADEMY_BATCH_TURNS=$batch_turns"
           --setenv="TEL99_ACADEMY_PAIR_REUSE=$pair_reuse")
for key in TEL99_STATION_ROOT TEL99_LLAMA_SERVER TEL99_FLASH_PROFILE TEL99_CODEX_FLASH_ALIAS TEL99_CODEX_QWEN128_ALIAS LD_LIBRARY_PATH CUDA_VISIBLE_DEVICES; do
    if [[ -v "$key" ]]; then
        variables+=(--setenv="$key=${!key}")
    fi
done
exec systemd-run --user --unit=tel99-academy-codex --on-active=1s --on-unit-inactive="${pause_interval}s" \
    --working-directory="$repo" "${variables[@]}" "${worker[@]}" --action run-academy-live --minutes 45
