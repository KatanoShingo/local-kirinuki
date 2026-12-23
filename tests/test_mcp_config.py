import json
from pathlib import Path

from app.mcp_config import mcp_client_config


def test_config_uses_absolute_paths_for_every_client():
    config = mcp_client_config()
    assert Path(config["command"]).is_absolute()
    assert Path(config["cwd"]).is_absolute()
    assert config["args"] == [str(Path(config["cwd"]) / "app" / "mcp_server.py")]
    assert Path(config["cwd"]) == Path(__file__).resolve().parents[1]
    cursor = json.loads(config["cursor"])
    assert cursor["mcpServers"]["midokoro-checker"]["command"] == config["command"]
    assert config["claude_desktop"] == config["cursor"]
    assert config["chatgpt_desktop"] == {
        "type": "STDIO",
        "command": config["command"],
        "args": config["args"],
        "cwd": config["cwd"],
    }
    assert "[mcp_servers.midokoro-checker]" in config["codex_toml"]
    assert json.dumps(config["command"]) in config["codex_toml"]
