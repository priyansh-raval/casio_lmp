#!/bin/bash
# =============================================================================
# Daily collector job. Runs inside the configured window (default 08:00-18:00 America/New_York),
# stops cleanly before the window ends or when SLURM signals, and resubmits itself for the next
# window while work remains. Submit the first time with:  bash slurm/submit_collect.sh
#
# Cluster-specific values below are UNCONFIRMED for Cornell's Unicorn (G2) cluster; check them with
#   scontrol show partition <name>    and    sacctmgr show assoc user=$USER
# =============================================================================
#SBATCH --job-name=caiso-lmp-collect
#SBATCH --partition=default_partition      # UNCONFIRMED: low-priority, preemptible partition on Unicorn
##SBATCH --account=YOUR_ACCOUNT            # uncomment if your cluster requires an account
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G                           # one all-node day peaks at ~2 GB while parsing
#SBATCH --time=09:50:00                    # one 10-hour window; Python stops ~10 min before the window ends
#SBATCH --signal=B:USR1@300                # warn the batch shell 5 min before the time limit
#SBATCH --requeue                          # requeue if preempted
#SBATCH --open-mode=append
#SBATCH --dependency=singleton             # never two collectors at once (same job name + user)
#SBATCH --output=logs/slurm/%x_%j.out
##SBATCH --mail-type=FAIL
##SBATCH --mail-user=YOUR_NETID@cornell.edu

set -uo pipefail
cd "${SLURM_SUBMIT_DIR:?submit from the repository root}"
CONFIG="${CAISO_LMP_CONFIG:-config/config.toml}"

# Thread pools sized to the allocation (also enforced inside the program).
export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-1}" POLARS_MAX_THREADS="${SLURM_CPUS_PER_TASK:-1}"
# shellcheck disable=SC1091
source .venv/bin/activate

echo "[$(date -Is)] job ${SLURM_JOB_ID} (restart ${SLURM_RESTART_COUNT:-0}) on $(hostname)"

# Run Python in the background so this shell can forward signals (bash defers traps while a
# foreground child runs) and can resubmit afterwards (which `exec` would prevent).
python -m caiso_lmp.cli --config "$CONFIG" collect &
PID=$!
# USR1 = time limit approaching (our --signal): stop, then resubmit for the next window.
# TERM without a prior USR1 = preemption (SLURM requeues this same job) or scancel: stop, do NOT resubmit.
GOT_USR1=0; GOT_TERM=0
trap 'GOT_USR1=1; echo "[$(date -Is)] USR1: asking collector to stop"; kill -USR1 "$PID" 2>/dev/null' USR1
trap 'GOT_TERM=1; echo "[$(date -Is)] TERM: asking collector to stop"; kill -TERM "$PID" 2>/dev/null' TERM
wait "$PID"; RC=$?
while kill -0 "$PID" 2>/dev/null; do wait "$PID"; RC=$?; done   # wait again if a trap interrupted wait
echo "[$(date -Is)] collector exited with code $RC"

if [ "$GOT_TERM" -eq 1 ] && [ "$GOT_USR1" -eq 0 ]; then
    echo "[$(date -Is)] terminated (preempted or cancelled): not resubmitting; a preempted job is requeued by SLURM"
    exit "$RC"
fi
if [ "$RC" -eq 3 ]; then
    NEXT=$(python -m caiso_lmp.cli --config "$CONFIG" next-start)
    echo "[$(date -Is)] work remains: resubmitting for $NEXT"
    sbatch --begin="$NEXT" slurm/collect.sbatch
    exit 0
elif [ "$RC" -eq 0 ]; then
    echo "[$(date -Is)] collection complete. Next: sbatch slurm/build.sbatch"
fi
exit "$RC"
