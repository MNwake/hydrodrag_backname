from datetime import datetime, timezone

def utcnow() -> datetime:
    """
        Always return timezone-aware UTC datetime.
        Do NOT strip tzinfo — comparisons depend on this.
        """
    return datetime.now(timezone.utc)


def coerce_utc_aware(dt: datetime | None) -> datetime | None:
    """Normalize datetimes from MongoDB (often naive UTC) for safe comparison."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)