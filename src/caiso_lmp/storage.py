"""Directory layout and crash-safe (atomic) file writes."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TMP_MARK = ".tmp-"


@dataclass(frozen=True)
class Layout:
    root: Path

    # ---- raw downloads -------------------------------------------------------
    def raw_lmp(self, day: date, filename: str) -> Path:
        return self.root / "raw" / "lmp" / f"{day:%Y}" / f"{day:%m}" / filename

    def raw_load(self, market_run_id: str, period: str) -> Path:
        return self.root / "raw" / "load" / market_run_id / f"SLD_FCST_{market_run_id}_{period}.zip"

    def raw_atlas(self, report: str, period: str) -> Path:
        return self.root / "raw" / "atlas" / report / f"{report}_{period}.zip"

    def raw_pricemap(self, stamp: str) -> Path:
        return self.root / "raw" / "pricemap" / f"pricemap_{stamp}.json"

    # ---- long-format (source of truth) ----------------------------------------
    def long_lmp(self, day: date) -> Path:
        return self.root / "long" / "lmp" / f"year={day:%Y}" / f"month={day:%m}" / f"{day:%Y-%m-%d}.parquet"

    @property
    def long_lmp_dir(self) -> Path:
        return self.root / "long" / "lmp"

    def long_load(self, market_run_id: str, period: str) -> Path:
        return self.root / "long" / "load" / market_run_id / f"{period}.parquet"

    @property
    def long_load_dir(self) -> Path:
        return self.root / "long" / "load"

    def long_atlas(self, report: str, period: str) -> Path:
        return self.root / "long" / "atlas" / report / f"{period}.parquet"

    def long_atlas_dir(self, report: str) -> Path:
        return self.root / "long" / "atlas" / report

    # ---- outputs ---------------------------------------------------------------
    @property
    def nodes_dir(self) -> Path:
        return self.root / "output" / "nodes"

    @property
    def wide_dir(self) -> Path:
        return self.root / "output" / "wide"

    @property
    def reports_dir(self) -> Path:
        return self.root / "output" / "reports"

    # ---- state & logs ------------------------------------------------------------
    @property
    def state_dir(self) -> Path:
        return self.root / "state"

    @property
    def manifest(self) -> Path:
        return self.state_dir / "manifest.sqlite"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    def ensure(self) -> None:
        for p in (self.root / "raw", self.root / "long", self.nodes_dir, self.wide_dir,
                  self.reports_dir, self.state_dir, self.logs_dir):
            p.mkdir(parents=True, exist_ok=True)


def tmp_path_for(final: Path) -> Path:
    return final.with_name(f"{final.name}{TMP_MARK}{os.getpid()}")


def _fsync_dir(d: Path) -> None:
    try:
        fd = os.open(d, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def commit_tmp(tmp: Path, final: Path) -> None:
    """fsync a finished temp file and atomically move it into place."""
    with open(tmp, "rb+") as fh:
        os.fsync(fh.fileno())
    os.replace(tmp, final)
    _fsync_dir(final.parent)


def atomic_write_bytes(final: Path, data: bytes) -> None:
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = tmp_path_for(final)
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, final)
    _fsync_dir(final.parent)


def write_parquet_atomic(table, final: Path, **kwargs) -> None:
    """Write a pyarrow Table to Parquet via temp file + rename."""
    import pyarrow.parquet as pq

    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = tmp_path_for(final)
    pq.write_table(table, tmp, **kwargs)
    commit_tmp(tmp, final)


def remove_stale_temp_files(root: Path) -> int:
    """Delete leftovers of interrupted atomic writes (only files carrying our temp marker)."""
    n = 0
    if not root.exists():
        return 0
    for p in root.rglob(f"*{TMP_MARK}*"):
        if p.is_file():
            p.unlink(missing_ok=True)
            n += 1
    return n
