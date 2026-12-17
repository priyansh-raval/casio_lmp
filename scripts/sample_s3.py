#!/usr/bin/env python
"""Local sample WITH AWS: downloads full all-node days from CAISO's requester-pays S3 archive and builds a sample
wide CSV with the default node scope (CAISO balancing-area nodes + hubs + DLAPs).

Prerequisites:
    1. An AWS account with credentials configured (`aws configure`, or AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY).
       Transfer charges for the downloaded files (~6-15 MB per day) are billed to your account.
    2. uv sync --extra aws

    uv run python scripts/sample_s3.py                     # default: 2016-01-01 and the 2016 fall-back day
    uv run python scripts/sample_s3.py --days 2020-06-01

This also answers two open questions: whether old (2016) archive files have the same columns/components, and
how many nodes the default CAISO scope selects. Output goes to sample_output/s3/.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DAYS = ["2016-01-01", "2016-11-06"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config" / "config.toml"))
    ap.add_argument("--days", nargs="+", default=DEFAULT_DAYS)
    ap.add_argument("--out", default=str(ROOT / "sample_output" / "s3"))
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    from caiso_lmp.config import load_config
    from caiso_lmp.logging_setup import setup_logging
    from caiso_lmp.sample import sample_s3

    out = Path(args.out)
    if out.exists() and not args.keep:
        shutil.rmtree(out)
    cfg = load_config(args.config)
    cfg.project.data_dir = str(out)
    cfg.window.enabled = False
    setup_logging(cfg, out / "logs", "sample_s3")
    days = sorted(date.fromisoformat(d) for d in args.days)
    csv_path = sample_s3(cfg, days)
    print(f"\nSample wide CSV : {csv_path}")
    print(f"Node mapping CSV: {out / 'output' / 'nodes' / 'nodes.csv'}")
    print(f"Node scope      : {out / 'output' / 'reports' / 'node_scope.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
