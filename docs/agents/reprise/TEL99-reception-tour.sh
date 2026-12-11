#!/usr/bin/env bash
# Reception technique isolee uniquement. Pas de deploiement.
set -Eeuo pipefail
umask 077
export LC_ALL=C.UTF-8
LOCAL="$HOME/station-ia/tel99-max-intel"
STATE="$HOME/station-ia/etat-agents"
REMOTE='https://github.com/khalidd692/telcoin-trading-intelligence99.git'
EXPECTED='70b5ffaa7449a529cc82f1b71aa5ac732e4cad05'
PR='831ab73c42d6e9268c327e2f89267dde5dfdeb57'
R=$(mktemp -d "$HOME/TEL99-RECEPTION-TOUR-XXXXXX")
exec > >(tee "$R/RAPPORT-FINAL.txt") 2>&1
finish() { rc=$?; trap - EXIT; printf '\nFIN rc=%s : %s\nDossier : %s\n' "$rc" "$(date -Is)" "$R"; printf '%s\n' "$rc" > "$R/TERMINE"; exit "$rc"; }
trap finish EXIT
fail() { echo "BLOCAGE : $*"; exit 1; }
echo "TEL99 — reception isolee — $(date -Is)"
command -v nvidia-smi >/dev/null || fail 'GPU NVIDIA absent : executer sur la tour.'
nvidia-smi --query-gpu=name,memory.total,temperature.gpu --format=csv
nvidia-smi --query-gpu=name --format=csv,noheader | grep -q 'RTX 5060 Ti' || fail 'GPU attendu absent.'
[[ -d "$STATE" ]] || fail 'Etat TEL99 absent.'
git -C "$LOCAL" rev-parse --is-inside-work-tree >/dev/null || fail 'Depot local absent.'
LOCAL=$(realpath "$LOCAL")
echo '===== INVENTAIRE DES SERVICES (lecture seule) ====='
SOURCES=("$LOCAL")
systemctl --user list-unit-files 'tel99*' --no-pager || true
systemctl --user list-units 'tel99*' --all --no-pager || true
for unit in tel99-academy-codex.service tel99-proactive.service; do
  wd=$(systemctl --user show "$unit" -p WorkingDirectory --value 2>/dev/null || true)
  printf '%s : %s\n' "$unit" "$wd"
  if [[ -n "$wd" && "$wd" != / ]]; then
    [[ -d "$wd" ]] || fail "Repertoire service introuvable : $unit"
    top=$(git -C "$wd" rev-parse --show-toplevel 2>/dev/null) || fail "Code service non identifie : $unit"
    top=$(realpath "$top")
    [[ "$top" == "$HOME/station-ia/"* ]] || fail "Depot service hors station : $unit"
    found=0
    for p in "${SOURCES[@]}"; do [[ "$p" != "$top" ]] || found=1; done
    if [[ "$found" == 0 ]]; then SOURCES+=("$top"); fi
  fi
done
# Inventaire des autres checkouts, sans les fusionner automatiquement.
find "$HOME/station-ia" -maxdepth 4 -name .git -print -prune > "$R/DEPOTS-LOCAUX.txt"
cat "$R/DEPOTS-LOCAUX.txt"
for unit in tel99-academy-codex.timer tel99-proactive.timer; do
  printf '%s : ' "$unit"; systemctl --user is-enabled "$unit" 2>/dev/null || true
done
loginctl show-user "$USER" -p Linger 2>/dev/null || true
echo '===== SOURCES LOCALES ====='
SHAS=()
for p in "${SOURCES[@]}"; do
  [[ -z "$(git -C "$p" status --porcelain --untracked-files=normal)" ]] || fail "Depot local non propre : $p. Aucun fichier ecrase."
  sha=$(git -C "$p" rev-parse HEAD)
  SHAS+=("$sha")
  printf '%s %s\n' "$sha" "$p"
done
printf '%s\n' "${SHAS[@]}" > "$R/SOURCES-SHA.txt"
echo '===== CLONE CONSOLIDE SEPARE ====='
git clone --no-local --no-checkout -- "$LOCAL" "$R/checkout"
cd "$R/checkout"
git -c core.hooksPath=/dev/null checkout --detach "${SHAS[0]}"
merge_local() {
  git merge-base HEAD "$1" >/dev/null || fail "Pas d'ancetre commun : $1"
  if ! git merge-base --is-ancestor "$1" HEAD; then
    git -c core.hooksPath=/dev/null -c user.name='TEL99 Reception' -c user.email='tel99-reception@localhost' merge --no-ff --no-edit "$1" || fail "Conflit : $1 (clone conserve)"
  fi
}
for ((i=1;i<${#SOURCES[@]};i++)); do
  git fetch --no-tags "${SOURCES[i]}" HEAD
  [[ "$(git rev-parse FETCH_HEAD)" == "${SHAS[i]}" ]] || fail 'Source locale modifiee.'
  merge_local "${SHAS[i]}"
done
timeout 180 git fetch --no-tags "$REMOTE" "$EXPECTED"
[[ "$(git rev-parse FETCH_HEAD)" == "$EXPECTED" ]] || fail 'Candidat distant inattendu.'
git merge-base --is-ancestor "$PR" "$EXPECTED" || fail 'Historique PR absent.'
merge_local "$EXPECTED"
for sha in "${SHAS[@]}" "$EXPECTED"; do
  git merge-base --is-ancestor "$sha" HEAD || fail "Historique perdu : $sha"
done
[[ -z "$(git status --porcelain)" ]] || fail 'Clone consolide non propre.'
for i in "${!SOURCES[@]}"; do
  [[ "$(git -C "${SOURCES[i]}" rev-parse HEAD)" == "${SHAS[i]}" ]] || fail 'Source locale changee.'
  [[ -z "$(git -C "${SOURCES[i]}" status --porcelain)" ]] || fail 'Source locale changee.'
  git diff --check "${SHAS[i]}" HEAD
  git diff --stat "${SHAS[i]}" HEAD > "$R/DIFF-SOURCE-$i.txt"
done
git rev-parse HEAD > "$R/CANDIDAT-CONSOLIDE-SHA.txt"
echo '===== ECONOMIE ====='
git ls-files | grep -Ei 'economic|economy|near_market|autonomy_policy|m2_pme|m3_contract' > "$R/INVENTAIRE-ECONOMIE.txt" || true
cat "$R/INVENTAIRE-ECONOMIE.txt"
for f in scripts/agents/automation/economic_proactivity.py scripts/agents/automation/near_market_worker.py scripts/agents/automation/economic_link.py docs/agents/exploitation/autonomy_policy.json; do
  if [[ -f "$f" ]]; then echo "PRESENT : $f"; else echo "ABSENT A EXAMINER : $f"; fi
done
echo '===== TESTS CIBLES HORS RESEAU ====='
command -v bwrap >/dev/null || fail 'bwrap indisponible : tests non executes.'
mkdir -p "$R/home-test" "$R/tmp-test" "$R/state-test"
SB=(bwrap --unshare-net --unshare-pid --die-with-parent --new-session --ro-bind /usr /usr --ro-bind /etc /etc --dev /dev --proc /proc --tmpfs /tmp --dir /work --bind "$R" /work --clearenv --setenv PATH /usr/bin:/bin --setenv HOME /work/home-test --setenv TMPDIR /work/tmp-test --setenv TEL99_COORDINATION_STATE /work/state-test --setenv LANG C.UTF-8 --setenv PYTHONDONTWRITEBYTECODE 1 --setenv PYTHONNOUSERSITE 1 --setenv TEL99_ACADEMY_DIRECT 0 --setenv TEL99_ACADEMY_PAIR_REUSE 0 --chdir /work/checkout)
for path in /bin /sbin /lib /lib64; do
  if [[ -L "$path" ]]; then SB+=(--symlink "$(readlink "$path")" "$path"); elif [[ -d "$path" ]]; then SB+=(--ro-bind "$path" "$path"); fi
done
"${SB[@]}" /usr/bin/true || fail 'Isolation bwrap non fonctionnelle.'
modules=(tests.test_agent_cli_collective tests.test_codex_academy tests.test_academy_productivity_pilot tests.test_continuous_learning_worker tests.test_codex_collaboration tests.test_night_service_runner)
for m in test_economic_link test_model_aptitudes test_dashboard_productivity; do
  if [[ -f "tests/$m.py" ]]; then modules+=("tests.$m"); fi
done
failed=0
for mod in "${modules[@]}"; do
  echo "--- $mod ---"
  if timeout --kill-after=10s 300s "${SB[@]}" /usr/bin/python3 -B -m unittest "$mod" -v > "$R/$mod.log" 2>&1; then
    grep -E '^Ran |^OK' "$R/$mod.log" || true
  else
    failed=1; tail -60 "$R/$mod.log"
  fi
done
[[ "$failed" == 0 ]] || fail 'Tests incomplets/en echec. Ne pas deployer.'
git diff --check
[[ -z "$(git status --porcelain)" ]] || fail 'Tests ont modifie le clone.'
echo 'CANDIDAT CONSOLIDE, TESTS CIBLES OK — AUCUN DEPLOIEMENT.'
echo 'RESTE : examiner tous les depots locaux, differences et services, qualification RTX, missions utiles, economie, reboot.'
echo 'Aucun service arrete/redemarre. Memoire active et protections intactes.'
touch "$R/RECEPTION-TECHNIQUE-OK"
