from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any

from app.config import CHAT_DELAY_SEC, MAX_UTTERANCE_REWIND_SEC, PREVIEW_LEAD_SEC
from app.timeutil import format_timestamp

WINDOW_SEC = 10.0
LOOKBACK_WINDOWS = 18
MERGE_GAP_SEC = 40.0
INTERVAL_NEIGHBORS = 6
INTERVAL_MIN_RATIO = 1.3
# ひらがなにそろえてから照合する。
REACTION_RE = re.compile(
    r"(草|www+|わろた|笑|888+|きた+|うお+|すご|ないす|激あつ|ええ+|えー+|おお+|神|やば)"
)
# 文末の「w」「ww」。英単語の末尾（view など）は数えない。
TRAILING_LAUGH_RE = re.compile(r"(?<![a-z])w+[!！?？。、.…\s]*$")


def normalize_search_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "").casefold()
    chars: list[str] = []
    for char in normalized:
        code = ord(char)
        if 0x3041 <= code <= 0x3096:
            chars.append(chr(code + 0x60))
        else:
            chars.append(char)
    return "".join(chars)


def _reaction_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "").lower()
    return "".join(
        chr(ord(char) - 0x60) if 0x30A1 <= ord(char) <= 0x30F6 else char
        for char in normalized
    )


def is_reaction(text: str) -> bool:
    folded = _reaction_text(text)
    return bool(REACTION_RE.search(folded) or TRAILING_LAUGH_RE.search(folded))


def _window_index(t: float) -> int:
    return max(0, int(t // WINDOW_SEC))


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _dedupe_spam(chat: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    window_counts: dict[tuple[int, str], int] = defaultdict(int)
    for message in chat:
        text = str(message.get("text") or "")
        key = (_window_index(float(message["t"])), text)
        window_counts[key] += 1
        if not is_reaction(text) and window_counts[key] > 2:
            continue
        kept.append(message)
    return kept


def _chat_windows(chat: list[dict[str, Any]], duration: float) -> dict[int, dict[str, Any]]:
    windows: dict[int, dict[str, Any]] = {}
    last_index = _window_index(max(duration, 0))
    for index in range(last_index + 1):
        windows[index] = {"count": 0, "reactions": 0, "samples": []}
    for message in chat:
        index = _window_index(float(message["t"]))
        bucket = windows.setdefault(index, {"count": 0, "reactions": 0, "samples": []})
        bucket["count"] += 1
        if is_reaction(str(message.get("text") or "")):
            bucket["reactions"] += 1
        if len(bucket["samples"]) < 8:
            bucket["samples"].append(str(message.get("text") or ""))
    return windows


TIMELINE_BIN_CHOICES = (10, 15, 30, 60, 120, 180, 300, 600)
TIMELINE_MAX_BINS = 240


def _chat_span(chat: list[dict[str, Any]], duration: float | None) -> float:
    return max(float(duration or 0.0), max(float(item["t"]) for item in chat), 1.0)


def chat_timeline(
    chat: list[dict[str, Any]],
    duration: float | None,
    bin_sec: int | None = None,
) -> dict[str, Any]:
    if not chat:
        return {"bin_sec": 0, "bins": []}
    span = _chat_span(chat, duration)
    bin_sec = bin_sec or next(
        (size for size in TIMELINE_BIN_CHOICES if math.ceil(span / size) <= TIMELINE_MAX_BINS),
        TIMELINE_BIN_CHOICES[-1],
    )
    bins = [
        {"t": float(index * bin_sec), "count": 0, "reactions": 0}
        for index in range(math.ceil(span / bin_sec))
    ]
    for message in chat:
        index = min(len(bins) - 1, max(0, int(float(message["t"]) // bin_sec)))
        bins[index]["count"] += 1
        if is_reaction(str(message.get("text") or "")):
            bins[index]["reactions"] += 1
    return {"bin_sec": bin_sec, "bins": bins}


def _comment_clusters(comments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not comments:
        return []
    ordered = sorted(comments, key=lambda item: float(item["t"]))
    clusters: list[dict[str, Any]] = []
    current = {"times": [float(ordered[0]["t"])], "texts": [str(ordered[0].get("text") or "")]}
    for item in ordered[1:]:
        stamp = float(item["t"])
        if stamp - current["times"][-1] <= 20:
            current["times"].append(stamp)
            current["texts"].append(str(item.get("text") or ""))
        else:
            clusters.append(current)
            current = {"times": [stamp], "texts": [str(item.get("text") or "")]}
    clusters.append(current)
    return [cluster for cluster in clusters if len(cluster["times"]) >= 2]


def rewind_playback_start(start: float, transcript: list[dict[str, Any]]) -> float:
    start = float(start)
    rewound = start
    for segment in transcript:
        seg_start = float(segment["start"])
        seg_end = float(segment["end"])
        if seg_start < start < seg_end and (start - seg_start) <= MAX_UTTERANCE_REWIND_SEC:
            rewound = min(rewound, seg_start)
    return max(0.0, rewound)


def align_highlight_starts(
    highlights: list[dict[str, Any]],
    transcript: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    aligned = []
    for item in highlights:
        row = dict(item)
        start = rewind_playback_start(float(row.get("start") or 0.0), transcript)
        row["start"] = round(start, 2)
        if transcript:
            end = float(row.get("end") or start)
            row["transcript"] = _transcript_around(transcript, start - 10, end + 10)
        aligned.append(row)
    return aligned


def _transcript_around(transcript: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    snippets = []
    for segment in transcript:
        seg_start = float(segment["start"])
        seg_end = float(segment["end"])
        if seg_end < start or seg_start > end:
            continue
        snippets.append(
            {
                "start": seg_start,
                "end": seg_end,
                "text": segment.get("text") or "",
            }
        )
    return snippets


def _spike_candidates(chat: list[dict[str, Any]], duration: float) -> list[dict[str, Any]]:
    windows = _chat_windows(chat, duration)
    counts = [windows[index]["count"] for index in sorted(windows)]
    candidates: list[dict[str, Any]] = []

    for index, bucket in windows.items():
        start = index * WINDOW_SEC
        history = counts[max(0, index - LOOKBACK_WINDOWS) : index]
        baseline = _median(history) if history else 0.0
        count = bucket["count"]
        reactions = bucket["reactions"]
        spike = count >= max(6, baseline * 2.2) and count >= baseline + 4
        reaction_spike = reactions >= max(4, baseline + 2)
        if not spike and not reaction_spike:
            continue
        peak = max(0.0, start + WINDOW_SEC / 2.0 - CHAT_DELAY_SEC)
        reasons = []
        if spike:
            reasons.append(f"チャットが直前より急増（{count}件 / 平常 {baseline:.0f}件）")
        if reaction_spike:
            reasons.append(f"「草」「www」などの反応が集中（{reactions}件）")
        candidates.append(
            {
                "peak": peak,
                "score": (count / max(baseline, 1.0)) + reactions * 0.4,
                "reasons": reasons,
                "chat_samples": bucket["samples"],
            }
        )
    return candidates


def _interval_candidates(chat: list[dict[str, Any]], duration: float, bin_sec: int) -> list[dict[str, Any]]:
    """グラフと同じ区切りで、前後の区間より盛り上がった区間を探す。"""
    if not chat:
        return []
    groups: list[list[dict[str, Any]]] = [[] for _ in range(math.ceil(_chat_span(chat, duration) / bin_sec))]
    for message in chat:
        groups[min(len(groups) - 1, max(0, int(float(message["t"]) // bin_sec)))].append(message)
    counts = [len(group) for group in groups]
    reaction_counts = [sum(is_reaction(str(m.get("text") or "")) for m in group) for group in groups]

    def compare(values: list[int], index: int) -> tuple[float, float, bool]:
        around = values[max(0, index - INTERVAL_NEIGHBORS) : index]
        around += values[index + 1 : index + 1 + INTERVAL_NEIGHBORS]
        baseline = _median(around)
        excess = values[index] - baseline
        busy = values[index] >= baseline * INTERVAL_MIN_RATIO and excess >= max(4.0, 2 * math.sqrt(baseline))
        return baseline, max(0.0, excess) / math.sqrt(max(baseline, 1.0)), busy

    candidates: list[dict[str, Any]] = []
    for index, group in enumerate(groups):
        count, reactions = counts[index], reaction_counts[index]
        baseline, chat_score, busy = compare(counts, index)
        reaction_baseline, reaction_score, reaction_busy = compare(reaction_counts, index)
        busy = busy and count >= 6
        if not busy and not reaction_busy:
            continue
        moments: dict[int, list[str]] = defaultdict(list)
        for message in group:
            moments[_window_index(float(message["t"]))].append(str(message.get("text") or ""))
        busiest = max(moments, key=lambda key: len(moments[key]) + sum(map(is_reaction, moments[key])))
        reasons = []
        if busy:
            reasons.append(f"チャットが前後の区間より多い（{count}件 / 前後 {baseline:.0f}件）")
        if reaction_busy:
            reasons.append(f"「草」「www」などの反応が多い（{reactions}件 / 前後 {reaction_baseline:.0f}件）")
        candidates.append(
            {
                "peak": max(0.0, busiest * WINDOW_SEC + WINDOW_SEC / 2.0 - CHAT_DELAY_SEC),
                "score": chat_score + reaction_score,
                "reasons": reasons,
                "chat_samples": moments[busiest][:8],
            }
        )
    return candidates


def find_highlights(
    chat: list[dict[str, Any]],
    comments: list[dict[str, Any]],
    transcript: list[dict[str, Any]],
    duration: float | None,
    bin_sec: int | None = None,
) -> list[dict[str, Any]]:
    duration = float(duration or 0)
    if duration <= 0:
        times = [float(item["t"]) for item in chat] + [float(item["t"]) for item in comments]
        times += [float(item["end"]) for item in transcript]
        duration = max(times) if times else 0.0
    filtered_chat = _dedupe_spam(chat)
    if bin_sec:
        candidates = _interval_candidates(filtered_chat, duration, bin_sec)
    else:
        candidates = _spike_candidates(filtered_chat, duration)

    for cluster in _comment_clusters(comments):
        peak = sum(cluster["times"]) / len(cluster["times"])
        candidates.append(
            {
                "peak": peak,
                "score": 2.0 + len(cluster["times"]),
                "reasons": [f"通常コメントで時刻が {len(cluster['times'])} 回言及されています"],
                "chat_samples": [],
            }
        )

    candidates.sort(key=lambda item: item["peak"])
    merged: list[dict[str, Any]] = []
    for candidate in candidates:
        if merged and candidate["peak"] - merged[-1]["peak"] <= MERGE_GAP_SEC:
            current = merged[-1]
            if candidate["score"] > current["score"]:
                current["peak"] = candidate["peak"]
            current["score"] += candidate["score"]
            for reason in candidate["reasons"]:
                if reason not in current["reasons"]:
                    current["reasons"].append(reason)
            current["chat_samples"] = (current.get("chat_samples") or []) + (candidate.get("chat_samples") or [])
        else:
            merged.append(dict(candidate))

    highlights = []
    for index, item in enumerate(sorted(merged, key=lambda row: row["score"], reverse=True), start=1):
        peak = float(item["peak"])
        start = rewind_playback_start(max(0.0, peak - PREVIEW_LEAD_SEC), transcript)
        end = peak + 20.0
        if duration:
            end = min(duration, end)
        highlights.append(
            {
                "rank": index,
                "peak": round(peak, 2),
                "start": round(start, 2),
                "end": round(end, 2),
                "score": round(float(item["score"]), 2),
                "reasons": item["reasons"],
                "label": format_timestamp(peak),
                "chat_samples": item.get("chat_samples") or [],
                "transcript": _transcript_around(transcript, start - 10, end + 10),
            }
        )
    return highlights


def search_transcript(transcript: list[dict[str, Any]], queries: list[str]) -> list[dict[str, Any]]:
    needles = [normalize_search_text(query) for query in queries if normalize_search_text(query)]
    if not needles:
        return []
    hits = []
    for segment in transcript:
        haystack = normalize_search_text(str(segment.get("text") or ""))
        matched = []
        for query in queries:
            needle = normalize_search_text(query)
            if needle and needle in haystack:
                matched.append(query)
        if not matched:
            continue
        hits.append(
            {
                "start": float(segment["start"]),
                "end": float(segment["end"]),
                "text": segment.get("text") or "",
                "queries": matched,
                "label": format_timestamp(float(segment["start"])),
                "source": "transcript",
            }
        )
    hits.sort(key=lambda item: item["start"])
    return hits


def _matched_queries(text: str, queries: list[str]) -> list[str]:
    haystack = normalize_search_text(text)
    matched = []
    for query in queries:
        needle = normalize_search_text(query)
        if needle and needle in haystack:
            matched.append(query)
    return matched


def search_comments(comments: list[dict[str, Any]], queries: list[str]) -> list[dict[str, Any]]:
    if not any(normalize_search_text(query) for query in queries):
        return []
    hits = []
    for comment in comments:
        text = str(comment.get("text") or "")
        matched = _matched_queries(text, queries)
        if not matched:
            continue
        stamps = [float(stamp) for stamp in comment.get("timestamps") or []]
        start = stamps[0] if stamps else (float(comment["t"]) if comment.get("t") is not None else None)
        hits.append(
            {
                "start": start,
                "end": start,
                "text": text,
                "queries": matched,
                "label": format_timestamp(start) if start is not None else "時刻なし",
                "source": "comments",
            }
        )
    hits.sort(key=lambda item: (item["start"] is None, item["start"] or 0))
    return hits


def search_chat(messages: list[dict[str, Any]], queries: list[str]) -> list[dict[str, Any]]:
    if not any(normalize_search_text(query) for query in queries):
        return []
    hits = []
    for message in messages:
        text = str(message.get("text") or "")
        matched = _matched_queries(text, queries)
        if not matched:
            continue
        start = float(message["t"])
        hits.append(
            {
                "start": start,
                "end": start,
                "text": text,
                "queries": matched,
                "label": format_timestamp(start),
                "source": "chat",
            }
        )
    hits.sort(key=lambda item: item["start"])
    return hits


def split_queries(raw: str) -> list[str]:
    parts = re.split(r"[,、\n]+", raw or "")
    queries = [part.strip() for part in parts if part.strip()]
    return queries
