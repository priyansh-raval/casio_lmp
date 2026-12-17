"""Collector loop against a fake OASIS: completion, resumability, stop handling, transient failures."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest
import requests

from caiso_lmp import collect as collect_mod
from caiso_lmp import manifest as mf
from caiso_lmp.collect import EXIT_DONE, EXIT_MORE, Collector
from caiso_lmp.oasis import NoDataError, RetryableError
from caiso_lmp.timeutil import PACIFIC, UTC, days_in_range
from caiso_lmp.window import StopController

from .conftest import make_csv_zip, make_load_zip, make_lmp_zip

PRICEMAP = json.dumps({"l": [{"m": []}, {"m": []}, {"m": [
    {"n": "A_7_N001", "c": [37.0, -121.0], "p": "GEN", "a": "CA"}]}]}).encode()


def _pacific(oasis_dt: str, minus_hour: bool = False) -> date:
    t = datetime.strptime(oasis_dt, "%Y%m%dT%H:%M-0000").replace(tzinfo=UTC)
    return (t - timedelta(hours=1 if minus_hour else 0)).astimezone(PACIFIC).date()


class FakeOasis:
    def __init__(self, fail_first: int = 0):
        self.calls = 0
        self.fail_first = fail_first

    def fetch(self, params: dict) -> bytes:
        self.calls += 1
        if self.calls <= self.fail_first:
            raise RetryableError("simulated outage")
        q = params["queryname"]
        start = _pacific(params["startdatetime"])
        if q == "PRC_LMP":
            return make_lmp_zip(start, ["A_7_N001", "B_LNODE1"])
        if q == "SLD_FCST":
            last = _pacific(params["enddatetime"], minus_hour=True)
            return make_load_zip(days_in_range(start, last), params["market_run_id"],
                                 {"CA ISO-TAC": 1.0, "PGE-TAC": 1.0})
        if q == "ATL_PNODE_MAP":
            raise NoDataError("OASIS error 1000: No data returned")
        return make_csv_zip("atl.csv", "APNODE_ID,PNODE_ID,EFF_START_DT,EFF_END_DT",
                            [f"X,A_7_N001,{start}T00:00:00,2030-12-31T23:59:59"])


@pytest.fixture
def oasis_cfg(cfg):
    cfg.collection.lmp_source = "oasis"
    cfg.collection.circuit_breaker_pause_s = 0
    cfg.collection.circuit_breaker_pause_max_s = 0
    cfg.project.start_year = cfg.project.end_year = 2025
    return cfg


def _collector(cfg, fake, monkeypatch) -> Collector:
    monkeypatch.setattr(collect_mod, "fetch_pricemap", lambda url, timeout: PRICEMAP)
    c = Collector(cfg, StopController(cfg))
    c.oasis = fake
    return c


def test_collect_runs_to_completion_and_is_idempotent(oasis_cfg, monkeypatch):
    fake = FakeOasis()
    assert _collector(oasis_cfg, fake, monkeypatch).run() == EXIT_DONE
    m = mf.Manifest(oasis_cfg.data_dir / "state" / "manifest.sqlite")
    counts = m.counts()
    assert counts["lmp"] == {"complete": 365}
    assert counts["load"] == {"complete": 24}
    assert counts["atlas"]["no_data"] == 12   # ATL_PNODE_MAP answered "no data"
    m.close()
    calls = fake.calls
    assert _collector(oasis_cfg, fake, monkeypatch).run() == EXIT_DONE   # second run: nothing to do
    assert fake.calls == calls


def test_collect_stops_and_resumes(oasis_cfg, monkeypatch):
    fake = FakeOasis()
    c = _collector(oasis_cfg, fake, monkeypatch)
    real = c._run_unit
    n = {"k": 0}

    def limited(u):
        n["k"] += 1
        if n["k"] == 40:
            c.stop.request_stop("test signal")
        return real(u)

    c._run_unit = limited
    assert c.run() == EXIT_MORE              # stopped with work remaining -> resubmit
    assert _collector(oasis_cfg, fake, monkeypatch).run() == EXIT_DONE   # resumes and finishes


def test_transient_failures_are_retried(oasis_cfg, monkeypatch):
    fake = FakeOasis(fail_first=3)
    assert _collector(oasis_cfg, fake, monkeypatch).run() == EXIT_DONE
    m = mf.Manifest(oasis_cfg.data_dir / "state" / "manifest.sqlite")
    assert all(s in mf.DONE_STATES for by in m.counts().values() for s in by)
    m.close()


# ---- S3 archive listing outages ---------------------------------------------------------------------
def _listing_items(year: int) -> list[dict]:
    return [{"key": f"DAM_LMP/{d:%Y/%m}/{d:%Y%m%d}_{d:%Y%m%d}_DAM_LMP_GRP_N_N_v12_csv.zip", "size": 0,
             "fileName": f"{d:%Y%m%d}_{d:%Y%m%d}_DAM_LMP_GRP_N_N_v12_csv.zip", "lastModified": "01-Jan-2026 00:00:00"}
            for d in days_in_range(date(year, 1, 1), date(year, 12, 31))]


class ListingPage:
    """Stands in for CAISO's archive search page; `up` toggles an outage."""

    def __init__(self, up: bool):
        self.up = up
        self.calls = 0

    def __call__(self, first, last):
        self.calls += 1
        if not self.up:
            raise requests.ConnectionError("listing page down")
        return _listing_items(first.year)


def test_listing_page_down_uses_cached_listing(cfg, monkeypatch, tmp_path):
    import os

    from caiso_lmp.s3_bulk import BulkArchive

    arc = BulkArchive(cfg.aws, cfg.collection, tmp_path)
    cache = tmp_path / "s3_listing_DAM_LMP_2025.json"
    cache.write_text(json.dumps(_listing_items(2025)))
    old = datetime.now().timestamp() - 5 * 86400        # 5 days old -> due for a refresh
    os.utime(cache, (old, old))
    page = ListingPage(up=False)
    monkeypatch.setattr(BulkArchive, "_search", lambda arc, first, last: page(first, last))
    arc.load_listing(2025, 2025)
    assert page.calls == 1                             # the refresh was attempted and failed
    assert arc.has_year(2025) and arc.get(date(2025, 7, 1)) is not None and not arc.failed_years


def test_listing_page_down_without_cache_then_recovers(cfg, monkeypatch, tmp_path):
    from caiso_lmp.s3_bulk import BulkArchive

    page = ListingPage(up=False)
    monkeypatch.setattr(BulkArchive, "_search", lambda arc, first, last: page(first, last))
    arc = BulkArchive(cfg.aws, cfg.collection, tmp_path)
    arc.load_listing(2025, 2025)                       # does not raise
    assert not arc.has_year(2025) and 2025 in arc.failed_years
    assert not arc.ensure_year(2025, min_interval_s=0)
    page.up = True
    assert not arc.ensure_year(2025, min_interval_s=3600)  # throttled: no new request yet
    assert arc.ensure_year(2025, min_interval_s=0) and arc.get(date(2025, 3, 9)) is not None


def test_collector_defers_prices_while_listing_down(oasis_cfg, monkeypatch):
    from caiso_lmp.s3_bulk import BulkArchive

    oasis_cfg.collection.lmp_source = "s3"
    page = ListingPage(up=False)
    monkeypatch.setattr(BulkArchive, "_search", lambda arc, first, last: page(first, last))
    monkeypatch.setattr(collect_mod, "LISTING_RETRY_S", 0.0)

    def fake_download(arc, f, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(make_lmp_zip(f.day, ["A_7_N001", "B_LNODE1"]))
        return dest

    monkeypatch.setattr(BulkArchive, "download", fake_download)

    fake = FakeOasis()
    assert _collector(oasis_cfg, fake, monkeypatch).run() == EXIT_MORE   # listing down: prices wait
    m = mf.Manifest(oasis_cfg.data_dir / "state" / "manifest.sqlite")
    assert m.counts()["load"] == {"complete": 24}                        # OASIS data still collected
    assert m.counts()["lmp"] == {"pending": 365}
    assert m.conn.execute("SELECT MAX(attempts) FROM units WHERE kind='lmp'").fetchone()[0] == 0  # no attempts used
    m.close()

    page.up = True                                                       # listing page back
    assert _collector(oasis_cfg, fake, monkeypatch).run() == EXIT_DONE
    m = mf.Manifest(oasis_cfg.data_dir / "state" / "manifest.sqlite")
    assert m.counts()["lmp"] == {"complete": 365}
    assert m.conn.execute("SELECT COUNT(*) FROM units WHERE kind='lmp' AND source='s3'").fetchone()[0] == 365
    m.close()
