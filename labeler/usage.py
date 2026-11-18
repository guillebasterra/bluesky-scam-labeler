"""Free-tier safety for Stage 2: request pacing and a committed daily call counter.

- `RateLimiter` spaces API calls evenly so we stay under LLM_MAX_RPM.
- `DailyUsage` counts calls per model per quota day in cache/usage.json. The
  Gemini free tier resets daily quotas at midnight Pacific, so days are
  Pacific dates.
"""

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from zoneinfo import ZoneInfo

USAGE_FILE = Path("cache/usage.json")
QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")
DEFAULT_MAX_RPM = 10


def quota_day() -> str:
    """Today's date in the timezone where the free-tier daily quota resets."""
    return datetime.now(QUOTA_TIMEZONE).date().isoformat()


class RateLimiter:
    """Keep at least 60 / max_per_minute seconds between consecutive call starts.

    Even spacing is stricter than a sliding window, which is what we want on
    a free tier: never burst.
    """

    def __init__(
        self,
        max_per_minute: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if max_per_minute <= 0:
            raise ValueError("max_per_minute must be positive")
        self.max_per_minute = max_per_minute
        self.interval = 60.0 / max_per_minute
        self.clock = clock
        self.sleep = sleep
        self.last_start: Optional[float] = None

    def wait(self) -> float:
        """Block until the next call may start; returns seconds waited."""
        now = self.clock()
        waited = 0.0
        if self.last_start is not None:
            waited = max(0.0, self.last_start + self.interval - now)
            if waited:
                self.sleep(waited)
        self.last_start = now + waited
        return waited


class DailyUsage:
    """Persistent call counts: {"2026-11-18": {"gemini:gemini-3.5-flash-lite": 12}}."""

    def __init__(self, path: Path = USAGE_FILE, today: Callable[[], str] = quota_day):
        self.path = Path(path)
        self.today = today

    def read(self) -> dict:
        if not self.path.is_file():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def record(self, provider: str, model: str) -> int:
        """Count one call; returns today's count for this provider/model."""
        data = self.read()
        day = data.setdefault(self.today(), {})
        key = f"{provider}:{model}"
        day[key] = day.get(key, 0) + 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return day[key]

    def count(self, provider: str, model: str, day: Optional[str] = None) -> int:
        """Calls recorded for a provider/model on a day (default today)."""
        return self.read().get(day or self.today(), {}).get(f"{provider}:{model}", 0)
