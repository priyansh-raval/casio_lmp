"""Node registry and mapping files.

Builds, from the collected data:
  output/nodes/nodes.parquet (+ .csv)          one row per node seen in the Day-Ahead data (plus listed nodes)
  output/nodes/node_load_map.parquet (+ .csv)  effective-dated node -> DLAP -> TAC load area (+ LDF share)
  output/nodes/node_tac_map.parquet            effective-dated node -> CAISO transmission (TAC) region
  output/reports/node_scope.json               how many nodes each rule selected
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import polars as pl

from .config import Config
from .storage import Layout, atomic_write_bytes

log = logging.getLogger(__name__)

APNODE_KIND = {"TH": "trading_hub", "DPZ": "dlap", "SPZ": "slap", "CPZ": "clap", "AG": "aggregate_generation"}
KIND_RANK = {"trading_hub": 0, "dlap": 1}


def _read_atlas(layout: Layout, report: str) -> pl.DataFrame:
    files = sorted(layout.long_atlas_dir(report).glob("*.parquet"))
    if not files:
        log.warning("No %s snapshots collected yet", report)
        return pl.DataFrame()
    return pl.concat([pl.read_parquet(f) for f in files], how="diagonal_relaxed")


def _eff_dates(df: pl.DataFrame) -> pl.DataFrame:
    """EFF_START_DT / EFF_END_DT (Pacific, e.g. 2030-12-31T23:59:59 sentinel) -> inclusive dates."""
    return df.with_columns(
        pl.col("EFF_START_DT").str.slice(0, 10).str.to_date("%Y-%m-%d").alias("eff_start"),
        pl.col("EFF_END_DT").str.slice(0, 10).str.to_date("%Y-%m-%d").alias("eff_end"),
    )


def observed_nodes(layout: Layout, start: date, end: date) -> pl.DataFrame:
    """node, grp_type, first_seen_dam, last_seen_dam, hours_present from the long LMP files."""
    files = sorted(layout.long_lmp_dir.glob("year=*/month=*/*.parquet"))
    files = [f for f in files if start.isoformat() <= f.stem <= end.isoformat()]
    if not files:
        return pl.DataFrame(schema={"node_id": pl.String, "grp_type": pl.String, "first_seen_dam": pl.Date,
                                    "last_seen_dam": pl.Date, "hours_present": pl.UInt32})
    lf = pl.scan_parquet(files).select("node", "grp_type", "opr_date", "lmp")
    agg = lf.group_by("node").agg(
        pl.col("grp_type").first(),
        pl.col("opr_date").min().alias("first_seen_dam"),
        pl.col("opr_date").max().alias("last_seen_dam"),
        pl.col("lmp").is_not_null().sum().alias("hours_present"),
    )
    return agg.collect(engine="streaming").rename({"node": "node_id"})


def build_maps(cfg: Config, layout: Layout) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(node_load_map, node_tac_map), effective-dated and deduplicated."""
    dlaps = cfg.nodes.dlap_to_load_area
    ldf = _read_atlas(layout, "ATL_LDF")
    if ldf.height:
        ldf = (_eff_dates(ldf)
               .filter(pl.col("APNODE_ID").is_in(list(dlaps)))
               .select(pl.col("PNODE_ID").alias("node_id"), "eff_start", "eff_end",
                       pl.col("APNODE_ID").alias("dlap"),
                       pl.col("DIST_FACTOR").cast(pl.Float64).alias("ldf_pct"))
               .unique()
               .with_columns(pl.col("dlap").replace_strict(dlaps).alias("load_area")))
    else:
        ldf = pl.DataFrame(schema={"node_id": pl.String, "eff_start": pl.Date, "eff_end": pl.Date, "dlap": pl.String,
                                   "ldf_pct": pl.Float64, "load_area": pl.String})
    # DLAP aggregate nodes map to their own area with a 100% share, for the whole study period.
    agg_rows = pl.DataFrame({
        "node_id": list(dlaps), "eff_start": [date(2009, 1, 1)] * len(dlaps),
        "eff_end": [date(2030, 12, 31)] * len(dlaps), "dlap": list(dlaps), "ldf_pct": [100.0] * len(dlaps),
        "load_area": list(dlaps.values())})
    load_map = pl.concat([ldf.select(agg_rows.columns), agg_rows]).sort("node_id", "eff_start")

    tac = _read_atlas(layout, "ATL_TAC_AREA_MAP")
    if tac.height:
        tac = (_eff_dates(tac)
               .select(pl.col("PNODE_ID").alias("node_id"), pl.col("TAC_AREA_ID").alias("tac_region"),
                       "eff_start", "eff_end")
               .unique().sort("node_id", "eff_start"))
    else:
        tac = pl.DataFrame(schema={"node_id": pl.String, "tac_region": pl.String, "eff_start": pl.Date,
                                   "eff_end": pl.Date})
    return load_map, tac


def _latest(df: pl.DataFrame, cols: list[str]) -> pl.DataFrame:
    return df.sort("eff_end", "eff_start").group_by("node_id").agg([pl.col(c).last() for c in cols])


def build_node_registry(cfg: Config, layout: Layout | None = None, start: date | None = None,
                        end: date | None = None, write: bool = True) -> pl.DataFrame:
    layout = layout or Layout(cfg.data_dir)
    start = start or date(cfg.project.start_year, 1, 1)
    end = end or date(cfg.project.end_year, 12, 31)
    ncfg = cfg.nodes

    obs = observed_nodes(layout, start, end)
    load_map, tac_map = build_maps(cfg, layout)

    ap = _read_atlas(layout, "ATL_APNODE")
    ap_types = (_eff_dates(ap).sort("eff_end").group_by("APNODE_ID")
                .agg(pl.col("APNODE_TYPE").last().alias("apnode_type"),
                     pl.col("eff_start").min().alias("ap_start"), pl.col("eff_end").max().alias("ap_end"))
                .rename({"APNODE_ID": "node_id"})) if ap.height else None
    pn = _read_atlas(layout, "ATL_PNODE")
    pn_dates = (_eff_dates(pn).group_by("PNODE_ID")
                .agg(pl.col("eff_start").min().alias("pn_start"), pl.col("eff_end").max().alias("pn_end"))
                .rename({"PNODE_ID": "node_id"})) if pn.height else None

    # Universe: every observed node, plus explicitly listed / configured aggregate nodes.
    extra = set(ncfg.include_list) | set(ncfg.trading_hubs) | set(ncfg.dlap_to_load_area)
    universe = pl.concat([obs.select("node_id"), pl.DataFrame({"node_id": sorted(extra)})]).unique()
    reg = universe.join(obs, on="node_id", how="left")
    if ap_types is not None:
        reg = reg.join(ap_types, on="node_id", how="left")
    else:
        reg = reg.with_columns(pl.lit(None, pl.String).alias("apnode_type"), pl.lit(None, pl.Date).alias("ap_start"),
                               pl.lit(None, pl.Date).alias("ap_end"))
    if pn_dates is not None:
        reg = reg.join(pn_dates, on="node_id", how="left")
    else:
        reg = reg.with_columns(pl.lit(None, pl.Date).alias("pn_start"), pl.lit(None, pl.Date).alias("pn_end"))

    ldf_latest = _latest(load_map, ["dlap", "load_area", "ldf_pct"])
    tac_latest = _latest(tac_map, ["tac_region"])
    reg = reg.join(ldf_latest, on="node_id", how="left").join(tac_latest, on="node_id", how="left")

    # Coordinates from the price map; aggregates get the centroid of their members.
    pm_path = layout.root / "long" / "pricemap" / "pricemap.parquet"
    if pm_path.exists():
        pm = pl.read_parquet(pm_path)
        reg = reg.join(pm.select("node_id", "latitude", "longitude", "pricemap_type", "pricemap_area",
                                 "coord_source"), on="node_id", how="left")
    else:
        log.warning("Price map not collected yet: coordinates will be empty")
        reg = reg.with_columns(*[pl.lit(None, t).alias(c) for c, t in (
            ("latitude", pl.Float64), ("longitude", pl.Float64), ("pricemap_type", pl.String),
            ("pricemap_area", pl.String), ("coord_source", pl.String))])
    reg = _add_centroids(reg, load_map, layout)
    reg = reg.with_columns(
        pl.when(pl.col("coord_source").is_null()).then(pl.lit("none")).otherwise(pl.col("coord_source"))
        .alias("coord_source"),
        pl.when(pl.col("coord_source").str.starts_with("caiso_pricemap")).then(pl.lit("node"))
        .when(pl.col("coord_source").str.starts_with("member_centroid")).then(pl.lit("approx_centroid"))
        .otherwise(pl.lit("none")).alias("coord_quality"),
    )

    # Node kind.
    reg = reg.with_columns(
        pl.when(pl.col("node_id").is_in(ncfg.trading_hubs)).then(pl.lit("trading_hub"))
        .when(pl.col("node_id").is_in(list(ncfg.dlap_to_load_area))).then(pl.lit("dlap"))
        .when(pl.col("apnode_type").is_not_null())
        .then(pl.col("apnode_type").replace_strict(APNODE_KIND, default=pl.lit("apnode_") + pl.col("apnode_type")))
        .when(pl.col("grp_type") == "ALL_APNODES").then(pl.lit("apnode"))
        .when(pl.col("dlap").is_not_null()).then(pl.lit("load_pnode"))
        .when(pl.col("pricemap_type") == "LOAD").then(pl.lit("load_pnode"))
        .when(pl.col("pricemap_type") == "GEN").then(pl.lit("gen_pnode"))
        .when(pl.col("tac_region").is_not_null()).then(pl.lit("gen_or_branch_pnode"))
        .otherwise(pl.lit("pnode")).alias("node_kind"))

    # Scope (which nodes become wide-file columns) with a reason per node.
    caiso_load = set(load_map.filter(~pl.col("node_id").is_in(list(ncfg.dlap_to_load_area)))["node_id"].to_list())
    caiso_tac = set(tac_map.filter(pl.col("tac_region").is_in(ncfg.caiso_tac_regions))["node_id"].to_list())
    reg = reg.with_columns(
        pl.when(pl.col("node_id").is_in(list(caiso_load))).then(pl.lit("caiso_dlap_load_factor"))
        .when(pl.col("node_id").is_in(list(caiso_tac))).then(pl.lit("caiso_tac_region"))
        .when(pl.col("node_id").is_in(ncfg.trading_hubs)).then(pl.lit("configured_trading_hub"))
        .when(pl.col("node_id").is_in(list(ncfg.dlap_to_load_area))).then(pl.lit("configured_dlap"))
        .otherwise(pl.lit("not_caiso_ba_member")).alias("membership"))
    observed = pl.col("hours_present").fill_null(0) > 0
    member = pl.col("membership").is_in(["caiso_dlap_load_factor", "caiso_tac_region"])
    agg = pl.col("membership").is_in(["configured_trading_hub", "configured_dlap"])
    if ncfg.scope == "caiso_ba":
        in_scope = member & observed
    elif ncfg.scope == "caiso_ba_plus_aggregates":
        in_scope = (member | agg) & observed
    elif ncfg.scope == "all":
        in_scope = observed
    else:
        in_scope = pl.col("node_id").is_in(ncfg.include_list)
    reg = reg.with_columns((in_scope & ~pl.col("node_id").is_in(ncfg.exclude)).alias("in_wide"))
    if ncfg.scope != "list":
        unobserved = reg.filter((member | agg) & ~observed).height
        if unobserved:
            log.info("%d CAISO member/aggregate nodes have no Day-Ahead prices in range and are not columns",
                     unobserved)

    # Load area used for each node's load columns: only nodes with a DLAP (load nodes and DLAPs themselves).
    reg = reg.with_columns(pl.col("load_area").alias("demand_area"))

    reg = reg.with_columns(
        pl.coalesce("pn_start", "ap_start").alias("atlas_eff_start"),
        pl.coalesce("pn_end", "ap_end").alias("atlas_eff_end"),
        pl.col("node_kind").replace_strict(KIND_RANK, default=9).alias("_rank"),
    ).sort("_rank", "node_id")
    reg = reg.with_columns(
        pl.when(pl.col("in_wide")).then(pl.col("in_wide").cast(pl.Int32).cum_sum() - 1).alias("wide_order"))
    cols = ["node_id", "node_kind", "apnode_type", "grp_type", "in_wide", "wide_order", "membership",
            "tac_region", "dlap", "demand_area", "ldf_pct", "latitude", "longitude", "coord_source",
            "coord_quality", "pricemap_type", "pricemap_area", "atlas_eff_start", "atlas_eff_end",
            "first_seen_dam", "last_seen_dam", "hours_present"]
    reg = reg.select(cols)

    if write:
        out = layout.nodes_dir
        out.mkdir(parents=True, exist_ok=True)
        _write_both(reg, out / "nodes")
        _write_both(load_map.with_columns(pl.col("node_id").is_in(reg.filter("in_wide")["node_id"].to_list()).alias("in_wide")),
                    out / "node_load_map")
        tac_map.write_parquet(out / "node_tac_map.parquet")
        summary = {
            "scope": ncfg.scope, "nodes_observed": obs.height, "nodes_in_wide": int(reg["in_wide"].sum()),
            "by_membership": dict(reg.group_by("membership").len().iter_rows()),
            "in_wide_by_kind": dict(reg.filter("in_wide").group_by("node_kind").len().iter_rows()),
            "in_wide_with_coordinates": reg.filter(pl.col("in_wide") & pl.col("latitude").is_not_null()).height,
            "in_wide_with_load_area": reg.filter(pl.col("in_wide") & pl.col("demand_area").is_not_null()).height,
        }
        layout.reports_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(layout.reports_dir / "node_scope.json", json.dumps(summary, indent=2).encode())
        log.info("Node registry: %s", summary)
    return reg


def _add_centroids(reg: pl.DataFrame, load_map: pl.DataFrame, layout: Layout) -> pl.DataFrame:
    """Aggregate nodes without their own coordinates get the mean location of member Pnodes (flagged)."""
    # Member coordinates come from the full price map (not just registry nodes), so centroids use every member.
    pm_path = layout.root / "long" / "pricemap" / "pricemap.parquet"
    if not pm_path.exists():
        return reg
    coords = pl.read_parquet(pm_path).select("node_id", "latitude", "longitude")
    members = [load_map.filter(pl.col("node_id") != pl.col("dlap"))
               .select(pl.col("dlap").alias("agg"), "node_id").unique()]
    pmap = _read_atlas(layout, "ATL_PNODE_MAP")
    if pmap.height and {"APNODE_ID", "PNODE_ID"} <= set(pmap.columns):
        members.append(pmap.select(pl.col("APNODE_ID").alias("agg"), pl.col("PNODE_ID").alias("node_id")).unique())
    mem = pl.concat(members).join(coords, on="node_id", how="inner")
    cent = mem.group_by("agg").agg(pl.col("latitude").mean().alias("c_lat"), pl.col("longitude").mean().alias("c_lon"),
                                   pl.len().alias("n"))
    reg = reg.join(cent.rename({"agg": "node_id"}), on="node_id", how="left")
    fill = pl.col("latitude").is_null() & pl.col("c_lat").is_not_null()
    return reg.with_columns(
        pl.when(fill).then(pl.col("c_lat")).otherwise(pl.col("latitude")).alias("latitude"),
        pl.when(fill).then(pl.col("c_lon")).otherwise(pl.col("longitude")).alias("longitude"),
        pl.when(fill).then(pl.format("member_centroid({} nodes)", pl.col("n"))).otherwise(pl.col("coord_source"))
        .alias("coord_source"),
    ).drop("c_lat", "c_lon", "n")


def _write_both(df: pl.DataFrame, stem: Path) -> None:
    df.write_parquet(stem.with_suffix(".parquet"))
    df.write_csv(stem.with_suffix(".csv"))
