# 設定画面とMCPサーバー 設計

日付: 2026-12-24

## 目的

見どころチェッカーを読み取り専用のMCPサーバーとして使えるようにする。各自が手元のAI（Cursor、Claude Desktop、ChatGPTデスクトップアプリ）から「この配信で〇〇の話題の見どころを探して」と頼むと、AIが保存済みの文字起こし・チャット・コメントを読んで候補を出せる。つなぎ方は設定画面で案内する。

## 決めたこと

- このアプリがMCPサーバーになる。アプリから外部のAIへつなぐ機能は作らない。
- AIからできるのは読み取りだけ。解析の開始、結果の書き換え、削除はしない。
- つなぐ相手は Cursor、Claude Desktop、ChatGPTデスクトップアプリ。どれも、このPCでMCPサーバーを起動する stdio 方式。
- MCPサーバーは保存データを直接読む。画面のサーバーが止まっていても使える。

## 全体の動き

1. 利用者が設定画面の設定文を、Cursor か Claude Desktop の設定ファイルに貼る。ChatGPTデスクトップアプリでは、設定画面の値を MCP サーバーの追加画面に入力する。
2. AIアプリが、保存したフォルダの `.venv\Scripts\python.exe` で `app\mcp_server.py` を起動する。
3. MCPサーバーは `data/kirinuki.db` を読み取り専用で開き、AIの求めに応じて内容を返す。
4. AIは返ってきた時刻とYouTubeのリンクを使って、見どころを答える。

画面のサーバー（`app.main`）とMCPサーバーは別プロセスで、同じデータベースを読む。解析中の結果は、解析が終わって保存されたあとから見える。

## 追加・変更するファイル

| ファイル | 役割 |
|---|---|
| `app/mcp_server.py` | MCPサーバー本体と6つの道具 |
| `app/mcp_config.py` | Cursor、Claude Desktop、ChatGPTデスクトップアプリ用の設定文を作る |
| `app/main.py` | `GET /api/mcp-config` を追加 |
| `app/static/index.html` | 右上の「設定」ボタンと設定画面 |
| `app/static/app.js` | 設定画面の開閉、設定文の表示とコピー |
| `app/static/style.css` | 設定画面の見た目 |
| `requirements.txt` | `mcp` を追加 |
| `setup.bat` | 変更しない。`requirements.txt` を読むので、実行し直せば `mcp` が入る |
| `README.md` | 設定画面とMCPの説明 |
| `tests/test_mcp_server.py` | 道具と上限のテスト |
| `tests/test_api.py` | 設定文APIと設定画面のテスト |

## MCPの道具

どれも読み取り専用。時刻は秒で受け取り、返すときは秒と `1:23:45` 形式の両方を入れる。

### 1. `list_analyses`

- 入力: なし
- 出力: 解析済みの配信の一覧（新しい順、最大100件）。各項目は `video_id`、`title`、`duration`、`updated_at`、文字起こし・チャット・コメントが取れているか。

### 2. `search`

- 入力: `video_id`、`query`（カンマ区切りで複数可）、`scope`（`all` / `transcript` / `comments` / `chat`、既定は `all`）
- 出力: 一致した箇所（最大50件）。各項目は `source`、`start`、`label`、`text`、`watch_url`（`start` の8秒前）。
- 照合は画面の検索と同じ `search_transcript`、`search_comments`、`search_chat` を使う。コメント欄全体が未保存なら、保存済みの時刻付きコメントだけを探し、そのことを `note` に書く。

### 3. `get_range`

- 入力: `video_id`、`start`、`end`
- `end - start` が10分を超えるときはエラーにし、10分以内に分けるよう伝える。
- 出力: その範囲の文字起こし（全件）、チャット（最大200件。超えたら件数と反応の数だけ返し、`chat_truncated` を true にする）、時刻付きコメント。

### 4. `get_highlights`

- 入力: `video_id`
- 出力: 保存済みの見どころ候補。各項目は `rank`、`peak`、`start`、`label`、`reasons`、`watch_url`（`start` から）。開始位置は画面と同じく `align_highlight_starts` で直す。

### 5. `get_chat_activity`

- 入力: `video_id`、`interval_sec`（省略時は画面の自動と同じ区切り）
- 出力: 区間ごとの `t`、`count`、`reactions`。区間が240を超えるときはエラーにし、間隔を広げるよう伝える。

### 6. `get_watch_url`

- 入力: `video_id`、`seconds`
- 出力: `seconds` の15秒前から開くYouTubeのURL（0秒より前にはしない）。

### 共通のエラー

- 存在しない `video_id`: 「その配信の解析結果がありません。list_analyses で一覧を確認してください」
- データベースがない: 「解析結果がまだありません」
- 入力の誤り: 何が誤りかを日本語で返す。

## 設定文

`GET /api/mcp-config` が次を返す。

- `command`: この環境の `.venv\Scripts\python.exe` の絶対パス。venv がなければ、いま動いている Python。
- `args`: 保存したフォルダの `app\mcp_server.py`
- `cwd`: 保存したフォルダの絶対パス
- `cursor`: Cursor の `mcp.json` に貼る JSON
- `claude_desktop`: Claude Desktop の設定ファイルに貼る JSON
- `chatgpt_desktop`: ChatGPTデスクトップアプリの追加画面に入力する値（`type`: `STDIO`、`command`、`args`、`cwd`）
- `codex_toml`: `~/.codex/config.toml` に貼る文。ChatGPTデスクトップアプリ、Codex CLI、IDE拡張がこのファイルを共有する

Cursor と Claude Desktop は同じ JSON で、サーバー名は `midokoro-checker`。

```json
{
  "mcpServers": {
    "midokoro-checker": {
      "command": "<保存したフォルダ>\\.venv\\Scripts\\python.exe",
      "args": ["<保存したフォルダ>\\app\\mcp_server.py"],
      "cwd": "<保存したフォルダ>"
    }
  }
}
```

`config.toml` に貼る文:

```toml
[mcp_servers.midokoro-checker]
command = "<保存したフォルダ>\\.venv\\Scripts\\python.exe"
args = ["<保存したフォルダ>\\app\\mcp_server.py"]
cwd = "<保存したフォルダ>"
```

MCPサーバーは標準出力を通信に使うので、ログや print を標準出力に出さない。

## 設定画面

- 画面右上に「設定」ボタンを置く。押すと設定画面が開き、「閉じる」で戻る。
- 表示するもの:
  - Cursor 用の設定文と「コピー」ボタン。貼る場所は Cursor の MCP 設定（`~/.cursor/mcp.json`）。
  - Claude Desktop 用の設定文と「コピー」ボタン。貼る場所は Claude Desktop の設定ファイル（Windows では `%APPDATA%\Claude\claude_desktop_config.json`）。
  - ChatGPTデスクトップアプリ用の入力値（種類 STDIO、起動コマンド、引数、作業フォルダ）と、それぞれの「コピー」ボタン。手順は、設定 → MCP servers → Add server で値を入れて保存し、Restart する。
  - ChatGPTデスクトップアプリでは、このPCで動く Work か Codex の会話で使うこと。
  - `~/.codex/config.toml` に直接書く人向けの設定文と「コピー」ボタン。
  - 貼ったあとAIアプリを再起動すること。
  - 使い方の例: 「『配信のタイトル』で〇〇の話題が出てくる見どころを探して」
  - MCPは保存済みの解析結果を読むだけで、書き換えないこと。
- コピーできたときは「コピーしました」と表示する。
- 設定画面からAIアプリの設定ファイルを書き換えることはしない。

## 上限と安全

- 検索結果は最大50件、一覧は最大100件。
- 時間帯の中身は一度に最大10分。チャットは最大200件。
- データベースは読み取り専用（SQLite の `mode=ro`）で開く。
- MCPサーバーは通信しない。
- 画面のサーバーは今までどおり `127.0.0.1` だけで待ち受ける。
- すでにセットアップ済みの環境では、`mcp` を入れるために `setup.bat` をもう一度実行するか、`.venv\Scripts\python.exe -m pip install -r requirements.txt` を実行する。この手順は README に書く。

## テスト

- 一時データベースに解析結果を保存し、6つの道具が正しい内容とYouTubeリンクを返す。
- 検索が51件以上あるとき50件で止まる。
- `get_range` が10分を超えるとエラーになる。チャットが200件を超えると件数だけ返す。
- 存在しない `video_id` で日本語のエラーになる。
- 道具を呼んだあと、データベースの中身が変わっていない。
- `GET /api/mcp-config` の設定文に、絶対パスの `command` と `cwd` が入る。ChatGPT 用の入力値と `config.toml` の文にも同じパスが入る。
- トップページに「設定」ボタンと設定画面があり、設定画面に ChatGPT 用の欄がある。
- 既存のテストがすべて通る。

## 確認

- MCPサーバーを実際に起動し、MCPの手順（初期化、道具の一覧、道具の呼び出し）で応答を確かめる。
- 設定画面をブラウザで開き、表示とコピーを確かめる。

## 対象外

- ブラウザ版の ChatGPT など、URLでしかつなげないAI
- AIからの解析開始、結果の書き込み
- 設定画面からのAIアプリの設定ファイルの書き換え
- アプリから外部のAIへの接続
