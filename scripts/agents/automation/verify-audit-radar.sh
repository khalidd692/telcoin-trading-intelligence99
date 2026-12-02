#!/usr/bin/env bash
# Run from the isolated Codex branch. All mutable test state goes under /tmp.
set -euo pipefail

mode=${1:-full}
case "$mode" in
    full|--candidate-only|--targeted) ;;
    *) printf 'Usage : bash %s [--candidate-only | --targeted]\n' "$0" >&2; exit 2 ;;
esac
root=$(git rev-parse --show-toplevel)
lab=$(mktemp -d /tmp/tel99-reception.XXXXXXXX)
mkdir -m 700 "$lab"/{home,tmp}
umask 077
printf 'Dossier de preuves %s\n' "$lab"

base_ref=${TEL99_RECEPTION_BASE:-ac9d3772bfbaf8a9535a1a180364713555654617}
names=(candidate)
if [ "$mode" = full ]; then names=(baseline candidate); fi
for name in "${names[@]}"; do
    git clone --quiet --shared --no-checkout -- "$root" "$lab/$name"
    git -C "$lab/$name" remote remove origin
done
if [ "$mode" = full ]; then git -C "$lab/baseline" checkout --quiet --detach "$base_ref"; fi
git -C "$lab/candidate" checkout --quiet --detach "$(git -C "$root" rev-parse HEAD)"
while IFS= read -r -d '' path; do
    if [ ! -f "$root/$path" ] || [ -L "$root/$path" ]; then
        printf 'État de travail non exportable : %s\n' "$path" >&2
        exit 2
    fi
    mkdir -p "$lab/candidate/$(dirname "$path")"
    cp -p -- "$root/$path" "$lab/candidate/$path"
done < <(
    git -C "$root" diff --name-only --no-renames -z HEAD -- scripts/agents/automation tests docs/agents
    git -C "$root" ls-files --others --exclude-standard -z -- scripts/agents/automation tests docs/agents
)

# The full test suite is run with a fresh HOME, a fresh state, and
# no cloud/model credentials. Test servers bind loopback only.
run_env() {
    local state=$1
    shift
    env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$lab/home" TMPDIR="$lab/tmp" \
        TEL99_COORDINATION_STATE="$lab/$state" TEL99_LIVE_PROBES=0 \
        TEL99_NO_DESKTOP_NOTIFY=1 PYTHONUTF8=1 "$@"
}
candidate_run() { (cd "$lab/candidate" && run_env candidate-state "$@"); }
isolated_run() {
    local state=$1
    shift
    run_env "$state" bwrap --unshare-net --unshare-ipc --ro-bind / / \
        --dev /dev --tmpfs /dev/shm --proc /proc --bind "$lab" "$lab" \
        --chdir "$PWD" -- nice -n 10 "$@"
}
candidate_isolated() { (cd "$lab/candidate" && isolated_run candidate-state "$@"); }

candidate_run python3 -B -c '
from scripts.agents.automation.autonomous_project_runner import check_bwrap_sandbox_ready
ready, reason = check_bwrap_sandbox_ready()
print(f"Bubblewrap : {reason}")
raise SystemExit(0 if ready else 1)
' | tee "$lab/bwrap-preflight.log"
candidate_run python3 -B -m unittest tests.test_bwrap_security_equivalence -v > "$lab/bwrap-security.log" 2>&1
candidate_run python3 -B - <<'PY' | tee "$lab/products.log"
from pathlib import Path
from scripts.agents.automation.autonomous_project_runner import run_python_in_bwrap_sandbox
cases = (("duplicate-finder", "tests"), ("invoice-quote", "."), ("csv-analyzer", "."))
for name, tests in cases:
    result = run_python_in_bwrap_sandbox(
        Path("docs/agents/verification") / name, ["-m", "unittest", "discover", "-s", tests, "-v"]
    )
    print(name, result["stderr"], flush=True)
    if result.get("sandbox_used") is not True or result.get("returncode") != 0 or "Ran 0 tests" in result["stderr"]:
        raise SystemExit(f"Échec du contrôle Bubblewrap : {name}")
PY

candidate_isolated python3 -B -m unittest \
    tests.test_night_session_regressions -v > "$lab/deadline.log" 2>&1

if [ "$mode" = --targeted ]; then
    candidate_isolated python3 -B -m unittest \
        tests.test_night_session_regressions tests.test_technology_watch \
        tests.test_continuous_learning_worker tests.test_command_center tests.test_dialogue_coverage \
        tests.test_provider_router tests.test_linux_championship_routing -q > "$lab/targeted.log" 2>&1
    tail -5 "$lab/targeted.log"
    exit 0
fi
base_rc=0
candidate_rc=0
if [ "$mode" = full ]; then
    (cd "$lab/baseline" && isolated_run baseline-state python3 -B -m unittest discover -s tests -q) > "$lab/baseline.log" 2>&1 || base_rc=$?
fi
candidate_isolated python3 -B -m unittest discover -s tests -q > "$lab/candidate.log" 2>&1 || candidate_rc=$?
if [ "$mode" = full ]; then printf 'Base %s\n' "$base_rc"; fi
printf 'Candidat %s\n' "$candidate_rc"
for log in "${names[@]}"; do
    printf '\n%s\n' "$log"
    rg '^(ERROR:|FAIL: test_|Ran |FAILED \(|OK)' "$lab/$log.log" || true
done
exit "$candidate_rc"
