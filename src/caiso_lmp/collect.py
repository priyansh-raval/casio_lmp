"""The collector: seeds every unit of work, then processes pending units until done, out of window or stopped.

Exit codes: 0 = everything in the configured years is in a final state; 3 = work remains (resubmit).
"""

from __future__ import annotations

import gc
import logging
import time
from datetime import date

import polars as pl

from . import manifest as mf
from .config import Config
from .logging_setup import UnitLog
from .oasis import (ATLAS_REPORTS, NoDataError, OasisClient, RequestError, atlas_params, prc_lmp_all_nodes_params,
                    sld_fcst_params, stamp)
from .parse import ParseError, parse_atlas_zip, parse_load_zip, parse_lmp_zip
from .pricemap import fetch_pricemap, parse_pricemap
from .storage import Layout, atomic_write_bytes, commit_tmp, remove_stale_temp_files, tmp_path_for
from .timeutil import month_periods, year_days
from .validate import ValidationError, validate_load_period, validate_lmp_day
from .window import StopController

log = logging.getLogger(__name__)

EXIT_DONE, EXIT_MORE = 0, 3
LOAD_MARKETS = ("ACTUAL", "DAM")
LISTING_RETRY_S = 300.0  # minimum seconds between retries of an unavailable archive listing


class ListingUnavailable(Exception):
    """The archive listing for a day's year can't be loaded right now: defer the day, don't count an attempt."""


def write_polars_atomic(df: pl.DataFrame, final, compression: str = "zstd") -> None:
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = tmp_path_for(final)
    df.write_parquet(tmp, compression=compression, statistics=True)
    commit_tmp(tmp, final)


def build_seed(cfg: Config) -> list[tuple[str, str, str, str]]:
    y0, y1 = cfg.project.start_year, cfg.project.end_year
    rng0, rng1 = date(y0, 1, 1).isoformat(), date(y1, 12, 31).isoformat()
    units: list[tuple[str, str, str, str]] = [("pricemap", "snapshot", rng0, rng0)]
    for first, last in month_periods(y0, y1):
        ym = f"{first:%Y-%m}"
        for rep in ATLAS_REPORTS:
            units.append(("atlas", f"{rep}:{ym}", first.isoformat(), first.isoformat()))
        for mr in LOAD_MARKETS:
            units.append(("load", f"{mr}:{ym}", first.isoformat(), last.isoformat()))
    for y in range(y0, y1 + 1):
        units += [("lmp", d.isoformat(), d.isoformat(), d.isoformat()) for d in year_days(y)]
    return units


class Collector:
    def __init__(self, cfg: Config, stop: StopController):
        self.cfg = cfg
        self.stop = stop
        self.layout = Layout(cfg.data_dir)
        self.layout.ensure()
        self.m = mf.Manifest(self.layout.manifest)
        self.oasis = OasisClient(cfg.collection)
        self.units_log = UnitLog(self.layout.logs_dir / "units.jsonl")
        self._archive = None
        self.range = (date(cfg.project.start_year, 1, 1).isoformat(), date(cfg.project.end_year, 12, 31).isoformat())

    # ------------------------------------------------------------------------------------------
    def prepare(self) -> None:
        n_rec = self.m.recover()
        n_tmp = remove_stale_temp_files(self.layout.root)
        n_new = self.m.seed(build_seed(self.cfg))
        log.info("Manifest ready: %d new units, %d recovered from 'running', %d stale temp files removed",
                 n_new, n_rec, n_tmp)
        if self.cfg.collection.lmp_source == "s3":
            self._init_archive()

    def _init_archive(self) -> None:
        from .s3_bulk import BulkArchive

        # Loading never raises: years whose listing page is down use the cached copy, and years with no cached
        # copy are retried during the run (see _do_lmp). Their days are deferred, not failed.
        self._archive = arc = BulkArchive(self.cfg.aws, self.cfg.collection, self.layout.state_dir)
        listing = arc.load_listing(self.cfg.project.start_year, self.cfg.project.end_year)
        log.info("S3 archive listing: %d daily files in range%s", len(listing),
                 f"; listing unavailable for {sorted(arc.failed_years)} (will retry)" if arc.failed_years else "")
        # Detect files CAISO regenerated after we parsed them.
        for key, lm in self.m.completed_lmp_remote().items():
            f = listing.get(date.fromisoformat(key))
            if f and lm and f.last_modified != lm:
                log.warning("Archive file for %s was republished (%s -> %s); re-collecting", key, lm,
                            f.last_modified)
                self.m.reset_pending("lmp", key, "archive file republished")

    # ------------------------------------------------------------------------------------------
    def run(self) -> int:
        self.prepare()
        cc = self.cfg.collection
        failures_in_row, pause = 0, cc.circuit_breaker_pause_s
        failed_this_run: set[tuple[str, str]] = set()
        retry_passes = 0
        while not self.stop.should_stop():
            attempted = 0
            for kind in mf.KIND_ORDER:
                # Units that failed for network reasons get up to 3x max_unit_attempts (see _run_unit).
                for unit in self.m.todo(kind, cc.max_unit_attempts * 3, *self.range):
                    if (unit.kind, unit.key) in failed_this_run:
                        continue
                    if self.stop.should_stop():
                        break
                    attempted += 1
                    ok = self._run_unit(unit)
                    gc.collect()
                    if ok:
                        failures_in_row, pause = 0, cc.circuit_breaker_pause_s
                        continue
                    failed_this_run.add((unit.kind, unit.key))
                    failures_in_row += 1
                    if failures_in_row >= cc.circuit_breaker_failures:
                        log.warning("%d consecutive failures: pausing %.0f s (possible server outage)",
                                    failures_in_row, pause)
                        if self.stop.sleep(pause):
                            break
                        pause = min(pause * 2, cc.circuit_breaker_pause_max_s)
                        failures_in_row = 0
                if self.stop.should_stop():
                    break
            if self.stop.should_stop() or attempted:
                continue
            # Everything attemptable was tried. Give failed units a few more chances this run, spaced out.
            if failed_this_run and retry_passes < 3:
                retry_passes += 1
                log.info("Retry pass %d for %d failed units after %.0f s", retry_passes, len(failed_this_run), pause)
                if self.stop.sleep(pause):
                    break
                pause = min(pause * 2, cc.circuit_breaker_pause_max_s)
                failed_this_run.clear()
                continue
            break
        remaining = self.m.remaining(*self.range)
        self._summary(remaining)
        self.m.close()
        return EXIT_DONE if remaining == 0 else EXIT_MORE

    def _summary(self, remaining: int) -> None:
        for kind, by_status in self.m.counts().items():
            log.info("Status %-8s %s", kind, by_status)
        perm = [f for f in self.m.failures() if f[2] == mf.FAILED_PERMANENT]
        for kind, key, _, attempts, err in perm[:20]:
            log.error("Permanently failed: %s %s after %d attempts: %s", kind, key, attempts, err)
        log.info("Units not yet final: %d%s", remaining,
                 f" (stopped: {self.stop.reason})" if self.stop.reason else "")

    # ------------------------------------------------------------------------------------------
    def _run_unit(self, u: mf.Unit) -> bool:
        self.m.mark_running(u.kind, u.key)
        t0 = time.monotonic()
        try:
            result = getattr(self, f"_do_{u.kind}")(u)
        except ListingUnavailable as e:
            self.m.defer(u.kind, u.key, f"deferred: {e}")
            log.warning("%s %s deferred: %s", u.kind, u.key, e)
            self.units_log.write(kind=u.kind, key=u.key, status="deferred", error=str(e))
            return False  # counts toward the circuit breaker (pause), but not toward the unit's attempts
        except NoDataError as e:
            self.m.mark_done(u.kind, u.key, mf.NO_DATA, stats={"message": str(e)})
            log.warning("%s %s: no data (%s)", u.kind, u.key, e)
            self.units_log.write(kind=u.kind, key=u.key, status=mf.NO_DATA, error=str(e))
            return True
        except RequestError as e:
            status = self.m.mark_failed(u.kind, u.key, f"RequestError: {e}", self.cfg.collection.max_unit_attempts,
                                        permanent=True)
            log.error("%s %s: request error, not retrying: %s", u.kind, u.key, e)
            self.units_log.write(kind=u.kind, key=u.key, status=status, error=str(e))
            return False
        except (ValidationError, ParseError) as e:
            status = self.m.mark_failed(u.kind, u.key, f"{type(e).__name__}: {e}",
                                        self.cfg.collection.max_unit_attempts)
            log.error("%s %s: %s: %s", u.kind, u.key, type(e).__name__, e)
            self.units_log.write(kind=u.kind, key=u.key, status=status, error=str(e))
            return False
        except Exception as e:  # network exhausted retries, S3 errors, disk errors ...
            # Server/network trouble is usually temporary: allow 3x more attempts before giving up for good.
            status = self.m.mark_failed(u.kind, u.key, f"{type(e).__name__}: {e}",
                                        self.cfg.collection.max_unit_attempts * 3)
            log.error("%s %s failed (%s): %s", u.kind, u.key, status, e, exc_info=log.isEnabledFor(logging.DEBUG))
            self.units_log.write(kind=u.kind, key=u.key, status=status, error=f"{type(e).__name__}: {e}")
            return False
        secs = time.monotonic() - t0
        self.m.mark_done(u.kind, u.key, mf.COMPLETE, **result)
        log.info("%s %s complete in %.1fs (%s rows)", u.kind, u.key, secs, result.get("rows"))
        self.units_log.write(kind=u.kind, key=u.key, status=mf.COMPLETE, seconds=round(secs, 1), **result)
        return True

    # ---- unit handlers: return kwargs for Manifest.mark_done ----------------------------------------
    def _do_pricemap(self, u: mf.Unit) -> dict:
        data = fetch_pricemap(self.cfg.nodes.pricemap_url, self.cfg.collection.request_timeout_s)
        s = stamp()
        raw = self.layout.raw_pricemap(s)
        atomic_write_bytes(raw, data)
        df = parse_pricemap(data).with_columns(pl.lit(f"caiso_pricemap_{s}").alias("coord_source"))
        out = self.layout.root / "long" / "pricemap" / "pricemap.parquet"
        write_polars_atomic(df, out)
        return {"source": "caiso_pricemap", "rows": df.height, "out_path": str(out), "raw_path": str(raw)}

    def _do_atlas(self, u: mf.Unit) -> dict:
        report, ym = u.key.split(":")
        day = date.fromisoformat(u.period_start)
        data = self.oasis.fetch(atlas_params(report, day))
        raw = self.layout.raw_atlas(report, ym)
        if self.cfg.collection.keep_raw:
            atomic_write_bytes(raw, data)
        df = parse_atlas_zip(data, day)
        out = self.layout.long_atlas(report, ym)
        write_polars_atomic(df, out)
        return {"source": "oasis", "rows": df.height, "out_path": str(out),
                "raw_path": str(raw) if self.cfg.collection.keep_raw else None}

    def _do_load(self, u: mf.Unit) -> dict:
        mr, ym = u.key.split(":")
        first, last = date.fromisoformat(u.period_start), date.fromisoformat(u.period_end)
        data = self.oasis.fetch(sld_fcst_params(first, last, mr))
        raw = self.layout.raw_load(mr, ym)
        if self.cfg.collection.keep_raw:
            atomic_write_bytes(raw, data)
        df, pstats = parse_load_zip(data)
        vstats = validate_load_period(df, first, last, self.cfg.load.areas)
        if vstats["short_areas"]:
            log.warning("load %s: some areas have fewer hours than expected: %s", u.key, vstats["short_areas"])
        out = self.layout.long_load(mr, ym)
        write_polars_atomic(df, out)
        return {"source": "oasis", "rows": df.height, "out_path": str(out),
                "raw_path": str(raw) if self.cfg.collection.keep_raw else None, "stats": pstats | vstats}

    def _do_lmp(self, u: mf.Unit) -> dict:
        day = date.fromisoformat(u.key)
        meta: dict = {}
        src_path = None
        if self.cfg.collection.lmp_source == "s3":
            if self._archive is None:
                self._init_archive()
            if not self._archive.ensure_year(day.year, LISTING_RETRY_S):
                raise ListingUnavailable(f"archive listing for {day.year} unavailable: "
                                         f"{self._archive.failed_years.get(day.year, 'not loaded')}")
            f = self._archive.get(day)
            if f is not None:
                src_path = self.layout.raw_lmp(day, f.file_name)
                if not (src_path.exists() and src_path.stat().st_size == f.size):
                    self._archive.download(f, src_path)
                meta = {"source": "s3", "remote_key": f.key, "remote_size": f.size,
                        "remote_last_modified": f.last_modified}
            elif not self.cfg.collection.oasis_fallback:
                raise RequestError(f"{day} is not in the S3 archive and oasis_fallback is off")
            else:
                log.info("lmp %s: not in the S3 archive, falling back to OASIS", day)
        if src_path is None:
            data = self.oasis.fetch(prc_lmp_all_nodes_params(day))
            src_path = self.layout.raw_lmp(day, f"{day:%Y%m%d}_{day:%Y%m%d}_DAM_LMP_GRP_N_N_v12_csv.zip")
            atomic_write_bytes(src_path, data)
            del data
            meta = {"source": "oasis"}

        df, pstats = parse_lmp_zip(src_path)
        vstats = validate_lmp_day(df, day, pstats["components_present"])
        if vstats.get("partial_nodes"):
            log.info("lmp %s: %d nodes have fewer than %d hours", day, vstats["partial_nodes"], vstats["hours"])
        out = self.layout.long_lmp(day)
        write_polars_atomic(df, out)
        rows = df.height
        del df
        if not self.cfg.collection.keep_raw:
            src_path.unlink(missing_ok=True)
        return {**meta, "rows": rows, "out_path": str(out),
                "raw_path": str(src_path) if self.cfg.collection.keep_raw else None, "stats": pstats | vstats}
