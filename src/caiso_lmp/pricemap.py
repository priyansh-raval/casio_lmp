"""Node coordinates from CAISO's public price-contour-map backend (undocumented JSON; current nodes only)."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import requests

PRICEMAP_UA = "Mozilla/5.0 (compatible; caiso-lmp-research-collector/0.1)"


def fetch_pricemap(url: str, timeout: float = 120) -> bytes:
    r = requests.get(url, headers={"User-Agent": PRICEMAP_UA}, timeout=timeout)
    r.raise_for_status()
    data = r.content
    parse_pricemap(data)  # validate before saving
    return data


def parse_pricemap(data: bytes | str | Path) -> pl.DataFrame:
    """Return node_id, latitude, longitude, pricemap_type (GEN/LOAD), pricemap_area."""
    if isinstance(data, Path):
        data = data.read_bytes()
    doc = json.loads(data)
    rows = []
    for layer in doc.get("l", []):
        for m in layer.get("m", []) or []:
            n, c = m.get("n"), m.get("c")
            if n and isinstance(c, list) and len(c) == 2:
                rows.append((n, float(c[0]), float(c[1]), m.get("p"), m.get("a")))
    if not rows:
        raise ValueError("price map JSON contained no nodes with coordinates")
    df = pl.DataFrame(rows, schema=["node_id", "latitude", "longitude", "pricemap_type", "pricemap_area"],
                      orient="row")
    return df.unique(subset="node_id", keep="first").sort("node_id")
