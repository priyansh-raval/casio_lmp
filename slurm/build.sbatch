#!/bin/bash
# =============================================================================
# Build the node mapping files and the yearly wide files from collected data.
# No CAISO traffic, so it has no time window. Run after collection finishes (or to check progress):
#   sbatch slurm/build.sbatch                 # all configured years
#   sbatch slurm/build.sbatch 2016 2017       # specific years
# Memory: ~0.5 GB per year per 5,000 nodes x 3 fields (float32), plus one month of long data.
# =============================================================================
#SBATCH --job-name=caiso-lmp-build
#SBATCH --partition=default_partition      # UNCONFIRMED
##SBATCH --account=YOUR_ACCOUNT
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=12:00:00                    # UNCONFIRMED max walltime
#SBATCH --requeue
#SBATCH --open-mode=append
#SBATCH --output=logs/slurm/%x_%j.out

set -euo pipefail
cd "${SLURM_SUBMIT_DIR:?submit from the repository root}"
CONFIG="${CAISO_LMP_CONFIG:-config/config.toml}"
export OMP_NUM_THREADS="${SLURM_CPUS_PER_TASK:-1}" POLARS_MAX_THREADS="${SLURM_CPUS_PER_TASK:-1}"
# shellcheck disable=SC1091
source .venv/bin/activate

python -m caiso_lmp.cli --config "$CONFIG" build-nodes
if [ "$#" -gt 0 ]; then
    YEARS=()
    for y in "$@"; do YEARS+=(--year "$y"); done
    python -m caiso_lmp.cli --config "$CONFIG" build-wide "${YEARS[@]}"
else
    python -m caiso_lmp.cli --config "$CONFIG" build-wide
fi
