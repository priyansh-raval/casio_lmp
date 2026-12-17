"""CAISO OASIS client: polite pacing, payload classification and retries.

OASIS reports most failures inside an HTTP 200 response: an XML file with ERR_CODE inside the zip, or an
HTML "Acceptable Use Policy Violation" page when requests come too fast. Every payload is classified before
it is trusted.
"""

from __future__ import annotations

import io
import logging
import re
import threading
import time
import zipfile
from datetime import date, datetime

import requests
from tenacity import (before_sleep_log, retry, retry_if_exception_type, stop_after_attempt,
                      wait_random_exponential)

from .config import CollectionCfg
from .timeutil import day_bounds_utc, oasis_dt

log = logging.getLogger(__name__)

OASIS_URL = "https://oasis.caiso.com/oasisapi/SingleZip"
USER_AGENT = "caiso-lmp-research-collector/0.1 (+python-requests)"

RETRYABLE_ERR_CODES = {"1003", "1010", "1012", "1013", "1015"}  # busy / file being built / timeouts
NO_DATA_ERR_CODES = {"1000"}


class OasisError(Exception):
    """Base class."""


class RetryableError(OasisError):
    """Transient: rate limit, server busy, outage, truncated payload."""


class NoDataError(OasisError):
    """OASIS answered cleanly that there is no data for the selection."""


class RequestError(OasisError):
    """The request itself is wrong (bad parameters, range too long, ...). Retrying will not help."""


def classify_payload(status: int, content: bytes, headers: dict | None = None) -> bytes:
    """Return the zip bytes if they hold CSV data; otherwise raise the matching OasisError."""
    if status == 429 or status >= 500:
        raise RetryableError(f"HTTP {status}")
    if status >= 400:
        raise RequestError(f"HTTP {status}: {content[:200]!r}")
    head = content[:512].lower()
    if not content:
        raise RetryableError("empty response body")
    if b"acceptable use policy" in head or head.lstrip().startswith(b"<html"):
        raise RetryableError("rate limited (Acceptable Use Policy page)")
    if not content.startswith(b"PK"):
        raise RetryableError(f"response is not a zip: {content[:120]!r}")
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
        bad = zf.testzip()
    except zipfile.BadZipFile as e:
        raise RetryableError(f"corrupt zip: {e}") from None
    if bad is not None:
        raise RetryableError(f"zip CRC error in {bad}")
    names = zf.namelist()
    if not names:
        raise RetryableError("zip has no members")
    xmls = [n for n in names if n.lower().endswith(".xml")]
    if xmls and not any(n.lower().endswith(".csv") for n in names):
        text = zf.read(xmls[0]).decode("utf-8", "replace")
        code = (re.search(r"<(?:\w+:)?ERR_CODE>\s*(\d+)", text) or [None, "?"])[1]
        desc = (re.search(r"<(?:\w+:)?ERR_DESC>\s*([^<]*)", text) or [None, ""])[1].strip()
        msg = f"OASIS error {code}: {desc}"
        if code in NO_DATA_ERR_CODES:
            raise NoDataError(msg)
        if code in RETRYABLE_ERR_CODES:
            raise RetryableError(msg)
        raise RequestError(msg)
    return content


class OasisClient:
    """One sequential client. Enforces a minimum interval between requests (shared across threads)."""

    def __init__(self, cfg: CollectionCfg, session: requests.Session | None = None):
        self.cfg = cfg
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self._last = 0.0
        self._lock = threading.Lock()

        self.fetch = retry(
            retry=retry_if_exception_type((RetryableError, requests.ConnectionError, requests.Timeout,
                                           requests.exceptions.ChunkedEncodingError)),
            wait=wait_random_exponential(multiplier=cfg.backoff_multiplier_s, max=cfg.backoff_max_s),
            stop=stop_after_attempt(cfg.max_attempts),
            before_sleep=before_sleep_log(log, logging.WARNING),
            reraise=True,
        )(self._fetch_once)

    def _pace(self) -> None:
        with self._lock:
            wait = self.cfg.oasis_min_interval_s - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()

    def _fetch_once(self, params: dict) -> bytes:
        self._pace()
        try:
            r = self.session.get(OASIS_URL, params=params, timeout=self.cfg.request_timeout_s,
                                 allow_redirects=True)  # grp_type=ALL answers with a 302 to GroupZip
        finally:
            self._last = time.monotonic()
        if r.status_code == 429:
            ra = r.headers.get("Retry-After")
            if ra and ra.isdigit():
                time.sleep(min(int(ra), 600))
        return classify_payload(r.status_code, r.content, dict(r.headers))


# ---- query parameter builders ------------------------------------------------------------

def prc_lmp_all_nodes_params(day: date) -> dict:
    """All-node Day-Ahead LMP for one operating day (OASIS allows only one day per ALL request)."""
    s, e = day_bounds_utc(day)
    return {"queryname": "PRC_LMP", "market_run_id": "DAM", "version": "12", "resultformat": "6",
            "grp_type": "ALL", "startdatetime": oasis_dt(s), "enddatetime": oasis_dt(e)}


def prc_lmp_nodes_params(first: date, last: date, nodes: list[str]) -> dict:
    """Day-Ahead LMP for up to 10 named nodes over up to 31 days."""
    if not 1 <= len(nodes) <= 10:
        raise ValueError("OASIS accepts 1-10 named nodes per request")
    s, _ = day_bounds_utc(first)
    _, e = day_bounds_utc(last)
    return {"queryname": "PRC_LMP", "market_run_id": "DAM", "version": "12", "resultformat": "6",
            "node": ",".join(nodes), "startdatetime": oasis_dt(s), "enddatetime": oasis_dt(e)}


def sld_fcst_params(first: date, last: date, market_run_id: str) -> dict:
    """Hourly load by TAC area: market_run_id ACTUAL (actual load) or DAM (day-ahead forecast). <= 31 days."""
    s, _ = day_bounds_utc(first)
    _, e = day_bounds_utc(last)
    return {"queryname": "SLD_FCST", "market_run_id": market_run_id, "version": "1", "resultformat": "6",
            "startdatetime": oasis_dt(s), "enddatetime": oasis_dt(e)}


ATLAS_REPORTS: dict[str, dict] = {
    # report -> extra query parameters
    "ATL_PNODE": {"Pnode_type": "ALL"},
    "ATL_APNODE": {"APnode_type": "ALL"},
    "ATL_LDF": {},
    "ATL_TAC_AREA_MAP": {},
    "ATL_PNODE_MAP": {"pnode_id": "ALL"},
}


def atlas_params(report: str, day: date) -> dict:
    """Atlas reference report effective on `day` (a one-day window returns the rows in force then)."""
    s, e = day_bounds_utc(day)
    return {"queryname": report, "version": "1", "resultformat": "6",
            "startdatetime": oasis_dt(s), "enddatetime": oasis_dt(e), **ATLAS_REPORTS[report]}


def stamp(dt: datetime | None = None) -> str:
    return (dt or datetime.now()).strftime("%Y%m%d")
