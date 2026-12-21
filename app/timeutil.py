from __future__ import annotations

import re

HMS_RE = re.compile(r"(?<!\d)(\d{1,2}):([0-5]\d):([0-5]\d)(?!\d)")
MS_RE = re.compile(r"(?<!\d)(\d{1,3}):([0-5]\d)(?!\d)")


def parse_timestamp(value: str) -> float:
    text = value.strip()
    hms = HMS_RE.fullmatch(text)
    if hms:
        hours, minutes, seconds = (int(part) for part in hms.groups())
        return float(hours * 3600 + minutes * 60 + seconds)
    ms = MS_RE.fullmatch(text)
    if ms:
        minutes, seconds = (int(part) for part in ms.groups())
        return float(minutes * 60 + seconds)
    raise ValueError(f"時刻として読めません: {value}")


def extract_comment_timestamps(text: str) -> list[float]:
    if not text:
        return []
    occupied: list[tuple[int, int]] = []
    found: list[tuple[int, float]] = []
    for match in HMS_RE.finditer(text):
        hours, minutes, seconds = (int(part) for part in match.groups())
        found.append((match.start(), float(hours * 3600 + minutes * 60 + seconds)))
        occupied.append((match.start(), match.end()))
    for match in MS_RE.finditer(text):
        if any(start <= match.start() < end or start < match.end() <= end for start, end in occupied):
            continue
        minutes, seconds = (int(part) for part in match.groups())
        found.append((match.start(), float(minutes * 60 + seconds)))
    found.sort(key=lambda item: item[0])
    unique: list[float] = []
    for _, seconds in found:
        if seconds not in unique:
            unique.append(seconds)
    return unique


def format_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"
