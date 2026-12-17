"""Synthetic CAISO-shaped files for offline tests (same column layout as real OASIS / S3 files)."""

from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest

from caiso_lmp.config import Config
from caiso_lmp.timeutil import caiso_hour_label, hour_starts_utc

LMP_HEADER = ("INTERVALSTARTTIME_GMT,INTERVALENDTIME_GMT,OPR_DT,OPR_HR,OPR_INTERVAL,NODE_ID_XML,NODE_ID,NODE,"
              "MARKET_RUN_ID,LMP_TYPE,XML_DATA_ITEM,PNODE_RESMRID,GRP_TYPE,POS,MW,GROUP")
LOAD_HEADER = ("INTERVALSTARTTIME_GMT,INTERVALENDTIME_GMT,LOAD_TYPE,OPR_DT,OPR_HR,OPR_INTERVAL,MARKET_RUN_ID,"
               "TAC_AREA_NAME,LABEL,XML_DATA_ITEM,POS,MW,EXECUTION_TYPE,GROUP")


def gmt(ts) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%S-00:00")


def price(node: str, h: int) -> dict[str, float]:
    base = 30.0 + (sum(map(ord, node)) % 17) + h
    e, c, l = round(base, 5), round(0.5 * (h % 3), 5), round(-0.25, 5)
    return {"LMP": round(e + c + l, 5), "MCE": e, "MCC": c, "MCL": l, "MGHG": 0.0}


def make_lmp_zip(day: date, nodes: list[str], group_zip: bool = True, apnodes: tuple[str, ...] = ()) -> bytes:
    """GroupZip style (one CSV per component) or named-node style (one CSV with all components)."""
    per_type: dict[str, list[str]] = {t: [] for t in ("LMP", "MCE", "MCC", "MCL", "MGHG")}
    for i, h in enumerate(hour_starts_utc(day)):
        d, he = caiso_hour_label(h)
        for n in nodes:
            p = price(n, i)
            grp = "ALL_APNODES" if n in apnodes else "ALL"
            for t, v in p.items():
                per_type[t].append(f"{gmt(h)},{gmt(h + timedelta(hours=1))},"
                                   f"{d},{he},0,{n},{n},{n},DAM,{t},{t}_PRC,{n},{grp},1,{v},1")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if group_zip:
            for t, rows in per_type.items():
                zf.writestr(f"{day:%Y%m%d}_{day:%Y%m%d}_PRC_LMP_DAM_{t}_v12.csv", "\n".join([LMP_HEADER, *rows]) + "\n")
        else:
            rows = [r for t in per_type for r in per_type[t]]
            zf.writestr(f"{day:%Y%m%d}_PRC_LMP_DAM_v12.csv", "\n".join([LMP_HEADER, *rows]) + "\n")
    return buf.getvalue()


def make_load_zip(days: list[date], market: str, areas: dict[str, float]) -> bytes:
    rows = []
    for day in days:
        for i, h in enumerate(hour_starts_utc(day)):
            d, he = caiso_hour_label(h)
            for a, base in areas.items():
                end = h + timedelta(hours=1)
                rows.append(f"{gmt(h)},{gmt(end)},0,{d},{he},0,{market},{a},label,ITEM,7,{base + i},{market},1")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("SLD_FCST.csv", "\n".join([LOAD_HEADER, *rows]) + "\n")
    return buf.getvalue()


def make_csv_zip(name: str, header: str, rows: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, "\n".join([header, *rows]) + "\n")
    return buf.getvalue()


def make_error_zip(code: str, desc: str) -> bytes:
    xml = (f'<?xml version="1.0"?><m:OASISReport xmlns:m="x"><m:MessagePayload><m:RTO><m:ERROR>'
           f"<m:ERR_CODE>{code}</m:ERR_CODE><m:ERR_DESC>{desc}</m:ERR_DESC></m:ERROR></m:RTO>"
           f"</m:MessagePayload></m:OASISReport>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("err.xml", xml)
    return buf.getvalue()


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    c = Config.model_validate({"project": {"data_dir": str(tmp_path / "data"), "start_year": 2025, "end_year": 2025},
                               "window": {"enabled": False}})
    c.root_dir = tmp_path
    return c
