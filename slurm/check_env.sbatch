#!/bin/bash
# =============================================================================
# 5-minute check, ON A COMPUTE NODE, that the job can reach CAISO OASIS, the S3 archive listing,
# the CAISO price map and (if configured) AWS S3. Run this before the first collection:
#   sbatch slurm/check_env.sbatch   then read logs/slurm/caiso-lmp-check_<jobid>.out
# If OASIS/S3 fail here but work on the login node, compute nodes have no internet access:
# ask TBE IT (it.coecis.cornell.edu) about outbound access or a proxy before collecting.
# =============================================================================
#SBATCH --job-name=caiso-lmp-check
#SBATCH --partition=default_partition      # UNCONFIRMED
##SBATCH --account=YOUR_ACCOUNT
#SBATCH --cpus-per-task=1
#SBATCH --mem=1G
#SBATCH --time=00:10:00
#SBATCH --output=logs/slurm/%x_%j.out

set -uo pipefail
cd "${SLURM_SUBMIT_DIR:?submit from the repository root}"
echo "host: $(hostname)   date: $(date -Is)   TZ: $(date +%Z)"
echo "SLURM: cpus=${SLURM_CPUS_PER_TASK:-?} mem_per_node=${SLURM_MEM_PER_NODE:-?}MB partition=${SLURM_JOB_PARTITION:-?}"
echo "--- raw network test (any HTTP status means the host is reachable) ---"
curl -sS -o /dev/null -w "oasis.caiso.com: HTTP %{http_code}\n" --max-time 30 https://oasis.caiso.com/ || echo "oasis.caiso.com: UNREACHABLE"
curl -sS -o /dev/null -w "s3 us-west-1: HTTP %{http_code}\n" --max-time 30 https://s3.us-west-1.amazonaws.com/ || echo "s3 us-west-1: UNREACHABLE"
echo "--- program check ---"
# shellcheck disable=SC1091
source .venv/bin/activate && python --version && python -m caiso_lmp.cli check-connectivity
