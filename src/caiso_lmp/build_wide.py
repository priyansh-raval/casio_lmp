"""Build the hourly wide time series: one row per UTC hour, columns `<node>__<field>` for every in-scope node.

Memory stays bounded: the year's values are held in preallocated float arrays (hours x nodes per field) and
filled one month of long data at a time; the long data itself is never concatenated across months.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pyarrow as pa

from .config import Config
from .storage import Layout, atomic_write_bytes, commit_tmp, tmp_path_for
from .timeutil import caiso_hour_label, hour_starts_utc, utc_hour_id, year_days

log = logging.getLogger(__name__)

REFERENCE_COLS = ["id", "interval_start_utc", "interval_end_utc", "interval_start_local", "opr_date",
                  "opr_hour", "hour_index"]
LOAD_MARKET = {"load_actual": "ACTUAL", "load_da_forecast": "DAM"}
SEP = "__"
_ONE_HOUR = timedelta(hours=1)


def _hours(days: list[date]) -> tuple[list[datetime], np.ndarray]:
    hrs = [h for d in days for h in hour_starts_utc(d)]
    us = np.array([int(h.timestamp() * 1_000_000) for h in hrs], dtype=np.int64)
    if np.any(np.diff(us) <= 0):
        raise ValueError("operating days must be sorted and unique")
    return hrs, us


def _reference_table(hrs: list[datetime]) -> dict[str, pa.Array]:
    labels = [caiso_hour_label(h) for h in hrs]
    idx, prev = [], None
    for d, _ in labels:
        idx.append(1 if d != prev else idx[-1] + 1)
        prev = d
    ts = pa.timestamp("us", tz="UTC")
    return {
        "id": pa.array([utc_hour_id(h) for h in hrs], pa.int64()),
        "interval_start_utc": pa.array(hrs, ts),
        "interval_end_utc": pa.array([h + _ONE_HOUR for h in hrs], ts),
        "interval_start_local": pa.array(hrs, ts).cast(pa.timestamp("us", tz="America/Los_Angeles")),
        "opr_date": pa.array([d for d, _ in labels], pa.date32()),
        "opr_hour": pa.array([he for _, he in labels], pa.int8()),
        "hour_index": pa.array(idx, pa.int8()),
    }



def _month_groups(days: list[date]) -> dict[tuple[int, int], list[date]]:
    g: dict[tuple[int, int], list[date]] = defaultdict(list)
    for d in days:
        g[(d.year, d.month)].append(d)
    return g


def _load_area_values(cfg: Config, layout: Layout, days: list[date], hours_us: np.ndarray,
                      areas: list[str]) -> dict[str, np.ndarray]:
    """market_run_id -> (hours x areas) float64 array of TAC-area load (NaN where missing)."""
    out = {}
    a_idx = {a: i for i, a in enumerate(areas)}
    months = sorted({(d.year, d.month) for d in days})
    for mr in ("ACTUAL", "DAM"):
        arr = np.full((len(hours_us), len(areas)), np.nan)
        files = [layout.long_load(mr, f"{y:04d}-{m:02d}") for y, m in months]
        files = [f for f in files if f.exists()]
        if files:
            df = (pl.read_parquet(files, columns=["interval_start_utc", "tac_area", "mw"])
                  .filter(pl.col("tac_area").is_in(areas)))
            t = df["interval_start_utc"].dt.epoch("us").to_numpy()
            r = np.searchsorted(hours_us, t)
            ok = (r < len(hours_us)) & (hours_us[np.minimum(r, len(hours_us) - 1)] == t)
            c = np.array([a_idx[a] for a in df["tac_area"].to_list()], dtype=np.int64)
            arr[r[ok], c[ok]] = df["mw"].to_numpy()[ok]
        missing = [f"{y:04d}-{m:02d}" for (y, m) in months if not layout.long_load(mr, f"{y:04d}-{m:02d}").exists()]
        if missing:
            log.warning("Load %s missing for months %s: node load columns will be empty there", mr, missing)
        out[mr] = arr
    return out


def _area_sum_check(area_vals: dict[str, np.ndarray], areas: list[str]) -> dict:
    parts = [areas.index(a) for a in ("PGE-TAC", "SCE-TAC", "SDGE-TAC", "VEA-TAC", "MWD-TAC") if a in areas]
    if "CA ISO-TAC" not in areas or not parts:
        return {}
    tot = areas.index("CA ISO-TAC")
    res = {}
    for mr, arr in area_vals.items():
        s = np.nansum(arr[:, parts], axis=1)
        rel = np.abs(s - arr[:, tot]) / np.where(arr[:, tot] > 0, arr[:, tot], np.nan)
        res[mr] = {"median_rel_gap": float(np.nanmedian(rel)) if np.isfinite(rel).any() else None,
                   "max_rel_gap": float(np.nanmax(rel)) if np.isfinite(rel).any() else None}
    return res


def build_wide(cfg: Config, days: list[date], out_stem: Path, layout: Layout | None = None,
               nodes: pl.DataFrame | None = None, formats: list[str] | None = None) -> dict:
    """Build one wide file covering `days` (sorted operating days). Returns a summary dict."""
    layout = layout or Layout(cfg.data_dir)
    formats = formats or cfg.output.formats
    if nodes is None:
        nodes = pl.read_parquet(layout.nodes_dir / "nodes.parquet")
    nodes = nodes.filter(pl.col("in_wide")).sort("wide_order")
    node_ids = nodes["node_id"].to_list()
    n_nodes = len(node_ids)
    if n_nodes == 0:
        raise ValueError("no nodes are in scope; build the node registry first")
    price_fields, load_fields = cfg.output.price_fields, cfg.output.load_fields
    dtype = np.float32 if cfg.output.float_dtype == "float32" else np.float64

    hrs, hours_us = _hours(days)
    n_h = len(hrs)
    arrays = {f: np.full((n_h, n_nodes), np.nan, dtype=dtype, order="F") for f in (*price_fields, *load_fields)}
    node_index = pl.DataFrame({"node": node_ids, "_c": np.arange(n_nodes, dtype=np.int64)})

    # ---- prices, one month of long data at a time ----------------------------------------------------
    missing_days = []
    for (y, m), mdays in sorted(_month_groups(days).items()):
        files = []
        for d in mdays:
            p = layout.long_lmp(d)
            if p.exists():
                files.append(p)
            else:
                missing_days.append(d)
        if not files:
            continue
        df = (pl.read_parquet(files, columns=["interval_start_utc", "node", *price_fields])
              .join(node_index, on="node", how="inner"))
        t = df["interval_start_utc"].dt.epoch("us").to_numpy()
        r = np.searchsorted(hours_us, t)
        if np.any(r >= n_h) or np.any(hours_us[np.minimum(r, n_h - 1)] != t):
            raise ValueError(f"{y}-{m:02d}: long data has hours outside the expected hourly index")
        c = df["_c"].to_numpy()
        for f in price_fields:
            arrays[f][r, c] = df[f].to_numpy().astype(dtype, copy=False)
        del df, t, r, c
    if missing_days:
        log.warning("%d operating days have no long LMP data yet (left empty): %s%s", len(missing_days),
                    [str(d) for d in missing_days[:10]], " ..." if len(missing_days) > 10 else "")

    # ---- load: TAC-area load assigned to nodes with a load area ------------------------------------------
    area_check = {}
    if load_fields:
        areas = cfg.load.areas
        area_vals = _load_area_values(cfg, layout, days, hours_us, areas)
        area_check = _area_sum_check(area_vals, areas)
        _fill_node_load(cfg, layout, days, hrs, node_ids, areas, area_vals, arrays, load_fields, dtype)

    # ---- assemble the Arrow table: reference columns, then <node>__<field> in fixed order ----------------
    cols = _reference_table(hrs)
    names, arrs = list(cols), list(cols.values())
    fields = [*price_fields, *load_fields]
    for j, nid in enumerate(node_ids):
        for f in fields:
            col = arrays[f][:, j]
            names.append(f"{nid}{SEP}{f}")
            arrs.append(pa.array(col, from_pandas=True))  # NaN -> null: missing is never zero-filled
    table = pa.Table.from_arrays(arrs, names=names)
    coverage = {f: float(np.isfinite(arrays[f]).mean()) for f in fields}
    del arrays

    out_stem.parent.mkdir(parents=True, exist_ok=True)
    written = []
    if "parquet" in formats:
        import pyarrow.parquet as pq

        final = out_stem.with_suffix(".parquet")
        tmp = tmp_path_for(final)
        pq.write_table(table, tmp, compression=cfg.output.compression, row_group_size=n_h,
                       use_dictionary=False, write_statistics=False)
        commit_tmp(tmp, final)
        written.append(str(final))
    if "csv" in formats:
        import pyarrow.csv as pacsv

        final = out_stem.with_suffix(".csv")
        tmp = tmp_path_for(final)
        pacsv.write_csv(table, tmp)
        commit_tmp(tmp, final)
        written.append(str(final))

    summary = {"rows": n_h, "columns": table.num_columns, "nodes": n_nodes, "fields": fields,
               "first_hour_utc": hrs[0].isoformat(), "last_hour_utc": hrs[-1].isoformat(),
               "days_missing_lmp": len(missing_days), "value_coverage": coverage,
               "area_sum_check": area_check, "files": written}
    schema = {"reference_columns": REFERENCE_COLS, "node_order": node_ids, "fields_per_node": fields,
              "column_name_pattern": f"<node_id>{SEP}<field>", "float_dtype": cfg.output.float_dtype,
              "load_method": cfg.load.method, "time_key": "interval_start_utc (UTC hour start)"}
    atomic_write_bytes(out_stem.with_name(out_stem.name + "_schema.json"), json.dumps(schema, indent=1).encode())
    atomic_write_bytes(out_stem.with_name(out_stem.name + "_summary.json"),
                       json.dumps(summary, indent=2, default=str).encode())
    log.info("Wide build %s: %d rows x %d columns, coverage %s", out_stem.name, n_h, table.num_columns, coverage)
    return summary


def _fill_node_load(cfg, layout, days, hrs, node_ids, areas, area_vals, arrays, load_fields, dtype) -> None:
    lm_path = layout.nodes_dir / "node_load_map.parquet"
    if not lm_path.exists():
        log.warning("node_load_map.parquet missing: load columns stay empty")
        return
    col_of = {n: i for i, n in enumerate(node_ids)}
    area_of = {a: i for i, a in enumerate(areas)}
    lm = (pl.read_parquet(lm_path).filter(pl.col("node_id").is_in(node_ids) & pl.col("load_area").is_in(areas))
          .sort("node_id", "eff_start"))
    if lm.is_empty():
        log.warning("No in-scope node has a load area: load columns stay empty")
        return
    starts = np.array([d.toordinal() for d in lm["eff_start"].to_list()])
    ends = np.array([d.toordinal() for d in lm["eff_end"].to_list()])
    cols = np.array([col_of[n] for n in lm["node_id"].to_list()])
    aidx = np.array([area_of[a] for a in lm["load_area"].to_list()])
    share = lm["ldf_pct"].to_numpy() / 100.0 if cfg.load.method == "ldf_share" else np.ones(lm.height)

    # Row ranges per operating day.
    day_rows, pos = {}, 0
    for d in days:
        n = len(hour_starts_utc(d))
        day_rows[d] = (pos, pos + n)
        pos += n
    overlaps = 0
    for d in days:
        o = d.toordinal()
        sel = np.nonzero((starts <= o) & (ends >= o))[0]
        if sel.size == 0:
            continue
        # If a node has overlapping effective rows (rare), the row with the latest start wins.
        c_sel = cols[sel]
        if len(np.unique(c_sel)) != len(c_sel):
            overlaps += len(c_sel) - len(np.unique(c_sel))
            keep = {}
            for i in sel:
                keep[cols[i]] = i
            sel = np.array(sorted(keep.values()))
            c_sel = cols[sel]
        r0, r1 = day_rows[d]
        for f in load_fields:
            vals = area_vals[LOAD_MARKET[f]][r0:r1][:, aidx[sel]] * share[sel]
            arrays[f][r0:r1, c_sel] = vals.astype(dtype, copy=False)
    if overlaps:
        log.warning("Load map had %d overlapping node-day assignments; latest effective row used", overlaps)


def build_year(cfg: Config, year: int, layout: Layout | None = None) -> dict:
    layout = layout or Layout(cfg.data_dir)
    return build_wide(cfg, year_days(year), layout.wide_dir / f"caiso_da_hourly_{year}", layout=layout)
