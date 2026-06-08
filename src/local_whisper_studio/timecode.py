from __future__ import annotations


def format_timestamp(seconds: float | int | None, always_hours: bool = False) -> str:
    if seconds is None:
        seconds = 0
    seconds = max(float(seconds), 0.0)
    millis = int(round((seconds - int(seconds)) * 1000))
    whole = int(seconds)
    if millis == 1000:
        whole += 1
        millis = 0
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    if always_hours or hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"
    return f"{minutes:02d}:{secs:02d}.{millis:03d}"


def format_range(start: float | int | None, end: float | int | None) -> str:
    return f"{format_timestamp(start)} → {format_timestamp(end)}"
