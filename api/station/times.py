"""Times are written in UTC, in whole seconds."""

from datetime import UTC, datetime

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now() -> datetime:
    return datetime.now(UTC)


def text_of(time: datetime) -> str:
    return time.astimezone(UTC).strftime(FORMAT)


def time_of(text: str) -> datetime:
    return datetime.strptime(text, FORMAT).replace(tzinfo=UTC)
