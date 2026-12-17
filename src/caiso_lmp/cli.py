"""Command-line interface.

    caiso-lmp [--config config/config.toml] <command>

Commands:
    init                create folders and seed the work manifest
    collect             download + parse + validate until done, out of window, or stopped (exit 3 = more work)
    build-nodes         build the node mapping files from collected data
    build-wide          build yearly wide files (--year Y, or all configured years)
    build               build-nodes, then build-wide for all years
    status              unit counts and recent failures
    next-start          print the next run-window start for `sbatch --begin` (cluster-local time)
    check-connectivity  test OASIS, the S3 listing endpoint, the price map and AWS credentials
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "config.toml"


def _limit_threads(max_threads: int) -> int:
    """Size thread pools from the SLURM allocation BEFORE polars/pyarrow/numpy are imported."""
    n = max_threads
    if n <= 0:
        slurm = os.environ.get("SLURM_CPUS_PER_TASK", "")
        n = int(slurm) if slurm.isdigit() else len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") \
            else (os.cpu_count() or 1)
    n = max(1, n)
    for var in ("POLARS_MAX_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                "ARROW_NUM_THREADS"):
        os.environ.setdefault(var, str(n))
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="caiso-lmp", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=os.environ.get("CAISO_LMP_CONFIG", str(DEFAULT_CONFIG)))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("collect")
    sub.add_parser("build-nodes")
    bw = sub.add_parser("build-wide")
    bw.add_argument("--year", type=int, action="append", help="year to build (repeatable); default: all")
    sub.add_parser("build")
    sub.add_parser("status")
    sub.add_parser("next-start")
    sub.add_parser("check-connectivity")
    args = ap.parse_args(argv)

    from .config import load_config  # light import (pydantic only)

    cfg = load_config(args.config)
    threads = _limit_threads(cfg.resources.max_threads)

    if args.cmd == "next-start":
        from datetime import datetime

        from .window import next_window_start

        nxt = next_window_start(datetime.now().astimezone(), cfg.window)
        # sbatch --begin is read in the cluster's local time zone.
        print(nxt.astimezone().strftime("%Y-%m-%dT%H:%M:%S"))
        return 0

    import logging

    from .logging_setup import setup_logging
    from .storage import Layout

    layout = Layout(cfg.data_dir)
    layout.ensure()
    run_file = setup_logging(cfg, layout.logs_dir, "collector" if args.cmd == "collect" else args.cmd)
    log = logging.getLogger("caiso_lmp")
    log.info("caiso-lmp %s | config=%s | data_dir=%s | threads=%d | log=%s", args.cmd, args.config,
             cfg.data_dir, threads, run_file)

    if args.cmd == "init":
        from .collect import build_seed
        from .manifest import Manifest

        m = Manifest(layout.manifest)
        log.info("Seeded %d new units", m.seed(build_seed(cfg)))
        m.close()
        return 0

    if args.cmd == "collect":
        from .collect import Collector
        from .window import StopController

        stop = StopController(cfg)
        stop.install_signal_handlers()
        if stop.should_stop():
            log.info("Not starting: %s", stop.reason)
            return 3
        return Collector(cfg, stop).run()

    if args.cmd in ("build-nodes", "build"):
        from .nodes import build_node_registry

        build_node_registry(cfg, layout)
        if args.cmd == "build-nodes":
            return 0

    if args.cmd in ("build-wide", "build"):
        from .build_wide import build_year

        years = getattr(args, "year", None) or list(range(cfg.project.start_year, cfg.project.end_year + 1))
        for y in years:
            build_year(cfg, y, layout)
        return 0

    if args.cmd == "status":
        from .manifest import Manifest

        m = Manifest(layout.manifest)
        for kind, counts in m.counts().items():
            print(f"{kind:9s} {counts}")
        fails = m.failures()
        if fails:
            print("\nFailures (kind, key, status, attempts, last error):")
            for f in fails:
                print("  ", *f)
        m.close()
        return 0

    if args.cmd == "check-connectivity":
        from .connectivity import check_all

        return check_all(cfg)

    return 2


if __name__ == "__main__":
    sys.exit(main())
