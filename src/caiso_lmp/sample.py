"""Small end-to-end sample runs (used by scripts/sample_oasis.py and scripts/sample_s3.py).

They run the same parse -> validate -> node registry -> wide build code as production, on a handful of days,
and write a sample CSV so the output format can be inspected locally.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import polars as pl

from .build_wide import build_wide
from .collect import write_polars_atomic
from .config import Config
from .nodes import build_node_registry
from .oasis import OasisClient, atlas_params, prc_lmp_nodes_params, sld_fcst_params, stamp
from .parse import parse_atlas_zip, parse_load_zip, parse_lmp_zip
from .pricemap import fetch_pricemap, parse_pricemap
from .storage import Layout, atomic_write_bytes
from .timeutil import hours_in_day
from .validate import validate_load_period, validate_lmp_day

log = logging.getLogger(__name__)

ATLAS_FOR_SAMPLE = ("ATL_LDF", "ATL_TAC_AREA_MAP", "ATL_APNODE", "ATL_PNODE_MAP")


def collect_reference_data(cfg: Config, layout: Layout, client: OasisClient, days: list[date]) -> None:
    """Atlas snapshots, load (actual + DA forecast) and the price map for the sample days."""
    for d in days:
        for rep in ATLAS_FOR_SAMPLE:
            log.info("Atlas %s for %s", rep, d)
            try:
                data = client.fetch(atlas_params(rep, d))
            except Exception as e:  # a missing optional report should not stop the sample
                log.warning("Atlas %s %s: %s", rep, d, e)
                continue
            write_polars_atomic(parse_atlas_zip(data, d), layout.long_atlas(rep, f"{d:%Y-%m-%d}"))
        for mr in ("ACTUAL", "DAM"):
            log.info("Load %s for %s", mr, d)
            df, _ = parse_load_zip(client.fetch(sld_fcst_params(d, d, mr)))
            st = validate_load_period(df, d, d, cfg.load.areas)
            log.info("  areas present: %s", st["area_hours"])
            write_polars_atomic(df, layout.long_load(mr, f"{d:%Y-%m}"))
    log.info("Price map")
    raw = fetch_pricemap(cfg.nodes.pricemap_url)
    atomic_write_bytes(layout.raw_pricemap(stamp()), raw)
    pm = parse_pricemap(raw).with_columns(pl.lit(f"caiso_pricemap_{stamp()}").alias("coord_source"))
    write_polars_atomic(pm, layout.root / "long" / "pricemap" / "pricemap.parquet")


def pick_sample_nodes(cfg: Config, layout: Layout) -> list[str]:
    """3 trading hubs + 4 DLAPs + the largest-share PG&E and SCE load nodes + one CAISO generator node."""
    ldf = pl.concat([pl.read_parquet(f) for f in sorted(layout.long_atlas_dir("ATL_LDF").glob("*.parquet"))],
                    how="diagonal_relaxed")
    tac = pl.concat([pl.read_parquet(f) for f in sorted(layout.long_atlas_dir("ATL_TAC_AREA_MAP").glob("*.parquet"))],
                    how="diagonal_relaxed")
    n_days = ldf["snapshot_date"].n_unique()

    def top_load(dlap: str) -> str:
        sub = ldf.filter(pl.col("APNODE_ID") == dlap).with_columns(pl.col("DIST_FACTOR").cast(pl.Float64))
        persistent = sub.group_by("PNODE_ID").agg(pl.col("snapshot_date").n_unique().alias("n"),
                                                  pl.col("DIST_FACTOR").max().alias("f"))
        return persistent.filter(pl.col("n") == n_days).sort("f", descending=True)["PNODE_ID"][0]

    gen = (tac.filter(pl.col("TAC_AREA_ID") == "TAC_NORTH").group_by("PNODE_ID")
           .agg(pl.col("snapshot_date").n_unique().alias("n")).filter(pl.col("n") == n_days)
           .sort("PNODE_ID")["PNODE_ID"][0])
    nodes = [*cfg.nodes.trading_hubs, *cfg.nodes.dlap_to_load_area,
             top_load("DLAP_PGAE-APND"), top_load("DLAP_SCE-APND"), gen]
    return list(dict.fromkeys(nodes))[:10]


def build_and_check(cfg: Config, layout: Layout, days: list[date], name: str) -> Path:
    reg = build_node_registry(cfg, layout, min(days), max(days))
    out_stem = layout.wide_dir / name
    summary = build_wide(cfg, days, out_stem, layout=layout, formats=["parquet", "csv"])

    # ---- checks on the produced file -------------------------------------------------------------
    t = pl.read_parquet(out_stem.with_suffix(".parquet"))
    expected_rows = sum(hours_in_day(d) for d in days)
    assert t.height == expected_rows, f"rows {t.height} != expected {expected_rows}"
    assert t["id"].is_unique().all(), "duplicate hour ids"
    assert t["interval_start_utc"].is_sorted(), "hours not in time order"
    for d in days:
        n = t.filter(pl.col("opr_date") == d).height
        assert n == hours_in_day(d), f"{d}: {n} rows, expected {hours_in_day(d)}"
    wide_nodes = reg.filter("in_wide").sort("wide_order")["node_id"].to_list()
    fields = summary["fields"]
    expected_cols = [c for n in wide_nodes for c in (f"{n}__{f}" for f in fields)]
    assert t.columns[7:] == expected_cols, "column order differs from the node registry"
    print(f"\nChecks passed: {t.height} hourly rows ({', '.join(f'{d}: {hours_in_day(d)}h' for d in days)}), "
          f"{len(wide_nodes)} nodes x {len(fields)} fields, contiguous UTC key, fixed column order.")
    print(f"Value coverage by field: { {k: round(v, 3) for k, v in summary['value_coverage'].items()} }")
    if summary.get("area_sum_check"):
        print(f"TAC area parts vs CAISO total: {summary['area_sum_check']}")
    return out_stem.with_suffix(".csv")


def sample_oasis(cfg: Config, days: list[date]) -> Path:
    """No AWS needed: named-node LMP queries + load + Atlas + price map from the live OASIS / CAISO sites."""
    layout = Layout(cfg.data_dir)
    layout.ensure()
    client = OasisClient(cfg.collection)
    collect_reference_data(cfg, layout, client, days)
    nodes = pick_sample_nodes(cfg, layout)
    cfg.nodes.scope = "list"
    cfg.nodes.include_list = nodes
    log.info("Sample nodes: %s", nodes)
    for d in days:
        log.info("LMP for %s (%d nodes)", d, len(nodes))
        df, st = parse_lmp_zip(client.fetch(prc_lmp_nodes_params(d, d, nodes)))
        v = validate_lmp_day(df, d, st["components_present"])
        log.info("  %s", v)
        write_polars_atomic(df, layout.long_lmp(d))
    return build_and_check(cfg, layout, days, "sample_oasis_wide")


def sample_s3(cfg: Config, days: list[date]) -> Path:
    """Needs AWS credentials: full all-node daily files from the S3 archive, default node scope."""
    from .s3_bulk import BulkArchive

    layout = Layout(cfg.data_dir)
    layout.ensure()
    client = OasisClient(cfg.collection)
    arc = BulkArchive(cfg.aws, cfg.collection, layout.state_dir)
    years = sorted({d.year for d in days})
    arc.load_listing(years[0], years[-1])
    for d in days:
        f = arc.get(d)
        if f is None:
            raise SystemExit(f"{d} is not in the S3 archive listing")
        dest = layout.raw_lmp(d, f.file_name)
        log.info("S3 download %s (%.1f MB)", f.key, f.size / 1e6)
        arc.download(f, dest)
        df, st = parse_lmp_zip(dest)
        v = validate_lmp_day(df, d, st["components_present"])
        log.info("  %s", v)
        print(f"{d}: {v['nodes']} nodes, components {st['components_present']}, all-zero nodes {v['all_zero_nodes']}")
        write_polars_atomic(df, layout.long_lmp(d))
        del df
    collect_reference_data(cfg, layout, client, days)
    return build_and_check(cfg, layout, days, "sample_s3_wide")
