# 設定画面とMCPサーバー 実装計画

> **作業するエージェントへ:** タスクを順に進め、各ステップのチェックボックスを更新する。

**Goal:** 見どころチェッカーを読み取り専用のMCPサーバーにし、設定画面から Cursor、Claude Desktop、ChatGPTデスクトップアプリへのつなぎ方を案内する。

**Architecture:** `app/mcp_server.py` が stdio で動き、`data/kirinuki.db` を読み取り専用で開いて6つの道具を提供する。`app/mcp_config.py` が各AIアプリ用の設定文を作り、`GET /api/mcp-config` で画面に渡す。画面右上の「設定」から設定画面を開く。

**Tech Stack:** Python 3.11、`mcp` 2.4 系（`mcp.server.MCPServer`）、FastAPI、素の JavaScript、pytest。

設計書: `docs/superpowers/specs/2026-12-24-mcp-settings-design.md`

## Global Constraints

- 返答、画面の文言、エラー文、コミットメッセージは日本語。
- コミットは利用者が「コミットして」と言ったときだけ行う。計画の中のコミット手順は実行しない。
- MCPの道具は読み取り専用。データベースは SQLite の `mode=ro` で開く。
- MCPサーバーは標準出力に何も出さない。
- 検索結果は最大50件、一覧は最大100件、時間帯は一度に最大10分、チャットは最大200件。
- 画面のサーバーは `127.0.0.1:8765` のまま。
- テストは `.\.venv\Scripts\python.exe -m pytest -q` で実行する。

## ファイル構成

| ファイル | 役割 |
|---|---|
| `requirements.txt` | `mcp>=2.4,<3` を追加 |
| `app/storage.py` | `Storage(path, readonly=True)` を追加。読み取り専用ではファイルを作らず、書き込みもしない |
| `app/mcp_server.py` | 新規。6つの道具と stdio での起動 |
| `app/mcp_config.py` | 新規。設定文を作る `mcp_client_config()` |
| `app/main.py` | `GET /api/mcp-config` を追加 |
| `app/static/index.html` | 「設定」ボタンと設定画面 |
| `app/static/app.js` | 設定画面の開閉、表示、コピー |
| `app/static/style.css` | 設定画面の見た目 |
| `README.md` | 設定画面とMCPの説明 |
| `tests/test_mcp_server.py` | 新規。道具と上限 |
| `tests/test_mcp_config.py` | 新規。設定文 |
| `tests/test_api.py` | 設定文APIと設定画面 |

---

### Task 1: `mcp` を入れる

**Files:**
- Modify: `requirements.txt`

- [ ] **Step 1: requirements.txt に追加する**

`requirements.txt` の末尾に次の1行を足す。

```
mcp>=2.4,<3
```

- [ ] **Step 2: インストールする**

Run: `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`
Expected: 最後に `Successfully installed` が出る。

- [ ] **Step 3: 読み込めることを確かめる**

Run: `.\.venv\Scripts\python.exe -c "from mcp.server import MCPServer; from mcp.server.mcpserver.exceptions import ToolError; from mcp import Client; print('ok')"`
Expected: `ok`

- [ ] **Step 4: 既存のテストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: `76 passed`

---

### Task 2: 読み取り専用の Storage

**Files:**
- Modify: `app/storage.py:14-23`
- Test: `tests/test_storage.py`

**Interfaces:**
- Produces: `Storage(path, readonly=True)`。`get_analysis` と `list_analyses` は今までどおり使える。`save_analysis` と `delete_analysis` は `sqlite3.OperationalError` になる。ファイルがなければ `FileNotFoundError`。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_storage.py` の末尾に足す。

```python
def test_readonly_storage_reads_but_cannot_write(tmp_path):
    import sqlite3

    import pytest

    path = tmp_path / "kirinuki.db"
    writer = Storage(path)
    writer.save_analysis(
        {
            "video_id": "dQw4w9wgGcQ",
            "url": "https://www.youtube.com/watch?v=dQw4w9wgGcQ",
            "title": "保存済み",
            "duration": 60.0,
            "status": "done",
            "source_status": {},
            "model_info": "",
            "highlights": [],
            "transcript": [{"start": 1.0, "end": 2.0, "text": "こんにちは"}],
            "chat": [],
            "comments": [],
        }
    )
    reader = Storage(path, readonly=True)
    assert reader.get_analysis("dQw4w9wgGcQ")["transcript"][0]["text"] == "こんにちは"
    with pytest.raises(sqlite3.OperationalError):
        reader.delete_analysis("dQw4w9wgGcQ")
    with pytest.raises(FileNotFoundError):
        Storage(tmp_path / "missing.db", readonly=True)
```

- [ ] **Step 2: 失敗を確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest -q tests\test_storage.py`
Expected: FAIL（`Storage.__init__()` が `readonly` を受け取らない）

- [ ] **Step 3: 実装する**

`app/storage.py` の `Storage.__init__` と `_connect` を次に置き換える。

```python
    def __init__(self, path: str | Path, readonly: bool = False):
        self.path = Path(path)
        self.readonly = readonly
        if readonly:
            if not self.path.exists():
                raise FileNotFoundError(self.path)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        if self.readonly:
            conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        else:
            conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn
```

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: `77 passed`

---

### Task 3: MCPの道具（一覧・検索・見どころ・リンク）

**Files:**
- Create: `app/mcp_server.py`
- Create: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: `Storage(path, readonly=True)`、`app.config.db_path` は使わず `app.config.data_dir` も呼ばない（`data_dir()` はフォルダを作るため）。
- Produces: 道具の関数 `list_analyses()`、`search(video_id, query, scope="all")`、`get_highlights(video_id)`、`get_watch_url(video_id, seconds)`。どれも `dict` を返し、誤りは `ToolError`。`mcp` は `MCPServer` のインスタンス。Task 4 で `get_range` と `get_chat_activity` を足す。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_mcp_server.py` を作る。

```python
import asyncio

import pytest
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from app import mcp_server
from app.storage import Storage

VIDEO = "dQw4w9wgGcQ"


@pytest.fixture
def saved(tmp_data):
    store = Storage(tmp_data / "kirinuki.db")
    store.save_analysis(
        {
            "video_id": VIDEO,
            "url": f"https://www.youtube.com/watch?v={VIDEO}",
            "title": "テスト配信",
            "duration": 1200.0,
            "status": "done",
            "source_status": {
                "transcript": {"status": "ok"},
                "chat": {"status": "ok"},
                "comments": {"status": "failed"},
            },
            "model_info": "small/cpu",
            "highlights": [
                {"rank": 1, "peak": 300.0, "start": 285.0, "end": 320.0, "label": "5:00", "reasons": ["チャットが急増"]}
            ],
            "transcript": [
                {"start": 10.0, "end": 14.0, "text": "今日は新しいゲームの話をします"},
                {"start": 300.0, "end": 304.0, "text": "ここでボスが出てきます"},
            ],
            "chat": [{"t": float(t), "text": "草" if t % 2 else "こんにちは"} for t in range(0, 1200, 5)],
            "comments": [{"t": 300.0, "text": "5:00 ボス戦"}],
            "comment_texts": [{"text": "ボス戦よかった", "timestamps": [300.0]}],
        }
    )
    return store


def test_list_analyses_shows_saved_stream(saved):
    result = mcp_server.list_analyses()
    assert result["analyses"][0]["video_id"] == VIDEO
    assert result["analyses"][0]["title"] == "テスト配信"
    assert result["analyses"][0]["sources"] == {"transcript": True, "chat": True, "comments": False}


def test_search_returns_hits_with_watch_links(saved):
    result = mcp_server.search(VIDEO, "ボス")
    sources = {hit["source"] for hit in result["hits"]}
    assert sources == {"transcript", "comments"}
    transcript_hit = next(hit for hit in result["hits"] if hit["source"] == "transcript")
    assert transcript_hit["label"] == "5:00"
    assert transcript_hit["watch_url"].endswith("&t=292s")


def test_search_stops_at_fifty_hits(saved):
    saved_payload = saved.get_analysis(VIDEO)
    saved_payload["transcript"] = [{"start": float(i), "end": i + 0.5, "text": "共通の言葉"} for i in range(60)]
    saved.save_analysis(saved_payload)
    result = mcp_server.search(VIDEO, "共通の言葉", "transcript")
    assert len(result["hits"]) == 50
    assert result["truncated"] is True


def test_highlights_link_to_their_start(saved):
    result = mcp_server.get_highlights(VIDEO)
    assert result["highlights"][0]["watch_url"].endswith("&t=285s")
    assert result["highlights"][0]["reasons"] == ["チャットが急増"]


def test_watch_url_starts_fifteen_seconds_early(saved):
    assert mcp_server.get_watch_url(VIDEO, 5)["watch_url"].endswith("&t=0s")
    assert mcp_server.get_watch_url(VIDEO, 100)["watch_url"].endswith("&t=85s")


def test_unknown_video_gives_japanese_error(saved):
    with pytest.raises(ToolError, match="list_analyses"):
        mcp_server.get_highlights("xxxxxxxxxxx")


def test_missing_database_gives_japanese_error(tmp_data):
    with pytest.raises(ToolError, match="解析結果がまだありません"):
        mcp_server.list_analyses()


def test_tools_do_not_change_the_database(saved, tmp_data):
    path = tmp_data / "kirinuki.db"
    before = path.read_bytes()
    mcp_server.list_analyses()
    mcp_server.search(VIDEO, "ボス")
    mcp_server.get_highlights(VIDEO)
    assert path.read_bytes() == before


def test_server_exposes_six_read_only_tools(saved):
    async def run():
        async with Client(mcp_server.mcp, raise_exceptions=True) as client:
            tools = (await client.list_tools()).tools
            result = await client.call_tool("get_watch_url", {"video_id": VIDEO, "seconds": 100})
            return tools, result

    tools, result = asyncio.run(run())
    assert {tool.name for tool in tools} == {
        "list_analyses", "search", "get_range", "get_highlights", "get_chat_activity", "get_watch_url"
    }
    assert all(tool.annotations.read_only_hint for tool in tools)
    assert result.is_error is False
```

- [ ] **Step 2: 失敗を確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest -q tests\test_mcp_server.py`
Expected: FAIL（`app.mcp_server` がない）

- [ ] **Step 3: 実装する**

`app/mcp_server.py` を作る。`get_range` と `get_chat_activity` は Task 4 で足すが、このテストの `test_server_exposes_six_read_only_tools` は Task 4 のあとで通る。Task 3 の時点では、このテスト以外が通ればよい。

```python
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from app.config import ROOT
from app.highlights import (
    align_highlight_starts,
    search_chat,
    search_comments,
    search_transcript,
    split_queries,
)
from app.sources import youtube_watch_url
from app.storage import Storage
from app.timeutil import format_timestamp

MAX_LIST = 100
MAX_HITS = 50
MAX_RANGE_SEC = 600.0
MAX_CHAT = 200
MAX_BINS = 240
SEARCH_LEAD_SEC = 8.0
WATCH_LEAD_SEC = 15.0
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

mcp = MCPServer(
    "midokoro-checker",
    instructions=(
        "見どころチェッカーの解析結果を読む道具です。まず list_analyses で配信を選び、"
        "話題を探すときは search、前後の流れを見るときは get_range を使ってください。"
        "答えには get_watch_url か各結果の watch_url を付けてください。"
    ),
)


def _db_file() -> Path:
    override = os.environ.get("KIRINUKI_DATA_DIR")
    return (Path(override) if override else ROOT / "data") / "kirinuki.db"


def _store() -> Storage:
    try:
        return Storage(_db_file(), readonly=True)
    except FileNotFoundError as exc:
        raise ToolError("解析結果がまだありません。先に見どころチェッカーで解析してください。") from exc


def _analysis(video_id: str) -> dict[str, Any]:
    payload = _store().get_analysis(video_id)
    if not payload:
        raise ToolError("その配信の解析結果がありません。list_analyses で一覧を確認してください。")
    return payload


def _stamp(seconds: float | None) -> dict[str, Any]:
    if seconds is None:
        return {"start": None, "label": "時刻なし"}
    return {"start": round(float(seconds), 2), "label": format_timestamp(float(seconds))}


@mcp.tool(annotations=READ_ONLY)
def list_analyses() -> dict[str, Any]:
    """解析済みの配信の一覧を新しい順に返す。"""
    rows = _store().list_analyses()[:MAX_LIST]
    return {
        "analyses": [
            {
                "video_id": row["video_id"],
                "title": row["title"],
                "duration": row["duration"],
                "duration_label": format_timestamp(float(row["duration"] or 0)),
                "updated_at": row["updated_at"],
                "sources": {
                    key: (row["source_status"].get(key) or {}).get("status") == "ok"
                    for key in ("transcript", "chat", "comments")
                },
            }
            for row in rows
        ]
    }


@mcp.tool(annotations=READ_ONLY)
def search(
    video_id: str,
    query: str,
    scope: Literal["all", "transcript", "comments", "chat"] = "all",
) -> dict[str, Any]:
    """文字起こし・コメント欄・チャットからキーワードを探す。複数のキーワードはカンマで区切る。"""
    payload = _analysis(video_id)
    queries = split_queries(query)
    if not queries:
        raise ToolError("探すキーワードを入れてください。")
    hits: list[dict[str, Any]] = []
    note = ""
    if scope in {"all", "transcript"}:
        hits.extend(search_transcript(payload["transcript"], queries))
    if scope in {"all", "comments"}:
        records = payload.get("comment_texts") or [
            {"text": item["text"], "timestamps": [item["t"]]} for item in payload.get("comments") or []
        ]
        if not payload.get("comment_texts"):
            note = "コメント欄全体は保存されていないため、時刻付きコメントだけを探しました。"
        hits.extend(search_comments(records, queries))
    if scope in {"all", "chat"}:
        hits.extend(search_chat(payload.get("chat") or [], queries))
    results = []
    for hit in hits[:MAX_HITS]:
        start = hit.get("start")
        results.append(
            {
                "source": hit["source"],
                **_stamp(start),
                "text": hit["text"],
                "queries": hit["queries"],
                "watch_url": youtube_watch_url(video_id, max(0.0, start - SEARCH_LEAD_SEC) if start is not None else None),
            }
        )
    return {"hits": results, "total": len(hits), "truncated": len(hits) > MAX_HITS, "note": note}


@mcp.tool(annotations=READ_ONLY)
def get_highlights(video_id: str) -> dict[str, Any]:
    """解析で見つかった見どころ候補を、理由と再生リンク付きで返す。"""
    payload = _analysis(video_id)
    highlights = align_highlight_starts(payload.get("highlights") or [], payload.get("transcript") or [])
    return {
        "highlights": [
            {
                "rank": item.get("rank"),
                "peak": item.get("peak"),
                **_stamp(item.get("start")),
                "reasons": item.get("reasons") or [],
                "watch_url": youtube_watch_url(video_id, item.get("start")),
            }
            for item in highlights
        ]
    }


@mcp.tool(annotations=READ_ONLY)
def get_watch_url(video_id: str, seconds: float) -> dict[str, Any]:
    """指定した秒数の15秒前から開くYouTubeのリンクを返す。"""
    _analysis(video_id)
    start = max(0.0, float(seconds) - WATCH_LEAD_SEC)
    return {"watch_url": youtube_watch_url(video_id, start), **_stamp(start)}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: テストを実行する**

Run: `.\.venv\Scripts\python.exe -m pytest -q tests\test_mcp_server.py`
Expected: `test_server_exposes_six_read_only_tools` だけ FAIL（道具が4つ）。ほかは PASS。

---

### Task 4: MCPの道具（時間帯の中身・チャットの盛り上がり）

**Files:**
- Modify: `app/mcp_server.py`
- Modify: `tests/test_mcp_server.py`

**Interfaces:**
- Produces: `get_range(video_id, start, end)`、`get_chat_activity(video_id, interval_sec=None)`。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_mcp_server.py` の末尾に足す。

```python
def test_range_returns_transcript_chat_and_comments(saved):
    result = mcp_server.get_range(VIDEO, 295, 310)
    assert [item["text"] for item in result["transcript"]] == ["ここでボスが出てきます"]
    assert result["chat_count"] == 3
    assert result["chat_truncated"] is False
    assert result["comments"][0]["text"] == "ボス戦よかった"


def test_range_longer_than_ten_minutes_is_rejected(saved):
    with pytest.raises(ToolError, match="10分"):
        mcp_server.get_range(VIDEO, 0, 601)


def test_range_with_too_much_chat_returns_counts_only(saved):
    payload = saved.get_analysis(VIDEO)
    payload["chat"] = [{"t": 100 + i * 0.5, "text": "草"} for i in range(250)]
    saved.save_analysis(payload)
    result = mcp_server.get_range(VIDEO, 100, 300)
    assert result["chat"] == []
    assert result["chat_count"] == 250
    assert result["reaction_count"] == 250
    assert result["chat_truncated"] is True


def test_chat_activity_uses_requested_interval(saved):
    result = mcp_server.get_chat_activity(VIDEO, 60)
    assert result["interval_sec"] == 60
    assert len(result["bins"]) == 20
    assert result["bins"][0] == {"t": 0.0, "label": "0:00", "count": 12, "reactions": 6}


def test_chat_activity_rejects_too_many_bins(saved):
    with pytest.raises(ToolError, match="間隔"):
        mcp_server.get_chat_activity(VIDEO, 1)


def test_range_and_activity_do_not_change_the_database(saved, tmp_data):
    path = tmp_data / "kirinuki.db"
    before = path.read_bytes()
    mcp_server.get_range(VIDEO, 0, 60)
    mcp_server.get_chat_activity(VIDEO)
    mcp_server.get_watch_url(VIDEO, 30)
    assert path.read_bytes() == before
```

- [ ] **Step 2: 失敗を確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest -q tests\test_mcp_server.py`
Expected: 追加した5件と `test_server_exposes_six_read_only_tools` が FAIL

- [ ] **Step 3: 実装する**

`app/mcp_server.py` の import に `chat_timeline` と `is_reaction` を足す。

```python
from app.highlights import (
    align_highlight_starts,
    chat_timeline,
    is_reaction,
    search_chat,
    search_comments,
    search_transcript,
    split_queries,
)
```

`get_watch_url` の後ろ、`main` の前に次を足す。

```python
@mcp.tool(annotations=READ_ONLY)
def get_range(video_id: str, start: float, end: float) -> dict[str, Any]:
    """指定した時間帯（最大10分）の文字起こし、チャット、コメントを返す。"""
    if end <= start:
        raise ToolError("end は start より後にしてください。")
    if end - start > MAX_RANGE_SEC:
        raise ToolError("一度に見られるのは10分までです。10分以内に分けて呼んでください。")
    payload = _analysis(video_id)
    chat = [item for item in payload.get("chat") or [] if start <= float(item["t"]) <= end]
    truncated = len(chat) > MAX_CHAT
    comments = [
        {"text": record["text"], "timestamps": record.get("timestamps") or []}
        for record in payload.get("comment_texts") or []
        if any(start <= float(stamp) <= end for stamp in record.get("timestamps") or [])
    ]
    if not payload.get("comment_texts"):
        comments = [
            {"text": item["text"], "timestamps": [item["t"]]}
            for item in payload.get("comments") or []
            if start <= float(item["t"]) <= end
        ]
    return {
        "start": start,
        "end": end,
        "transcript": [
            {**_stamp(item["start"]), "end": item["end"], "text": item["text"]}
            for item in payload.get("transcript") or []
            if float(item["end"]) >= start and float(item["start"]) <= end
        ],
        "chat": [] if truncated else [{"t": item["t"], "label": format_timestamp(float(item["t"])), "text": item["text"]} for item in chat],
        "chat_count": len(chat),
        "reaction_count": sum(is_reaction(str(item.get("text") or "")) for item in chat),
        "chat_truncated": truncated,
        "comments": comments,
    }


@mcp.tool(annotations=READ_ONLY)
def get_chat_activity(video_id: str, interval_sec: int | None = None) -> dict[str, Any]:
    """チャットの件数と反応の数を、指定した秒数ごと（省略時は自動）に返す。"""
    if interval_sec is not None and interval_sec < 1:
        raise ToolError("interval_sec は1以上にしてください。")
    payload = _analysis(video_id)
    timeline = chat_timeline(payload.get("chat") or [], payload.get("duration"), interval_sec)
    if len(timeline["bins"]) > MAX_BINS:
        raise ToolError("区間が多すぎます。interval_sec を大きくしてください。")
    return {
        "interval_sec": timeline["bin_sec"],
        "bins": [{**item, "label": format_timestamp(item["t"])} for item in timeline["bins"]],
    }
```

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: すべて PASS（`test_chat_activity_uses_requested_interval` の件数は、保存データが5秒ごとに1件、1200秒で `range(0, 1200, 5)` なので60秒に12件、うち奇数秒が6件）

---

### Task 5: 設定文とAPI

**Files:**
- Create: `app/mcp_config.py`
- Create: `tests/test_mcp_config.py`
- Modify: `app/main.py`
- Modify: `tests/test_api.py`

**Interfaces:**
- Produces: `mcp_client_config() -> dict`。キーは `command`、`args`、`cwd`、`cursor`、`claude_desktop`、`chatgpt_desktop`、`codex_toml`。`GET /api/mcp-config` が同じ内容を返す。

- [ ] **Step 1: 失敗するテストを書く**

`tests/test_mcp_config.py` を作る。

```python
import json
from pathlib import Path

from app.mcp_config import mcp_client_config


def test_config_uses_absolute_paths_for_every_client():
    config = mcp_client_config()
    assert Path(config["command"]).is_absolute()
    assert Path(config["cwd"]).is_absolute()
    assert config["args"] == ["-m", "app.mcp_server"]
    cursor = json.loads(config["cursor"])
    assert cursor["mcpServers"]["midokoro-checker"]["command"] == config["command"]
    assert config["claude_desktop"] == config["cursor"]
    assert config["chatgpt_desktop"] == {
        "type": "STDIO",
        "command": config["command"],
        "args": ["-m", "app.mcp_server"],
        "cwd": config["cwd"],
    }
    assert "[mcp_servers.midokoro-checker]" in config["codex_toml"]
    assert json.dumps(config["command"]) in config["codex_toml"]
```

`tests/test_api.py` の末尾に足す。

```python
def test_mcp_config_and_settings_panel_are_served(tmp_data):
    client = TestClient(create_app(Storage(tmp_data / "kirinuki.db")))
    config = client.get("/api/mcp-config").json()
    assert config["args"] == ["-m", "app.mcp_server"]
    assert "midokoro-checker" in config["codex_toml"]
    html = client.get("/").text
    assert 'id="settings-open"' in html
    assert 'id="settings-panel"' in html
    assert 'id="mcp-chatgpt-command"' in html
```

- [ ] **Step 2: 失敗を確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest -q tests\test_mcp_config.py tests\test_api.py`
Expected: FAIL（`app.mcp_config` がない、`/api/mcp-config` が 404）

- [ ] **Step 3: 設定文を作る**

`app/mcp_config.py` を作る。

```python
from __future__ import annotations

import json
import sys
from typing import Any

from app.config import ROOT

SERVER_NAME = "midokoro-checker"
ARGS = ["-m", "app.mcp_server"]


def mcp_client_config() -> dict[str, Any]:
    venv_python = ROOT / ".venv" / "Scripts" / "python.exe"
    command = str(venv_python if venv_python.exists() else sys.executable)
    cwd = str(ROOT)
    entry = {"command": command, "args": ARGS, "cwd": cwd}
    json_text = json.dumps({"mcpServers": {SERVER_NAME: entry}}, ensure_ascii=False, indent=2)
    toml_text = "\n".join(
        [
            f"[mcp_servers.{SERVER_NAME}]",
            f"command = {json.dumps(command)}",
            f"args = {json.dumps(ARGS)}",
            f"cwd = {json.dumps(cwd)}",
            "",
        ]
    )
    return {
        "command": command,
        "args": ARGS,
        "cwd": cwd,
        "cursor": json_text,
        "claude_desktop": json_text,
        "chatgpt_desktop": {"type": "STDIO", **entry},
        "codex_toml": toml_text,
    }
```

Windows のパスの `\` は、JSON でも TOML の基本文字列でも `\\` になるので、`json.dumps` をそのまま使える。

- [ ] **Step 4: API を足す**

`app/main.py` の import に次を足す。

```python
from app.mcp_config import mcp_client_config
```

`health` の後ろに次を足す。

```python
    @app.get("/api/mcp-config")
    def mcp_config():
        return mcp_client_config()
```

- [ ] **Step 5: テストを実行する**

Run: `.\.venv\Scripts\python.exe -m pytest -q tests\test_mcp_config.py tests\test_api.py`
Expected: `test_mcp_config_and_settings_panel_are_served` だけ FAIL（設定画面がまだない）。ほかは PASS。

---

### Task 6: 設定画面

**Files:**
- Modify: `app/static/index.html`
- Modify: `app/static/app.js`
- Modify: `app/static/style.css`

- [ ] **Step 1: HTML を足す**

`app/static/index.html` の `<dl id="system-status" class="sys">...</dl>` の直後に次を足す。

```html
    <button type="button" id="settings-open">設定</button>
```

`cancel-dialog` の直前に次を足す。

```html
  <div id="settings-panel" class="settings" hidden>
    <div class="settings-card" role="dialog" aria-modal="true" aria-labelledby="settings-title">
      <div class="settings-head">
        <h2 id="settings-title">設定</h2>
        <button type="button" id="settings-close" class="small">閉じる</button>
      </div>
      <p class="hint">手元のAI（Cursor、Claude Desktop、ChatGPTデスクトップアプリ）から、解析済みの配信の見どころを探せるようにします。AIは保存済みの結果を読むだけで、書き換えません。</p>
      <p class="hint">例: 「『配信のタイトル』で〇〇の話題が出てくる見どころを探して」</p>
      <p id="settings-status" class="meta" role="status"></p>

      <section class="settings-block">
        <h3>Cursor</h3>
        <p class="meta">Cursor の MCP 設定（<code>~/.cursor/mcp.json</code>）に貼り、Cursor を再起動します。</p>
        <textarea id="mcp-cursor" readonly spellcheck="false"></textarea>
        <button type="button" class="small" data-copy="mcp-cursor">コピー</button>
      </section>

      <section class="settings-block">
        <h3>Claude Desktop</h3>
        <p class="meta">Claude Desktop の設定ファイル（<code>%APPDATA%\Claude\claude_desktop_config.json</code>）に貼り、Claude Desktop を再起動します。</p>
        <textarea id="mcp-claude" readonly spellcheck="false"></textarea>
        <button type="button" class="small" data-copy="mcp-claude">コピー</button>
      </section>

      <section class="settings-block">
        <h3>ChatGPTデスクトップアプリ</h3>
        <p class="meta">設定 → MCP servers → Add server で次の値を入れて保存し、Restart します。このPCで動く Work か Codex の会話で使えます。</p>
        <dl class="settings-fields">
          <dt>種類</dt><dd><code>STDIO</code></dd>
          <dt>起動コマンド</dt><dd><code id="mcp-chatgpt-command"></code><button type="button" class="small" data-copy="mcp-chatgpt-command">コピー</button></dd>
          <dt>引数</dt><dd><code id="mcp-chatgpt-args"></code><button type="button" class="small" data-copy="mcp-chatgpt-args">コピー</button></dd>
          <dt>作業フォルダ</dt><dd><code id="mcp-chatgpt-cwd"></code><button type="button" class="small" data-copy="mcp-chatgpt-cwd">コピー</button></dd>
        </dl>
        <p class="meta">設定ファイル（<code>~/.codex/config.toml</code>）に直接書く場合は、次を貼ります。</p>
        <textarea id="mcp-codex" readonly spellcheck="false"></textarea>
        <button type="button" class="small" data-copy="mcp-codex">コピー</button>
      </section>
    </div>
  </div>
```

- [ ] **Step 2: JavaScript を足す**

`app/static/app.js` の末尾に足す。

```javascript
const settingsPanel = document.getElementById("settings-panel");
const settingsStatus = document.getElementById("settings-status");

async function openSettings() {
  settingsPanel.hidden = false;
  settingsStatus.textContent = "";
  try {
    const config = await fetch("/api/mcp-config").then((res) => res.json());
    document.getElementById("mcp-cursor").value = config.cursor;
    document.getElementById("mcp-claude").value = config.claude_desktop;
    document.getElementById("mcp-codex").value = config.codex_toml;
    document.getElementById("mcp-chatgpt-command").textContent = config.chatgpt_desktop.command;
    document.getElementById("mcp-chatgpt-args").textContent = config.chatgpt_desktop.args.join(" ");
    document.getElementById("mcp-chatgpt-cwd").textContent = config.chatgpt_desktop.cwd;
  } catch (error) {
    settingsStatus.textContent = "設定文を読み込めませんでした。サーバーが動いているか確認してください。";
  }
}

document.getElementById("settings-open").addEventListener("click", openSettings);
document.getElementById("settings-close").addEventListener("click", () => {
  settingsPanel.hidden = true;
});
settingsPanel.addEventListener("click", async (event) => {
  if (event.target === settingsPanel) {
    settingsPanel.hidden = true;
    return;
  }
  const button = event.target.closest("[data-copy]");
  if (!button) return;
  const source = document.getElementById(button.dataset.copy);
  try {
    await navigator.clipboard.writeText(source.value ?? source.textContent);
    settingsStatus.textContent = "コピーしました";
  } catch (error) {
    settingsStatus.textContent = "コピーできませんでした。文字を選んでコピーしてください。";
  }
});
```

- [ ] **Step 3: CSS を足す**

`app/static/style.css` の末尾に足す。

```css
.settings {
  position: fixed;
  inset: 0;
  z-index: 20;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(24, 24, 27, 0.35);
}
.settings[hidden] { display: none; }
.settings-card {
  width: min(720px, 100%);
  max-height: calc(100vh - 48px);
  overflow: auto;
  display: grid;
  gap: 12px;
  padding: 20px;
  border-radius: 12px;
  background: var(--surface);
  box-shadow: var(--shadow);
}
.settings-head { display: flex; align-items: center; justify-content: space-between; }
.settings-head h2 { font-size: 16px; }
.settings-block { display: grid; gap: 6px; padding-top: 12px; border-top: 1px solid var(--line); }
.settings-block h3 { font-size: 14px; }
.settings-block textarea {
  width: 100%;
  min-height: 120px;
  padding: 8px;
  border: 1px solid var(--line-strong);
  border-radius: 8px;
  font-family: var(--mono);
  font-size: 12px;
  resize: vertical;
}
.settings-block button { justify-self: start; }
.settings-fields { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 6px 10px; margin: 0; font-size: 13px; }
.settings-fields dt { color: var(--sub); }
.settings-fields dd { display: flex; align-items: center; gap: 8px; margin: 0; min-width: 0; }
.settings-fields code { overflow-wrap: anywhere; font-family: var(--mono); font-size: 12px; }
```

- [ ] **Step 4: テストが通ることを確かめる**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: すべて PASS

---

### Task 7: README と実機確認

**Files:**
- Modify: `README.md`

- [ ] **Step 1: README に説明を足す**

`README.md` の「できること」に次を足す。

```markdown
- 設定画面から、Cursor、Claude Desktop、ChatGPTデスクトップアプリにMCPでつなぐ。手元のAIに「この配信で〇〇の話題の見どころを探して」と頼める
```

「セットアップ」の後ろに次を足す。

```markdown
## 手元のAIとつなぐ

1. 以前にセットアップした環境では、`.venv\Scripts\python.exe -m pip install -r requirements.txt` を実行して `mcp` を入れる
2. `start.bat` で画面を開き、右上の「設定」を押す
3. 使うAIアプリの欄にある設定文をコピーし、画面に書いてある場所に貼る
4. AIアプリを再起動する

AIは保存済みの解析結果を読むだけで、書き換えません。画面のサーバーが止まっていても、AIからは使えます。
```

- [ ] **Step 2: サーバーを再起動する**

解析中のジョブがないことを確かめてから、8765番で待ち受けているプロセスを止め、次をバックグラウンドで起動する。

Run: `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8765`
Expected: `GET /api/mcp-config` が設定文を返す。

- [ ] **Step 3: MCPサーバーを stdio で実際に呼ぶ**

`data/verify-seek/mcp_check.py` を一時的に作り、実行後に消す。

```python
import asyncio
import sys

from mcp import Client, StdioServerParameters


async def main():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        cwd=str(Path(__file__).resolve().parents[3]),
    )
    async with Client(params) as client:
        tools = await client.list_tools()
        print(sorted(tool.name for tool in tools.tools))
        analyses = await client.call_tool("list_analyses", {})
        print(analyses.structured_content)
        video_id = analyses.structured_content["analyses"][0]["video_id"]
        hits = await client.call_tool("search", {"video_id": video_id, "query": "ボス", "scope": "transcript"})
        print(hits.structured_content["total"])


asyncio.run(main())
```

Run: `$env:PYTHONIOENCODING='utf-8'; .\.venv\Scripts\python.exe data\verify-seek\mcp_check.py`
Expected: 6つの道具の名前、保存済み配信の一覧、検索件数が出る。

- [ ] **Step 4: 設定画面をブラウザで確かめる**

ヘッドレス Chrome で、`/` を iframe で開く一時ページを `app/static/` に置き、次を確かめる。確認後、一時ページは消す。

- 「設定」を押すと設定画面が開く
- Cursor と Claude Desktop の設定文に、この環境の `python.exe` と保存したフォルダの場所が入っている
- ChatGPT 用の起動コマンド、引数、作業フォルダが表示される
- 「コピー」を押すと「コピーしました」と出る（ヘッドレスではクリップボードが拒否されることがある。その場合は拒否時の文言が出ることを確かめる）
- 「閉じる」で設定画面が閉じる

スクリーンショットを `data/verify-seek/settings.png` に保存し、表示を目で確かめる。

- [ ] **Step 5: 最後にテストを実行する**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: すべて PASS

Run: `git status --short`
Expected: 変更したファイルだけが出る。一時ファイルは残っていない。
