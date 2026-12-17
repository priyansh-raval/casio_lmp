"""Daily run window, signal handling and memory guard: decides when the collector must stop starting new work."""

from __future__ import annotations

import logging
import os
import signal
import threading
from datetime import datetime, timedelta

from .config import Config, WindowCfg

log = logging.getLogger(__name__)


def window_bounds(now: datetime, w: WindowCfg) -> tuple[datetime, datetime] | None:
    """Return (start, end) of the window containing `now`, or None if `now` is outside the window."""
    local = now.astimezone(w.tz)
    st, en = w.start_time, w.end_time
    today = local.date()
    if st == en:  # 24-hour window
        start = datetime.combine(today, st, w.tz)
        if start > local:
            start -= timedelta(days=1)
        return start, start + timedelta(days=1)
    if st < en:  # same-day window, e.g. 08:00-17:00
        start = datetime.combine(today, st, w.tz)
        end = datetime.combine(today, en, w.tz)
        return (start, end) if start <= local < end else None
    # overnight window, e.g. 20:00-06:00
    if local.time() >= st:
        start = datetime.combine(today, st, w.tz)
        return start, datetime.combine(today + timedelta(days=1), en, w.tz)
    if local.time() < en:
        return (datetime.combine(today - timedelta(days=1), st, w.tz),
                datetime.combine(today, en, w.tz))
    return None


def in_window(now: datetime, w: WindowCfg) -> bool:
    if not w.enabled:
        return True
    b = window_bounds(now, w)
    return b is not None and now < b[1] - timedelta(minutes=w.stop_margin_minutes)


def next_window_start(now: datetime, w: WindowCfg) -> datetime:
    """Start of the next window (or `now` if currently inside a usable window)."""
    if in_window(now, w):
        return now
    local = now.astimezone(w.tz)
    cand = datetime.combine(local.date(), w.start_time, w.tz)
    if cand <= local:
        cand += timedelta(days=1)
    return cand


def slurm_memory_limit_mb() -> int:
    """Memory granted to this job by SLURM, in MB (0 if unknown)."""
    for var in ("SLURM_MEM_PER_NODE",):
        v = os.environ.get(var)
        if v and v.isdigit():
            return int(v)
    per_cpu, cpus = os.environ.get("SLURM_MEM_PER_CPU"), os.environ.get("SLURM_CPUS_PER_TASK")
    if per_cpu and per_cpu.isdigit() and cpus and cpus.isdigit():
        return int(per_cpu) * int(cpus)
    return 0


class StopController:
    """Collects every reason to stop: signals from SLURM, end of the run window, memory pressure."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._event = threading.Event()
        self.reason: str | None = None
        limit = slurm_memory_limit_mb() or cfg.resources.memory_limit_mb
        self.mem_limit_mb = limit * cfg.resources.memory_limit_fraction if limit else 0.0

    def install_signal_handlers(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGUSR1, signal.SIGINT):
            signal.signal(sig, self._on_signal)

    def _on_signal(self, signum, _frame) -> None:
        self.request_stop(f"signal {signal.Signals(signum).name}")

    def request_stop(self, reason: str) -> None:
        if not self._event.is_set():
            self.reason = reason
            log.warning("Stop requested: %s (finishing the current unit, then exiting)", reason)
        self._event.set()

    def rss_mb(self) -> float:
        import psutil

        return psutil.Process().memory_info().rss / 1e6

    def should_stop(self) -> bool:
        if self._event.is_set():
            return True
        now = datetime.now().astimezone()
        if not in_window(now, self.cfg.window):
            self.request_stop("outside the configured run window")
            return True
        if self.mem_limit_mb:
            rss = self.rss_mb()
            if rss > self.mem_limit_mb:
                self.request_stop(f"memory {rss:.0f} MB above guard {self.mem_limit_mb:.0f} MB")
                return True
        return False

    def sleep(self, seconds: float) -> bool:
        """Interruptible sleep. Returns True if a stop was requested meanwhile."""
        deadline = datetime.now().timestamp() + seconds
        while (left := deadline - datetime.now().timestamp()) > 0:
            if self._event.wait(min(left, 30)):
                return True
            if self.should_stop():
                return True
        return self._event.is_set()
