#!/bin/bash
# =============================================================================
# One-time environment setup on the cluster.
# Login nodes kill heavy processes, so run this inside a short interactive job, e.g.:
#     salloc -p default_partition -c 2 --mem=4G -t 00:30:00
#     bash scripts/setup_cluster.sh
#
# Preferred: uv (installs Python 3.12 itself, in your home directory). If uv is missing it is installed
# from astral.sh unless NO_UV_INSTALL=1. Fallback: a plain venv from an existing Python >= 3.12
# (set PYTHON=/path/to/python3.12; default tries Unicorn's shared Anaconda).
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p logs/slurm
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.uv-cache}"   # keep the package cache next to the project

UV=""
if command -v uv >/dev/null 2>&1; then UV=$(command -v uv)
elif [ -x "$HOME/.local/bin/uv" ]; then UV="$HOME/.local/bin/uv"
elif [ "${NO_UV_INSTALL:-0}" != "1" ]; then
    echo "uv not found: installing it into ~/.local/bin (set NO_UV_INSTALL=1 to skip)"
    if curl -LsSf https://astral.sh/uv/install.sh | sh; then UV="$HOME/.local/bin/uv"; fi
fi

if [ -n "$UV" ]; then
    echo "Using uv at $UV"
    "$UV" sync --python 3.12 --extra aws
else
    PY="${PYTHON:-/share/apps/software/anaconda3/bin/python3}"
    echo "uv unavailable: creating a venv with $PY"
    "$PY" -c 'import sys; assert sys.version_info >= (3, 12), f"need Python >= 3.12, found {sys.version}"'
    "$PY" -m venv .venv
    .venv/bin/python -m pip install --upgrade pip
    .venv/bin/python -m pip install -e ".[aws]" pytest
fi

echo "--- offline tests ---"
.venv/bin/python -m pytest -q
echo
echo "Setup done. Next steps:"
echo "  1. sbatch slurm/check_env.sbatch           # can compute nodes reach CAISO / S3?"
echo "  2. aws configure                            # AWS credentials for the S3 archive (if lmp_source = \"s3\")"
echo "  3. bash slurm/submit_collect.sh             # start daily collection (08:00-18:00 ET)"
