#!/bin/bash
# First submission of the daily collector: starts at the next window opening (or now, if inside the window).
# Run from the repository root:  bash slurm/submit_collect.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p logs/slurm
# shellcheck disable=SC1091
source .venv/bin/activate
NEXT=$(python -m caiso_lmp.cli --config "${CAISO_LMP_CONFIG:-config/config.toml}" next-start)
echo "Submitting collector to begin at $NEXT (cluster local time)"
sbatch --begin="$NEXT" slurm/collect.sbatch
