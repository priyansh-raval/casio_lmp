#!/usr/bin/env python
"""Local sample WITHOUT AWS: pulls a few real days for 10 nodes from CAISO OASIS and writes a sample CSV.

    uv run python scripts/sample_oasis.py                  # default days (incl. both DST days of 2025)
    uv run python scripts/sample_oasis.py --days 2025-07-15 2025-07-16

Makes ~30 requests to CAISO (one every 5 s), so it takes about 3 minutes. Output goes to sample_output/oasis/.
Days must be within OASIS's retention window (roughly the last 39 months).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DAYS = ["2025-03-09", "2025-07-15", "2025-11-02", "2025-12-31"]  # 23h, 24h, 25h, 24h


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config" / "config.toml"))
    ap.add_argument("--days", nargs="+", default=DEFAULT_DAYS)
    ap.add_argument("--out", default=str(ROOT / "sample_output" / "oasis"))
    ap.add_argument("--keep", action="store_true", help="keep previous sample output instead of starting clean")
    args = ap.parse_args()

    from caiso_lmp.config import load_config
    from caiso_lmp.logging_setup import setup_logging
    from caiso_lmp.sample import sample_oasis

    out = Path(args.out)
    if out.exists() and not args.keep:
        shutil.rmtree(out)
    cfg = load_config(args.config)
    cfg.project.data_dir = str(out)
    cfg.window.enabled = False
    setup_logging(cfg, out / "logs", "sample_oasis")
    days = sorted(date.fromisoformat(d) for d in args.days)
    csv_path = sample_oasis(cfg, days)
    print(f"\nSample wide CSV : {csv_path}")
    print(f"Node mapping CSV: {out / 'output' / 'nodes' / 'nodes.csv'}")
    print(f"Logs            : {out / 'logs'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
