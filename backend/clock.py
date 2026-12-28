"""UTC wall clock for gateway and node. Keep wire precision at each call site."""
from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)
