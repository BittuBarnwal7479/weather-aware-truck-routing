"""Process-local, bounded, expiring cache for POST /api/heatmap/ responses.

- Entries expire after HEATMAP_CACHE_TTL_S (default 900 s = 15 min).
- At most HEATMAP_CACHE_MAX_ENTRIES entries (default 32); the least recently
  used entry is evicted first. Entries are stored as rendered JSON bytes
  (~0.2-0.6 MB each), so memory stays bounded.
- Concurrent identical requests share one computation ("single-flight"):
  followers wait for the leader and receive its outcome, including its error,
  instead of calling Open-Meteo again. Errors are never stored. A follower that
  waits longer than `wait_s` computes on its own.
- Only complete, successful results are stored (the caller decides; see
  heatmap_is_complete). Errors are never cached because they are exceptions.
- Process-local: cleared on restart and not shared between worker processes.
- Keys are SHA-256 hashes of request data; no credentials are involved
  (Open-Meteo needs no key) and nothing about the request is logged.
"""

import hashlib
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

from django.conf import settings

KEY_VERSION = 1  # bump when the heatmap response format or semantics change


def _canonical_float(value: float) -> str:
    return repr(float(value) + 0.0)  # shortest round-trip repr; -0.0 -> 0.0


def heatmap_cache_key(*, start_hour: datetime, load_lb: Decimal, lines, tolerance_deg: float,
                      forecast_horizon: datetime) -> str:
    """Deterministic key from everything that determines the response.

    - start_hour (departure rounded up to the UTC hour) rather than the raw
      departure: departures within the same hour produce identical responses.
    - load_lb as a normalized Decimal string (35000 == 35000.0).
    - every corridor coordinate and the tolerance, as round-trip floats.
    - the 16-day forecast horizon, which decides which hours are out of range.
    """
    canonical = {
        'v': KEY_VERSION,
        'start_hour': start_hour.astimezone(UTC).isoformat(),
        'load_lb': format(Decimal(load_lb).normalize(), 'f'),
        'corridor': [[[_canonical_float(lon), _canonical_float(lat)] for lon, lat in line] for line in lines],
        'tolerance_deg': _canonical_float(tolerance_deg),
        'forecast_horizon': forecast_horizon.astimezone(UTC).isoformat(),
    }
    digest = hashlib.sha256(json.dumps(canonical, separators=(',', ':'), sort_keys=True).encode()).hexdigest()
    return f'heatmap:v{KEY_VERSION}:{digest}'


class BoundedTTLCache:
    """Thread-safe LRU cache with per-entry expiry and single-flight computation."""

    def __init__(self, ttl_s: float, max_entries: int, wait_s: float = 60.0,
                 clock: Callable[[], float] = time.monotonic):
        if max_entries < 1 or ttl_s <= 0:
            raise ValueError('ttl_s must be > 0 and max_entries >= 1')
        self.ttl_s = ttl_s
        self.max_entries = max_entries
        self.wait_s = wait_s
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._inflight: dict[str, _Flight] = {}

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def _get_fresh(self, key: str) -> bytes | None:
        # Caller holds the lock.
        item = self._entries.get(key)
        if item is None:
            return None
        expires_at, value = item
        if self._clock() >= expires_at:
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return value

    def _store(self, key: str, value: bytes) -> None:
        # Caller holds the lock.
        self._entries[key] = (self._clock() + self.ttl_s, value)
        self._entries.move_to_end(key)
        # Drop expired entries first, then least recently used ones.
        now = self._clock()
        for k in [k for k, (exp, _) in self._entries.items() if exp <= now]:
            del self._entries[k]
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def get_or_compute(self, key: str, compute: Callable[[], tuple[bytes, bool]]) -> tuple[bytes, str]:
        """Return (value, status) where status is 'hit', 'shared' or 'miss'.

        `compute` returns (value, cacheable). Exceptions propagate and are
        never cached. Requests that arrive while an identical one is running
        receive that request's outcome (value or the same error) instead of
        calling upstream again; only a waiter that gives up after `wait_s`
        computes on its own. The in-flight slot is always released.
        """
        with self._lock:
            cached = self._get_fresh(key)
            if cached is not None:
                return cached, 'hit'
            flight = self._inflight.get(key)
            leader = flight is None
            if leader:
                flight = self._inflight[key] = _Flight()

        if not leader:
            if flight.done.wait(self.wait_s):
                if flight.error is not None:
                    raise flight.error
                return flight.value, 'shared'
            # The running request is taking too long: compute independently.
            value, cacheable = compute()
            if cacheable:
                with self._lock:
                    self._store(key, value)
            return value, 'miss'

        try:
            value, cacheable = compute()
            flight.value = value
            if cacheable:
                with self._lock:
                    self._store(key, value)
            return value, 'miss'
        except BaseException as exc:
            flight.error = exc
            raise
        finally:
            with self._lock:
                if self._inflight.get(key) is flight:
                    del self._inflight[key]
            flight.done.set()

    def inflight_count(self) -> int:
        with self._lock:
            return len(self._inflight)


class _Flight:
    """Outcome of one in-progress computation, shared with identical waiters."""

    def __init__(self):
        self.done = threading.Event()
        self.value: bytes | None = None
        self.error: BaseException | None = None


_cache: BoundedTTLCache | None = None
_cache_lock = threading.Lock()


def get_heatmap_cache() -> BoundedTTLCache:
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache = BoundedTTLCache(
                ttl_s=settings.HEATMAP_CACHE_TTL_S,
                max_entries=settings.HEATMAP_CACHE_MAX_ENTRIES,
            )
        return _cache


def heatmap_is_complete(heatmap) -> bool:
    """True if every in-range hour has a value for every variable in every cell.

    Hours beyond the 16-day range are expected to be null and do not make a
    response incomplete; any other null means Open-Meteo omitted data, so the
    response is served but not cached.
    """
    in_range = [i for i, beyond in enumerate(heatmap.beyond_forecast_range) if not beyond]
    return all(
        cell.values[name][i] is not None
        for cell in heatmap.cells
        for name in cell.values
        for i in in_range
    )
