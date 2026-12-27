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
    assert "find-python.bat" in text
    assert "Python.Python.3.11" in text
    assert "Gyan.FFmpeg" in text
    assert "Python 3.11以上が見つからないので入れます。" in text
    assert "FFmpeg が見つからないので入れます。" in text
    assert "セットアップが完了しました。" in text
    assert "py -3.11 -m venv" not in text
    assert r'".venv\Scripts\python.exe"' in text
    assert "仮想環境を作れませんでした。" in text
    assert "ラデオン" in text
    assert "setup_radeon_runtime" in text
    assert "_cuda_device_count" in text
    assert "whisper-cli-windows-x64-vulkan.zip" not in text


def test_prepare_env_adds_known_paths_and_finds_ffmpeg():
    text = _read_bat("prepare-env.bat")
    assert "Python311" in text
    assert r"%LocalAppData%\Python\bin" in text
    assert "pythoncore-3." in text
    assert "Gyan.FFmpeg" in text
    assert r"%SystemRoot%\System32\where.exe" in text
    start = _read_bat("start.bat")
    assert "prepare-env.bat" in start
    assert "FFmpeg が見つかりません。" in start


def test_find_python_bat_is_shift_jis_and_looks_for_311_or_newer():
    text = _read_bat("find-python.bat")
    assert "PYTHON_EXE" in text
    assert "sys.version_info" in text
    assert "3, 11" in text or "(3,11)" in text


def test_find_python_uses_py3_when_311_is_missing(tmp_path):
    import os
    import subprocess
    import sys

    fake_dir = tmp_path / "fake-py"
    fake_dir.mkdir()
    real_python = sys.executable
    fake_py = fake_dir / "py.bat"
    fake_py.write_text(
        "\r\n".join(
            [
                "@echo off",
                'if /I "%~1"=="-3.11" (',
                "  echo [ERROR] No runtime installed that matches 3.11. Try running \"py install 3.11\".",
                "  exit /b -1610612730",
                ")",
                'if /I "%~1"=="-3" (',
                f'  "{real_python}" %2 %3 %4 %5 %6 %7 %8 %9',
                "  exit /b %ERRORLEVEL%",
                ")",
                f'"{real_python}" %*',
                "exit /b %ERRORLEVEL%",
                "",
            ]
        ),
        encoding="ascii",
    )
    runner = tmp_path / "run-find-python.bat"
    runner.write_text(
        "\r\n".join(
            [
                "@echo off",
                f'call "{ROOT / "find-python.bat"}"',
                "echo PYTHON_EXE=%PYTHON_EXE%",
                "",
            ]
        ),
        encoding="ascii",
    )
    env = os.environ.copy()
    env["PATH"] = str(fake_dir) + os.pathsep + env.get("PATH", "")
    env["PYTHON_EXE"] = ""
    completed = subprocess.run(
        ["cmd", "/c", str(runner)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="cp932",
        errors="replace",
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    found = ""
    for line in completed.stdout.splitlines():
        if line.startswith("PYTHON_EXE="):
            found = line.split("=", 1)[1].strip()
    assert found, completed.stdout + completed.stderr
    assert Path(found).is_file()
    version = subprocess.check_output(
        [found, "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
        text=True,
    ).split()
    assert (int(version[0]), int(version[1])) >= (3, 11)
    assert "No runtime installed that matches 3.11" not in completed.stdout
