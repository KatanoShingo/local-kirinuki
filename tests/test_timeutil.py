from app.timeutil import extract_comment_timestamps, format_timestamp, parse_timestamp


def test_parse_mm_ss():
    assert parse_timestamp("12:34") == 12 * 60 + 34


def test_parse_h_mm_ss():
    assert parse_timestamp("1:23:45") == 1 * 3600 + 23 * 60 + 45


def test_extract_multiple_timestamps_from_comment():
    text = "ここ好き 12:34 と 1:02:03 あたり"
    assert extract_comment_timestamps(text) == [12 * 60 + 34, 1 * 3600 + 2 * 60 + 3]


def test_extract_ignores_plain_numbers():
    assert extract_comment_timestamps("スコアは1234点") == []


def test_format_timestamp_hours():
    assert format_timestamp(3723) == "1:02:03"


def test_format_timestamp_minutes():
    assert format_timestamp(75) == "1:15"
