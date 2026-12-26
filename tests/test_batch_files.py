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
    assert "app.main" in text
    assert "先に setup.bat を実行してください。" in text
    assert "http://127.0.0.1:8765" not in text


def test_setup_bat_is_shift_jis_and_installs_missing_tools():
    text = _read_bat("setup.bat")
    assert "chcp 932" in text
    assert text.rstrip().endswith("pause")
    assert "prepare-env.bat" in text
    assert "Python.Python.3.11" in text
    assert "Gyan.FFmpeg" in text
    assert "Python 3.11 が見つからないので入れます。" in text
    assert "FFmpeg が見つからないので入れます。" in text
    assert "セットアップが完了しました。" in text


def test_prepare_env_adds_known_paths_and_finds_ffmpeg():
    text = _read_bat("prepare-env.bat")
    assert "Python311" in text
    assert "Gyan.FFmpeg" in text
    assert r"%SystemRoot%\System32\where.exe" in text
    start = _read_bat("start.bat")
    assert "prepare-env.bat" in start
    assert "FFmpeg が見つかりません。" in start
