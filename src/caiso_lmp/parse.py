"""Parse OASIS / bulk-archive zips into normalized long-format polars frames.

Day-Ahead LMP zips hold one CSV per component (LMP, MCE, MCC, MCL, MGHG) for all-node (GroupZip/S3) files,
or a single CSV with every component for named-node queries. Both are read the same way: one inner CSV at a
time, keeping only needed columns, then pivoted to one row per (hour, node) with one column per component.
"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import polars as pl

LMP_TYPE_TO_FIELD = {"LMP": "lmp", "MCE": "energy", "MCC": "congestion", "MCL": "loss", "MGHG": "ghg"}
PRICE_COLS = list(LMP_TYPE_TO_FIELD.values())

LMP_LONG_SCHEMA = {
    "interval_start_utc": pl.Datetime("us", "UTC"),
    "interval_end_utc": pl.Datetime("us", "UTC"),
    "opr_date": pl.Date,
    "opr_hour": pl.Int8,
    "node": pl.String,
    "grp_type": pl.String,
    **{c: pl.Float64 for c in PRICE_COLS},
}

LOAD_LONG_SCHEMA = {
    "interval_start_utc": pl.Datetime("us", "UTC"),
    "interval_end_utc": pl.Datetime("us", "UTC"),
    "opr_date": pl.Date,
    "opr_hour": pl.Int8,
    "market_run_id": pl.String,
    "tac_area": pl.String,
    "mw": pl.Float64,
}


class ParseError(Exception):
    pass


def _open_zip(src: bytes | Path) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src)


def _csv_members(zf: zipfile.ZipFile) -> list[str]:
    names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
    if not names:
        raise ParseError(f"zip has no CSV members: {zf.namelist()[:5]}")
    return sorted(names)


def _read_member(zf: zipfile.ZipFile, name: str, wanted: list[str], overrides: dict) -> pl.DataFrame:
    with zf.open(name) as fh:
        data = fh.read()
    header = data.split(b"\n", 1)[0].decode("utf-8-sig").strip().split(",")
    cols = [c for c in wanted if c in header]
    missing = set(wanted) - set(header)
    # Every wanted column has an explicit dtype, so nothing is left to type inference.
    df = pl.read_csv(io.BytesIO(data), columns=cols, schema_overrides={k: overrides[k] for k in cols})
    del data
    for m in missing:
        df = df.with_columns(pl.lit(None, dtype=pl.String).alias(m))
    return df


def _utc(col: str) -> pl.Expr:
    # OASIS GMT stamps look like 2025-11-02T21:00:00-00:00
    return pl.col(col).str.slice(0, 19).str.to_datetime("%Y-%m-%dT%H:%M:%S", time_unit="us", time_zone="UTC")


def parse_lmp_zip(src: bytes | Path) -> tuple[pl.DataFrame, dict]:
    """Return (long frame with one row per hour x node, parse stats)."""
    zf = _open_zip(src)
    wanted = ["INTERVALSTARTTIME_GMT", "INTERVALENDTIME_GMT", "OPR_DT", "OPR_HR", "NODE", "LMP_TYPE",
              "GRP_TYPE", "MW"]
    overrides = {"INTERVALSTARTTIME_GMT": pl.String, "INTERVALENDTIME_GMT": pl.String, "OPR_DT": pl.String,
                 "OPR_HR": pl.Int16, "NODE": pl.String, "LMP_TYPE": pl.String, "GRP_TYPE": pl.String,
                 "MW": pl.Float64}
    frames = [_read_member(zf, n, wanted, overrides) for n in _csv_members(zf)]
    raw = pl.concat(frames, how="vertical_relaxed")
    del frames
    raw = raw.with_columns(
        _utc("INTERVALSTARTTIME_GMT").alias("interval_start_utc"),
        _utc("INTERVALENDTIME_GMT").alias("interval_end_utc"),
        pl.col("OPR_DT").str.to_date("%Y-%m-%d").alias("opr_date"),
        pl.col("OPR_HR").cast(pl.Int8).alias("opr_hour"),
        pl.col("NODE").alias("node"),
        pl.col("GRP_TYPE").alias("grp_type"),
        pl.col("LMP_TYPE").alias("lmp_type"),
        pl.col("MW").alias("value"),
    ).select("interval_start_utc", "interval_end_utc", "opr_date", "opr_hour", "node", "grp_type",
             "lmp_type", "value")

    unknown = set(raw["lmp_type"].unique().to_list()) - set(LMP_TYPE_TO_FIELD)
    if unknown:
        raise ParseError(f"unexpected LMP_TYPE values {sorted(unknown)}")

    # Duplicates: identical rows are dropped; conflicting values for the same key are an error.
    key = ["interval_start_utc", "node", "lmp_type"]
    n_before = raw.height
    raw = raw.unique(subset=[*key, "value"], keep="first", maintain_order=False)
    dup_exact = n_before - raw.height
    conflicts = raw.group_by(key).len().filter(pl.col("len") > 1).height
    if conflicts:
        raise ParseError(f"{conflicts} conflicting duplicate (hour, node, component) keys")

    hours = raw.select("interval_start_utc", "interval_end_utc", "opr_date", "opr_hour").unique()
    if hours.group_by("interval_start_utc").len().filter(pl.col("len") > 1).height:
        raise ParseError("inconsistent OPR_DT/OPR_HR/end time for the same interval start")
    grp = raw.group_by("node").agg(pl.col("grp_type").first())

    wide = raw.pivot(on="lmp_type", index=["interval_start_utc", "node"], values="value",
                     aggregate_function=None)
    del raw
    wide = wide.rename({k: v for k, v in LMP_TYPE_TO_FIELD.items() if k in wide.columns})
    components = [c for c in PRICE_COLS if c in wide.columns]
    for c in PRICE_COLS:
        if c not in wide.columns:
            wide = wide.with_columns(pl.lit(None, dtype=pl.Float64).alias(c))
    out = (wide.join(hours, on="interval_start_utc", how="left")
               .join(grp, on="node", how="left")
               .select(list(LMP_LONG_SCHEMA))
               .cast(LMP_LONG_SCHEMA)
               .sort("interval_start_utc", "node"))
    return out, {"components_present": components, "duplicates_dropped": dup_exact}


def parse_load_zip(src: bytes | Path) -> tuple[pl.DataFrame, dict]:
    """SLD_FCST (ACTUAL or DAM) -> one row per hour x TAC area."""
    zf = _open_zip(src)
    wanted = ["INTERVALSTARTTIME_GMT", "INTERVALENDTIME_GMT", "OPR_DT", "OPR_HR", "MARKET_RUN_ID",
              "TAC_AREA_NAME", "MW"]
    overrides = {c: pl.String for c in wanted} | {"OPR_HR": pl.Int16, "MW": pl.Float64}
    raw = pl.concat([_read_member(zf, n, wanted, overrides) for n in _csv_members(zf)], how="vertical_relaxed")
    df = raw.select(
        _utc("INTERVALSTARTTIME_GMT").alias("interval_start_utc"),
        _utc("INTERVALENDTIME_GMT").alias("interval_end_utc"),
        pl.col("OPR_DT").str.to_date("%Y-%m-%d").alias("opr_date"),
        pl.col("OPR_HR").cast(pl.Int8).alias("opr_hour"),
        pl.col("MARKET_RUN_ID").alias("market_run_id"),
        pl.col("TAC_AREA_NAME").alias("tac_area"),
        pl.col("MW").alias("mw"),
    )
    n = df.height
    df = df.unique(subset=["interval_start_utc", "tac_area", "market_run_id", "mw"], keep="first")
    exact = n - df.height
    key = ["interval_start_utc", "tac_area", "market_run_id"]
    conflicts = df.group_by(key).len().filter(pl.col("len") > 1).height
    if conflicts:
        # Keep the first (sorted) value but record it; load revisions are not expected in this report.
        df = df.sort([*key, "mw"]).unique(subset=key, keep="first")
    return df.cast(LOAD_LONG_SCHEMA).sort(key), {"duplicates_dropped": exact, "conflicting_keys": conflicts}


def parse_atlas_zip(src: bytes | Path, snapshot: date) -> pl.DataFrame:
    """Atlas reference report -> all columns as text, plus the snapshot date queried."""
    zf = _open_zip(src)
    frames = []
    for n in _csv_members(zf):
        with zf.open(n) as fh:
            frames.append(pl.read_csv(io.BytesIO(fh.read()), infer_schema=False))
    df = pl.concat(frames, how="diagonal_relaxed")
    return df.with_columns(pl.lit(snapshot).alias("snapshot_date"))
