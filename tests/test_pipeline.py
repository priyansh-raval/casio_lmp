"""Offline end-to-end: synthetic raw files -> long data -> node registry -> wide file."""

from __future__ import annotations

from datetime import date

import polars as pl

from caiso_lmp.build_wide import build_wide
from caiso_lmp.collect import write_polars_atomic
from caiso_lmp.nodes import build_node_registry
from caiso_lmp.parse import parse_atlas_zip, parse_load_zip, parse_lmp_zip
from caiso_lmp.storage import Layout

from .conftest import make_csv_zip, make_load_zip, make_lmp_zip

DAYS = [date(2025, 11, 1), date(2025, 11, 2)]   # includes the 25-hour fall-back day
LOAD_NODE, GEN_NODE, EXT_NODE = "ALPHA_LNODEA1", "BETA_7_N001", "PACE_EXT_N001"
HUB, DLAP = "TH_NP15_GEN-APND", "DLAP_PGAE-APND"
NODES = [LOAD_NODE, GEN_NODE, EXT_NODE, HUB, DLAP]


def _populate(cfg) -> Layout:
    lay = Layout(cfg.data_dir)
    lay.ensure()
    for d in DAYS:
        df, _ = parse_lmp_zip(make_lmp_zip(d, NODES, apnodes=(HUB, DLAP)))
        write_polars_atomic(df, lay.long_lmp(d))
    for mr in ("ACTUAL", "DAM"):
        df, _ = parse_load_zip(make_load_zip(DAYS, mr, {"CA ISO-TAC": 25000.0, "PGE-TAC": 10000.0, "SCE-TAC": 11000.0}))
        write_polars_atomic(df, lay.long_load(mr, "2025-11"))
    eff = "2009-03-31T00:00:00,2030-12-31T23:59:59"
    ldf = make_csv_zip("ldf.csv", "EFF_START_DT_GMT,EFF_END_DT_GMT,EFF_START_DT,EFF_END_DT,APNODE_ID,PNODE_ID,DIST_FACTOR",
                       [f"x,y,{eff},DLAP_PGAE-APND,{LOAD_NODE},2.5"])
    write_polars_atomic(parse_atlas_zip(ldf, DAYS[0]), lay.long_atlas("ATL_LDF", "2025-11"))
    tac = make_csv_zip("tac.csv", "TAC_AREA_ID,PNODE_ID,DESCRIPTION,COMMENTS,EFF_START_DT,EFF_END_DT",
                       [f"TAC_NORTH,{GEN_NODE},TAC_NORTH,,{eff}", f"TAC_PAC,{EXT_NODE},TAC_PAC,,{eff}"])
    write_polars_atomic(parse_atlas_zip(tac, DAYS[0]), lay.long_atlas("ATL_TAC_AREA_MAP", "2025-11"))
    pm = pl.DataFrame({"node_id": [LOAD_NODE, GEN_NODE], "latitude": [37.0, 36.0], "longitude": [-121.0, -120.0],
                       "pricemap_type": ["LOAD", "GEN"], "pricemap_area": ["CA", "CA"],
                       "coord_source": ["caiso_pricemap_test"] * 2})
    write_polars_atomic(pm, lay.root / "long" / "pricemap" / "pricemap.parquet")
    return lay


def test_end_to_end_area_repeated(cfg):
    lay = _populate(cfg)
    reg = build_node_registry(cfg, lay, DAYS[0], DAYS[-1])
    wide_nodes = reg.filter("in_wide").sort("wide_order")["node_id"].to_list()
    assert wide_nodes[:2] == [HUB, DLAP]                       # aggregates first, then Pnodes
    assert set(wide_nodes) == {HUB, DLAP, LOAD_NODE, GEN_NODE}  # external node excluded
    dl = reg.filter(pl.col("node_id") == DLAP).row(0, named=True)
    assert dl["coord_quality"] == "approx_centroid" and dl["demand_area"] == "PGE-TAC"

    cfg.output.formats = ["parquet", "csv"]
    summary = build_wide(cfg, DAYS, lay.wide_dir / "test_wide", layout=lay)
    assert summary["rows"] == 24 + 25
    t = pl.read_parquet(lay.wide_dir / "test_wide.parquet")
    assert t.columns[:7] == ["id", "interval_start_utc", "interval_end_utc", "interval_start_local",
                             "opr_date", "opr_hour", "hour_index"]
    assert t["id"].is_unique().all() and t["interval_start_utc"].is_sorted()
    assert sorted(t.filter(pl.col("opr_date") == date(2025, 11, 2))["opr_hour"].to_list()) == list(range(1, 26))
    # load node and DLAP repeat PG&E area load; generator node and hub stay empty (null, not zero)
    assert (t[f"{LOAD_NODE}__load_actual"] == t[f"{DLAP}__load_actual"]).all()
    assert t[f"{LOAD_NODE}__load_actual"][0] == 10000.0
    assert t[f"{GEN_NODE}__load_actual"].null_count() == t.height
    assert t[f"{HUB}__load_da_forecast"].null_count() == t.height
    assert t[f"{GEN_NODE}__lmp"].null_count() == 0
    assert (lay.wide_dir / "test_wide.csv").exists()


def test_ldf_share_method(cfg):
    lay = _populate(cfg)
    build_node_registry(cfg, lay, DAYS[0], DAYS[-1])
    cfg.load.method = "ldf_share"
    build_wide(cfg, DAYS, lay.wide_dir / "test_share", layout=lay)
    t = pl.read_parquet(lay.wide_dir / "test_share.parquet")
    assert abs(t[f"{LOAD_NODE}__load_actual"][0] - 10000.0 * 0.025) < 1e-3
    assert t[f"{DLAP}__load_actual"][0] == 10000.0
