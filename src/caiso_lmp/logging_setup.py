"""Logging: console (captured in the SLURM .out file), a per-run log file, a rotating cumulative log, and
one JSON line per finished unit (logs/units.jsonl)."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import Config


class _Context(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.job = os.environ.get("SLURM_JOB_ID", "local")
        record.restart = os.environ.get("SLURM_RESTART_COUNT", "0")
        return True


FMT = "%(asctime)sZ %(levelname)-7s job=%(job)s r=%(restart)s %(name)s: %(message)s"


def setup_logging(cfg: Config, logs_dir: Path, run_name: str) -> Path:
    logs_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter(FMT, datefmt="%Y-%m-%dT%H:%M:%S")
    fmt.converter = time.gmtime
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(cfg.logging.level.upper())
    ctx = _Context()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_file = logs_dir / f"{run_name}_{stamp}_job{os.environ.get('SLURM_JOB_ID', 'local')}.log"
    handlers: list[logging.Handler] = [
        logging.StreamHandler(),
        logging.FileHandler(run_file),
        RotatingFileHandler(logs_dir / f"{run_name}.log", maxBytes=cfg.logging.rotate_max_mb * 1_000_000,
                            backupCount=cfg.logging.rotate_backups),
    ]
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(ctx)
        root.addHandler(h)
    for noisy in ("urllib3", "botocore", "boto3", "s3transfer"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return run_file


class UnitLog:
    """Append-only JSON lines describing each finished unit."""

    def __init__(self, path: Path):
        self.path = path

    def write(self, **fields) -> None:
        fields = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "job": os.environ.get("SLURM_JOB_ID", "local"), **fields}
        with self.path.open("a") as fh:
            fh.write(json.dumps(fields, default=str) + "\n")
