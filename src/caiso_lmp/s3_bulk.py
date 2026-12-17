"""CAISO Historical OASIS Data Downloader (requester-pays S3 bucket, one all-node zip per operating day).

Listing uses CAISO's public search endpoint (no credentials). Downloading needs AWS credentials and
RequestPayer=requester; transfer charges go to your AWS account.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import requests
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_random_exponential

from .config import AwsCfg, CollectionCfg
from .storage import atomic_write_bytes, commit_tmp, tmp_path_for

log = logging.getLogger(__name__)

_DAY_RE = re.compile(r"^(\d{8})_(\d{8})_")


@dataclass(frozen=True)
class BulkFile:
    day: date
    key: str
    size: int
    last_modified: str
    file_name: str


def parse_listing(items: list[dict]) -> dict[date, BulkFile]:
    """Map operating day -> file. If a day has several files, keep the most recently modified one."""
    out: dict[date, BulkFile] = {}
    for it in items:
        name = it.get("fileName") or it["key"].rsplit("/", 1)[-1]
        m = _DAY_RE.match(name)
        if not m or m.group(1) != m.group(2) or "_v12_csv" not in name:
            continue
        d = datetime.strptime(m.group(1), "%Y%m%d").date()
        f = BulkFile(d, it["key"], int(it.get("size") or 0), str(it.get("lastModified") or ""), name)
        prev = out.get(d)
        if prev is None or _lm(f.last_modified) > _lm(prev.last_modified):
            if prev is not None:
                log.warning("Two archive files for %s; using %s", d, f.key)
            out[d] = f
    return out


def _lm(s: str) -> datetime:
    try:
        return datetime.strptime(s, "%d-%b-%Y %H:%M:%S")
    except ValueError:
        return datetime.min


class BulkArchive:
    def __init__(self, aws: AwsCfg, coll: CollectionCfg, cache_dir: Path):
        self.aws = aws
        self.coll = coll
        self.cache_dir = cache_dir
        self._s3 = None
        self._listing: dict[date, BulkFile] = {}
        self.loaded_years: set[int] = set()
        self.failed_years: dict[int, str] = {}
        self._last_try: dict[int, float] = {}

    # ---- listing (public) ------------------------------------------------------------------
    def _search(self, first: date, last: date) -> list[dict]:
        @retry(retry=retry_if_exception_type((requests.RequestException, ValueError)),
               wait=wait_random_exponential(multiplier=self.coll.backoff_multiplier_s, max=self.coll.backoff_max_s),
               stop=stop_after_attempt(self.coll.max_attempts), reraise=True)
        def go() -> list[dict]:
            r = requests.get(self.aws.search_url, timeout=self.coll.request_timeout_s,
                             params={"prefix": self.aws.s3_prefix, "startDate": first.isoformat(),
                                     "endDate": last.isoformat()})
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, list):
                raise ValueError(f"unexpected search response: {str(data)[:200]}")
            return data
        return go()

    def _cache_path(self, year: int) -> Path:
        return self.cache_dir / f"s3_listing_{self.aws.s3_prefix}_{year}.json"

    def _load_year(self, year: int, refresh: bool = False) -> None:
        """Load one year's listing. Re-query CAISO when the cache is missing, forced, or (for the two most recent
        years) older than a day. If CAISO's listing page is down, fall back to any cached copy; raise only when
        there is no cached copy at all."""
        cache = self._cache_path(year)
        stale = year >= date.today().year - 1 and cache.exists() and _age_days(cache) > 1
        if refresh or not cache.exists() or stale:
            try:
                items = self._search(date(year, 1, 1), date(year, 12, 31))
                atomic_write_bytes(cache, json.dumps(items).encode())
                log.info("Archive listing %s: %d files", year, len(items))
            except Exception as e:
                if not cache.exists():
                    raise
                log.warning("Archive listing page unavailable for %s (%s: %s); using the cached listing from %.1f "
                            "days ago", year, type(e).__name__, e, _age_days(cache))
        self._listing.update(parse_listing(json.loads(cache.read_text())))
        self.loaded_years.add(year)
        self.failed_years.pop(year, None)

    def load_listing(self, start_year: int, end_year: int, refresh: bool = False) -> dict[date, BulkFile]:
        """Archive listing for the year range, cached per year under state/. Years whose listing cannot be loaded
        (page down and nothing cached) are recorded in failed_years instead of raising; retry them with
        ensure_year()."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        for y in range(start_year, end_year + 1):
            try:
                self._load_year(y, refresh)
            except Exception as e:
                self.failed_years[y] = f"{type(e).__name__}: {e}"
                log.error("Archive listing for %s unavailable and not cached: %s", y, self.failed_years[y])
        return self._listing

    def has_year(self, year: int) -> bool:
        return year in self.loaded_years

    def ensure_year(self, year: int, min_interval_s: float = 300.0) -> bool:
        """Retry loading a year's listing, at most once per min_interval_s. Returns True once it is loaded."""
        if year in self.loaded_years:
            return True
        now = time.monotonic()
        if now - self._last_try.get(year, float("-inf")) < min_interval_s:
            return False
        self._last_try[year] = now
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._load_year(year)
            log.info("Archive listing for %s is available again", year)
            return True
        except Exception as e:
            self.failed_years[year] = f"{type(e).__name__}: {e}"
            log.warning("Archive listing for %s still unavailable: %s", year, self.failed_years[year])
            return False

    def get(self, day: date) -> BulkFile | None:
        return self._listing.get(day)

    # ---- download (needs AWS credentials) -----------------------------------------------------
    def _client(self):
        if self._s3 is None:
            try:
                import boto3
                from botocore.config import Config as BotoConfig
            except ImportError as e:
                raise RuntimeError("boto3 is not installed; install the 'aws' extra (uv sync --extra aws)") from e
            session = boto3.Session(profile_name=self.aws.profile or None)
            self._s3 = session.client("s3", region_name=self.aws.region, config=BotoConfig(
                retries={"mode": "standard", "max_attempts": self.coll.max_attempts},
                connect_timeout=60, read_timeout=self.coll.request_timeout_s))
        return self._s3

    def download(self, f: BulkFile, dest: Path) -> Path:
        """Download one daily zip to `dest` atomically and check its size against the listing."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = tmp_path_for(dest)
        self._client().download_file(self.aws.bucket, f.key, str(tmp),
                                     ExtraArgs={"RequestPayer": "requester"})
        size = tmp.stat().st_size
        if f.size and size != f.size:
            tmp.unlink(missing_ok=True)
            raise OSError(f"size mismatch for {f.key}: got {size}, listing says {f.size}")
        commit_tmp(tmp, dest)
        return dest

    def credentials_available(self) -> bool:
        try:
            return self._client()._request_signer._credentials is not None  # noqa: SLF001
        except Exception:
            return False


def _age_days(p: Path) -> float:
    return (datetime.now() - datetime.fromtimestamp(p.stat().st_mtime)) / timedelta(days=1)
