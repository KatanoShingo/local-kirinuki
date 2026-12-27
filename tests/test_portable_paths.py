from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "data", "__pycache__", ".pytest_cache", ".superpowers"}
TEXT_SUFFIXES = {".py", ".js", ".html", ".css", ".md", ".bat", ".txt", ".json", ".toml"}


def test_tracked_files_do_not_hardcode_this_pc_folder():
    offenders = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        needle = "F:" + "\\Git"
        if needle in text or ("F:" + "/Git") in text or ("F:" + "\\\\Git") in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_mcp_server_script_loads_from_another_folder(tmp_path):
    import subprocess
    import sys

    script = ROOT / "app" / "mcp_server.py"
    subprocess.check_call(
        [sys.executable, "-c", "import runpy; runpy.run_path(r'%s', run_name='not_main')" % script],
        cwd=tmp_path,
    )
