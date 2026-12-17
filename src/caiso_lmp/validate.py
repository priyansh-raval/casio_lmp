"""Consistency checks. Fatal problems raise ValidationError (the unit is retried / reported); everything else
is recorded in the unit's stats and logged."""

from __future__ import annotations

import logging
from datetime import date

import polars as pl

from .timeutil import caiso_hour_label, day_bounds_utc, hour_starts_utc

log = logging.getLogger(__name__)

COMPONENT_TOL = 1e-3          # |LMP - (energy + congestion + loss + ghg)| tolerance, $/MWh
MAX_IDENTITY_FAIL_SHARE = 0.01
PRICE_FLAG_LOW, PRICE_FLAG_HIGH = -2500.0, 5000.0   # flag only, never clip


class ValidationError(Exception):
    pass


def validate_lmp_day(df: pl.DataFrame, day: date, components_present: list[str]) -> dict:
    """Check one operating day of long LMP data. Returns stats; raises ValidationError if unusable."""
    if df.is_empty():
        raise ValidationError("no rows")
    start, end = day_bounds_utc(day)
    expected = hour_starts_utc(day)

    bad_dates = df.filter(pl.col("opr_date") != day).height
    if bad_dates:
        raise ValidationError(f"{bad_dates} rows belong to another operating date")
    out_of_day = df.filter((pl.col("interval_start_utc") < start) | (pl.col("interval_start_utc") >= end)).height
    if out_of_day:
        raise ValidationError(f"{out_of_day} rows fall outside the operating day")

    hours = df.select("interval_start_utc", "opr_hour").unique().sort("interval_start_utc")
    got = hours["interval_start_utc"].to_list()
    if len(got) != len(expected):
        raise ValidationError(f"day has {len(got)} distinct hours, expected {len(expected)}")
    for ts, label in zip(got, hours["opr_hour"].to_list()):
        _, he = caiso_hour_label(ts)
        if he != label:
            raise ValidationError(f"hour label mismatch at {ts}: file says HE{label}, expected HE{he}")

    per_node = df.group_by("node").len()
    partial_nodes = per_node.filter(pl.col("len") < len(expected)).height

    stats: dict = {"rows": df.height, "nodes": per_node.height, "hours": len(got),
                   "partial_nodes": partial_nodes, "components_present": components_present}

    parts = [c for c in ("energy", "congestion", "loss", "ghg") if c in components_present]
    if "lmp" not in components_present:
        raise ValidationError("LMP component missing")
    if parts:
        resid = (pl.col("lmp") - pl.sum_horizontal([pl.col(c).fill_null(0.0) for c in parts])).abs()
        r = df.select(resid.alias("r"))["r"]
        fails = int((r > COMPONENT_TOL).sum())
        stats["identity_fail_rows"] = fails
        stats["identity_max_abs_resid"] = float(r.max() or 0.0)
        if fails > MAX_IDENTITY_FAIL_SHARE * df.height:
            raise ValidationError(f"LMP != sum of components for {fails} of {df.height} rows")
    stats["extreme_price_rows"] = df.filter(
        (pl.col("lmp") < PRICE_FLAG_LOW) | (pl.col("lmp") > PRICE_FLAG_HIGH)).height
    stats["null_lmp_rows"] = df["lmp"].null_count()
    stats["all_zero_nodes"] = (df.group_by("node")
                                 .agg((pl.col("lmp").abs().max() == 0).alias("z"))
                                 .filter(pl.col("z")).height)
    return stats


def validate_load_period(df: pl.DataFrame, first: date, last: date, areas: list[str]) -> dict:
    """Coverage of the whitelisted TAC areas over a period (missing areas are recorded, not fatal)."""
    if df.is_empty():
        raise ValidationError("no rows")
    expected = sum(len(hour_starts_utc(d)) for d in _days(first, last))
    cov = {}
    for a in areas:
        n = df.filter(pl.col("tac_area") == a)["interval_start_utc"].n_unique()
        cov[a] = n
    if cov.get("CA ISO-TAC", 0) == 0:
        raise ValidationError("CA ISO-TAC total missing")
    short = {a: n for a, n in cov.items() if 0 < n < expected}
    return {"rows": df.height, "expected_hours": expected, "area_hours": cov, "short_areas": short,
            "areas_present": sorted(df["tac_area"].unique().to_list())}


def _days(first: date, last: date) -> list[date]:
    from .timeutil import days_in_range
    return days_in_range(first, last)
