from app.highlights import (
    CHAT_DELAY_SEC,
    chat_timeline,
    find_highlights,
    normalize_search_text,
    search_transcript,
)


def _chat_burst(start, count, text="hello"):
    return [{"t": start + i * 0.2, "text": text} for i in range(count)]


def test_opening_reaction_burst_is_detected_without_prior_baseline():
    chat = _chat_burst(8, 12, "草")
    highlights = find_highlights(chat=chat, comments=[], transcript=[], duration=20)
    assert highlights
    assert highlights[0]["peak"] < 8


def test_chat_spike_creates_highlight_before_reaction():
    chat = []
    for t in range(0, 180, 10):
        chat.extend(_chat_burst(t, 2, "こんにちは"))
    chat.extend(_chat_burst(120, 20, "草"))
    highlights = find_highlights(chat=chat, comments=[], transcript=[], duration=180)
    assert highlights
    top = highlights[0]
    assert top["peak"] < 120
    assert abs(top["peak"] - (120 - CHAT_DELAY_SEC)) < 12
    assert any("チャット" in reason or "反応" in reason for reason in top["reasons"])


def test_nearby_peaks_are_merged():
    chat = []
    for t in range(0, 200, 10):
        chat.extend(_chat_burst(t, 2, "ok"))
    chat.extend(_chat_burst(80, 18, "www"))
    chat.extend(_chat_burst(95, 18, "8888"))
    highlights = find_highlights(chat=chat, comments=[], transcript=[], duration=200)
    peaks = [h["peak"] for h in highlights]
    close = [p for p in peaks if 60 <= p <= 110]
    assert len(close) == 1


def test_comment_timestamp_cluster_becomes_candidate():
    comments = [
        {"t": 300.0, "text": "5:00 ここ"},
        {"t": 305.0, "text": "5:02 すき"},
        {"t": 900.0, "text": "15:00 一回だけ"},
    ]
    highlights = find_highlights(chat=[], comments=comments, transcript=[], duration=1000)
    assert any(abs(h["peak"] - 300) < 15 for h in highlights)
    assert all("コメント" in " ".join(h["reasons"]) or h["peak"] < 400 for h in highlights)


def test_repeated_identical_chat_does_not_dominate():
    chat = [{"t": 50 + i * 0.05, "text": "同じ連投"} for i in range(40)]
    chat.extend(_chat_burst(10, 2, "通常"))
    highlights = find_highlights(chat=chat, comments=[], transcript=[], duration=80)
    spam_peaks = [h for h in highlights if 45 <= h["peak"] <= 60]
    assert spam_peaks == []


def test_normalize_handles_width_case_and_kana():
    assert normalize_search_text("ＡＢＣ") == normalize_search_text("abc")
    assert normalize_search_text("さくら") == normalize_search_text("サクラ")


def test_keyword_search_returns_all_hits_outside_ranking():
    transcript = [
        {"start": 10.0, "end": 14.0, "text": "今日は普通の雑談です"},
        {"start": 400.0, "end": 406.0, "text": "ここでサクラさんが来た"},
        {"start": 800.0, "end": 805.0, "text": "またさくらさんの話"},
    ]
    hits = search_transcript(transcript, ["サクラ", "さくら"])
    assert [h["start"] for h in hits] == [400.0, 800.0]


def test_keyword_search_matches_fullwidth_query():
    transcript = [{"start": 12.0, "end": 15.0, "text": "Boss戦が始まる"}]
    hits = search_transcript(transcript, ["ＢＯＳＳ"])
    assert len(hits) == 1
    assert hits[0]["start"] == 12.0


def test_highlight_playback_rewinds_to_sentence_start():
    chat = []
    for t in range(0, 180, 10):
        chat.extend(_chat_burst(t, 2, "こんにちは"))
    chat.extend(_chat_burst(120, 20, "草"))
    transcript = [{"start": 99.0, "end": 105.5, "text": "ここが見どころの発言です"}]
    highlights = find_highlights(chat=chat, comments=[], transcript=transcript, duration=180)
    assert highlights
    top = highlights[0]
    assert top["start"] == 99.0
    assert top["start"] < top["peak"]


def test_highlight_playback_does_not_rewind_across_a_broken_long_segment():
    chat = []
    for t in range(0, 180, 10):
        chat.extend(_chat_burst(t, 2, "こんにちは"))
    chat.extend(_chat_burst(140, 20, "草"))
    transcript = [{"start": 0.18, "end": 129.16, "text": "が入ってない"}]
    highlights = find_highlights(chat=chat, comments=[], transcript=transcript, duration=180)
    assert highlights
    top = next(item for item in highlights if item["peak"] > 100)
    assert top["start"] > 100
    assert top["start"] == max(0.0, top["peak"] - 15)


def test_chat_timeline_counts_messages_per_bin():
    chat = [
        {"t": 0.0, "text": "hello"},
        {"t": 5.0, "text": "こんばんは"},
        {"t": 20.0, "text": "草"},
    ]
    timeline = chat_timeline(chat, 3600.0)
    assert timeline["bin_sec"] == 15
    assert len(timeline["bins"]) == 240
    assert timeline["bins"][0] == {"t": 0.0, "count": 2, "reactions": 0}
    assert timeline["bins"][1] == {"t": 15.0, "count": 1, "reactions": 1}


def test_chat_timeline_counts_warota_as_reaction():
    chat = [
        {"t": 1.0, "text": "わろた"},
        {"t": 2.0, "text": "ワロタ"},
        {"t": 3.0, "text": "こんばんは"},
    ]
    timeline = chat_timeline(chat, 60.0)
    assert timeline["bins"][0] == {"t": 0.0, "count": 3, "reactions": 2}


def test_reactions_cover_kana_variants_and_short_laughs():
    from app.highlights import is_reaction

    reactions = [
        "激アツ", "激あつ", "ないすー！", "ﾅｲｽ", "ナイス", "ウオオオ", "うおおお", "オオオオ",
        "おおおおお", "草", "ワロタ", "www", "w", "ww", "ｗｗ", "タスキがww", "のにw", "すごいw!",
    ]
    not_reactions = ["view", "show", "こんばんは", "hello", "wow"]
    assert [text for text in reactions if not is_reaction(text)] == []
    assert [text for text in not_reactions if is_reaction(text)] == []


def test_chat_timeline_uses_wider_bins_for_long_streams():
    timeline = chat_timeline([{"t": 10.0, "text": "a"}], 6 * 3600.0)
    assert timeline["bin_sec"] == 120
    assert len(timeline["bins"]) == 180


def test_chat_timeline_uses_requested_interval():
    timeline = chat_timeline([{"t": 10.0, "text": "a"}, {"t": 310.0, "text": "草"}], 900.0, 300)
    assert timeline["bin_sec"] == 300
    assert [item["count"] for item in timeline["bins"]] == [1, 1, 0]


def _steady_chat_with_burst(burst_at, count):
    chat = []
    for t in range(0, 3600, 10):
        chat.extend(_chat_burst(t, 2, f"雑談{t}"))
    chat.extend({"t": burst_at + i * 0.1, "text": f"盛り上がり{i}"} for i in range(count))
    return sorted(chat, key=lambda item: item["t"])


def test_interval_highlights_find_busy_interval_and_its_busiest_moment():
    chat = _steady_chat_with_burst(1510, 60)
    highlights = find_highlights(chat, [], [], 3600, bin_sec=300)
    assert len(highlights) == 1
    assert abs(highlights[0]["peak"] - (1510 - CHAT_DELAY_SEC)) < 12
    assert "120件" in highlights[0]["reasons"][0]


def test_interval_highlights_change_with_interval():
    chat = _steady_chat_with_burst(1510, 14)
    assert len(find_highlights(chat, [], [], 3600, bin_sec=30)) == 1
    assert find_highlights(chat, [], [], 3600, bin_sec=600) == []


def test_interval_longer_than_stream_does_not_fail():
    chat = _chat_burst(5, 10, "草")
    assert len(find_highlights(chat, [], [], 60, bin_sec=3600)) == 1


def test_chat_timeline_is_empty_without_chat():
    assert chat_timeline([], 3600.0) == {"bin_sec": 0, "bins": []}
