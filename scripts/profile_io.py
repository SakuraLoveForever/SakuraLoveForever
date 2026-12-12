"""Shared, dependency-free primitives for the independent profile collectors."""
from datetime import timedelta, timezone


SHANGHAI = timezone(timedelta(hours=8))


def number(value):
    if type(value) is not int or value < 0:
        raise ValueError("Expected a non-negative integer statistic")
    return value


def atomic_write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_text(contents, encoding="utf-8", newline="\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def duration(milliseconds):
    minutes = milliseconds // 60000
    return f"{minutes // 60}h {minutes % 60:02d}m"
