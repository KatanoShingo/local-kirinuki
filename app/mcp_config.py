from __future__ import annotations

import json
import sys
from typing import Any

from app.config import ROOT

SERVER_NAME = "midokoro-checker"


def server_script() -> str:
    return str(ROOT / "app" / "mcp_server.py")


def mcp_client_config() -> dict[str, Any]:
    venv_python = ROOT / ".venv" / "Scripts" / "python.exe"
    command = str(venv_python if venv_python.exists() else sys.executable)
    cwd = str(ROOT)
    args = [server_script()]
    entry = {"command": command, "args": args, "cwd": cwd}
    json_text = json.dumps({"mcpServers": {SERVER_NAME: entry}}, ensure_ascii=False, indent=2)
    toml_text = "\n".join(
        [
            f"[mcp_servers.{SERVER_NAME}]",
            f"command = {json.dumps(command)}",
            f"args = {json.dumps(args)}",
            f"cwd = {json.dumps(cwd)}",
            "",
        ]
    )
    return {
        "command": command,
        "args": args,
        "cwd": cwd,
        "cursor": json_text,
        "claude_desktop": json_text,
        "chatgpt_desktop": {"type": "STDIO", **entry},
        "codex_toml": toml_text,
    }
