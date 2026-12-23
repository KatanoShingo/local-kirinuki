from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read_bat(name: str) -> str:
    raw = (ROOT / name).read_bytes()
    text = raw.decode("cp932")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return text
    raise AssertionError(f"{name} は Shift-JIS で保存してください")


def test_start_bat_is_shift_jis_and_waits_before_closing():
    text = _read_bat("start.bat")
    assert "chcp 932" in text
    assert "pause" in text
    assert "LISTENING" in text
    assert "先に setup.bat を実行してください。" in text
    assert "すでに起動しています。" in text


def test_setup_bat_is_shift_jis_and_waits_before_closing():
    text = _read_bat("setup.bat")
    assert "chcp 932" in text
    assert text.rstrip().endswith("pause")
    assert "Python 3.11 の py が見つかりません。" in text
    assert "セットアップが完了しました。" in text
