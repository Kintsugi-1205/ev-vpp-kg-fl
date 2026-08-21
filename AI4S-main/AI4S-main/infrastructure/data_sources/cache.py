"""In-memory cache for carbon data with TTL.

Thread-safe via threading.Lock (M7 fix).
"""

import logging
import threading
from datetime import datetime, timedelta
from typing import Optional

from infrastructure.data_sources.types import RealTimeCarbonResult

logger = logging.getLogger(__name__)


class CarbonDataCache:
    """Thread-safe in-memory cache for carbon data with TTL."""

    def __init__(self, ttl_seconds: int = 300):
        self._cache: dict[str, tuple[datetime, RealTimeCarbonResult]] = {}
        self._ttl = timedelta(seconds=ttl_seconds)
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[RealTimeCarbonResult]:
        """Get cached result if still valid."""
        with self._lock:
            if key in self._cache:
                timestamp, result = self._cache[key]
                if datetime.now() - timestamp < self._ttl:
                    return result
                else:
                    del self._cache[key]
        return None

    def set(self, key: str, result: RealTimeCarbonResult):
        """Cache a result."""
        with self._lock:
            self._cache[key] = (datetime.now(), result)

    def clear(self):
        """Clear all cached data."""
        with self._lock:
            self._cache.clear()


# Global cache instance (5-minute TTL)
_global_cache = CarbonDataCache(ttl_seconds=300)
