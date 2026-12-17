"""Unit tests: time handling, run window, payload classification, parsing, validation, manifest."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from caiso_lmp import manifest as mf
from caiso_lmp.config import WindowCfg
from caiso_lmp.oasis import NoDataError, RequestError, RetryableError, classify_payload
from caiso_lmp.parse import parse_load_zip, parse_lmp_zip
from caiso_lmp.timeutil import caiso_hour_label, hour_starts_utc, hours_in_day, utc_hour_id
from caiso_lmp.validate import ValidationError, validate_lmp_day
from caiso_lmp.window import in_window, next_window_start

from .conftest import make_error_zip, make_load_zip, make_lmp_zip

ET = ZoneInfo("America/New_York")


# ---- time ------------------------------------------------------------------------------------------
def test_hours_per_operating_day():
    assert hours_in_day(date(2025, 3, 9)) == 23   # spring forward
    assert hours_in_day(date(2025, 11, 2)) == 25  # fall back
    assert hours_in_day(date(2025, 7, 1)) == 24


def test_caiso_hour_labels_on_dst_days():
    spring = [caiso_hour_label(h)[1] for h in hour_starts_utc(date(2025, 3, 9))]
    assert spring == [1, 2] + list(range(4, 25))          # HE3 skipped
    fall = [caiso_hour_label(h)[1] for h in hour_starts_utc(date(2025, 11, 2))]
    assert fall == [1, 2, 25] + list(range(3, 25))        # repeated hour labelled 25, in time order
    first = hour_starts_utc(date(2025, 7, 1))[0]
    assert first.hour == 7 and utc_hour_id(first) == 2025070107  # PDT midnight = 07:00 UTC


# ---- window ------------------------------------------------------------------------------------------
def test_overnight_window():
    w = WindowCfg(start="20:00", end="06:00", timezone="America/New_York", stop_margin_minutes=10)
    assert in_window(datetime(2026, 1, 5, 21, 0, tzinfo=ET), w)
    assert in_window(datetime(2026, 1, 6, 5, 40, tzinfo=ET), w)
    assert not in_window(datetime(2026, 1, 6, 5, 55, tzinfo=ET), w)   # inside the stop margin
    assert not in_window(datetime(2026, 1, 6, 12, 0, tzinfo=ET), w)
    nxt = next_window_start(datetime(2026, 1, 6, 12, 0, tzinfo=ET), w)
    assert nxt == datetime(2026, 1, 6, 20, 0, tzinfo=ET)
    nxt = next_window_start(datetime(2026, 1, 6, 5, 55, tzinfo=ET), w)
    assert nxt == datetime(2026, 1, 6, 20, 0, tzinfo=ET)


def test_default_daytime_window():
    w = WindowCfg()  # project default: 08:00-18:00 America/New_York, 10-minute stop margin
    assert (w.start, w.end, w.timezone) == ("08:00", "18:00", "America/New_York")
    assert not in_window(datetime(2026, 1, 6, 7, 59, tzinfo=ET), w)
    assert in_window(datetime(2026, 1, 6, 8, 0, tzinfo=ET), w)
    assert in_window(datetime(2026, 1, 6, 17, 49, tzinfo=ET), w)
    assert not in_window(datetime(2026, 1, 6, 17, 55, tzinfo=ET), w)   # inside the stop margin
    assert not in_window(datetime(2026, 1, 6, 22, 0, tzinfo=ET), w)
    assert next_window_start(datetime(2026, 1, 6, 17, 55, tzinfo=ET), w) == datetime(2026, 1, 7, 8, 0, tzinfo=ET)


# ---- payload classification -----------------------------------------------------------------------------
def test_classify_payloads():
    good = make_lmp_zip(date(2025, 7, 1), ["A"])
    assert classify_payload(200, good) == good
    with pytest.raises(NoDataError):
        classify_payload(200, make_error_zip("1000", "No data returned for the specified selection"))
    with pytest.raises(RetryableError):
        classify_payload(200, make_error_zip("1015", "group zip is being built"))
    with pytest.raises(RequestError):
        classify_payload(200, make_error_zip("1004", "date range exceeds 31 days"))
    with pytest.raises(RetryableError):
        classify_payload(200, b"<html><body><p>CAISO Acceptable Use Policy Violation.</p></body></html>")
    with pytest.raises(RetryableError):
        classify_payload(503, b"")
    with pytest.raises(RetryableError):
        classify_payload(200, good[: len(good) // 2])  # truncated zip


# ---- parsing + validation --------------------------------------------------------------------------------
@pytest.mark.parametrize("group_zip", [True, False])
def test_parse_lmp_both_layouts(group_zip):
    day = date(2025, 11, 2)
    df, st = parse_lmp_zip(make_lmp_zip(day, ["A_7_N001", "B_7_N002"], group_zip=group_zip))
    assert df.height == 2 * 25
    assert st["components_present"] == ["lmp", "energy", "congestion", "loss", "ghg"]
    stats = validate_lmp_day(df, day, st["components_present"])
    assert stats["hours"] == 25 and stats["identity_fail_rows"] == 0
    assert df["interval_start_utc"].is_sorted()


def test_validation_rejects_incomplete_day():
    day = date(2025, 7, 1)
    df, st = parse_lmp_zip(make_lmp_zip(day, ["A"]))
    with pytest.raises(ValidationError):
        validate_lmp_day(df.head(20), day, st["components_present"])


def test_validation_rejects_bad_component_sum():
    import polars as pl

    day = date(2025, 7, 1)
    df, st = parse_lmp_zip(make_lmp_zip(day, ["A"]))
    with pytest.raises(ValidationError):
        validate_lmp_day(df.with_columns(pl.col("lmp") + 5), day, st["components_present"])


def test_parse_load():
    days = [date(2025, 7, 1), date(2025, 7, 2)]
    df, st = parse_load_zip(make_load_zip(days, "ACTUAL", {"CA ISO-TAC": 25000, "PGE-TAC": 10000}))
    assert df.height == 2 * 24 * 2 and set(df["tac_area"]) == {"CA ISO-TAC", "PGE-TAC"}


# ---- manifest ------------------------------------------------------------------------------------------
def test_manifest_seed_idempotent_and_recovery(tmp_path):
    m = mf.Manifest(tmp_path / "m.sqlite")
    units = [("lmp", "2025-07-01", "2025-07-01", "2025-07-01"), ("lmp", "2025-07-02", "2025-07-02", "2025-07-02")]
    assert m.seed(units) == 2 and m.seed(units) == 0
    m.mark_running("lmp", "2025-07-01")
    assert m.recover() == 1                       # killed process -> back to pending
    todo = m.todo("lmp", 3, "2025-01-01", "2025-12-31")
    assert [u.key for u in todo] == ["2025-07-01", "2025-07-02"]
    m.mark_running("lmp", "2025-07-01")
    m.mark_done("lmp", "2025-07-01", mf.COMPLETE, rows=10)
    for _ in range(3):
        m.mark_running("lmp", "2025-07-02")
        status = m.mark_failed("lmp", "2025-07-02", "boom", max_unit_attempts=3)
    assert status == mf.FAILED_PERMANENT
    assert m.remaining("2025-01-01", "2025-12-31") == 0
