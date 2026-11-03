# Codex CLI ↔ Telegram tmux bridge

A small, self-hosted Python bridge for controlling **one existing Codex CLI
session** from one private Telegram chat:

```text
Telegram ↔ long-polling Python bot ↔ one exact tmux pane ↔ Codex CLI
```

It does not call the OpenAI API, start Codex, create a second conversation,
change Codex authentication/model settings, or approve permissions. The Codex
CLI already running inside tmux remains the source of truth, and attaching over
SSH shows the same conversation.

## 第一次設定

以下步驟只需要做一次。

### 1. 準備名稱為 `codex` 的 tmux session

如果現有的 Codex 已經在 `codex` session 裡執行，可以跳過建立步驟。
一般 tmux 預設 socket 的建立方式是：

```bash
tmux new -s codex
codex
```

按 `Ctrl+B`、再按 `D` 可以 detach。之後回到同一個 Codex session：

```bash
tmux attach -t '=codex'
```

Bridge 要求這個 session 只有一個 live pane。可用以下命令確認：

```bash
tmux list-panes -s -t '=codex' \
  -F 'pane=#{pane_id} session=#{session_name} command=#{pane_current_command}'
```

如果你是用 `tmux -L codex new -s codex` 建立 session，後面的
`TMUX_SOCKET` 要填 `codex`，而不是 `default`。

### 2. 建立 Telegram bot

1. 在 Telegram 打開官方 `@BotFather`。
2. 傳送 `/newbot`，依指示設定名稱與以 `bot` 結尾的 username。
3. 保存 BotFather 提供的完整 token；格式是 `數字:密鑰`。
4. 用 bot 的 `@username` 打開私人聊天，按 **Start** 或傳送 `/start`。

`Payments` 是選配的收款功能，本 bridge 不需要設定。不要把 bot token
貼到 Telegram 訊息、issue 或 Git commit。

### 3. 安裝 bridge

```bash
cd ~/modelcorp/codex-tmux-telegram-bridge
python3 -m venv .venv
.venv/bin/python -m pip install -e .
cp .env.example .env
chmod 600 .env
```

編輯 `.env`，先填入 BotFather token，並指定 tmux target：

```dotenv
TELEGRAM_BOT_TOKEN=1234567890:replace-with-the-complete-token
TELEGRAM_ALLOWED_USER_ID=
TELEGRAM_CHAT_ID=

TMUX_SOCKET=default
TMUX_SESSION=codex
```

如果你是用 `tmux -L codex ...` 建立 tmux，請改成
`TMUX_SOCKET=codex`。

### 4. 自動取得 Telegram user ID 與 chat ID

確認已經在 bot 私人聊天傳過 `/start`，再執行：

```bash
.venv/bin/python scripts/configure_telegram_ids.py --env-file .env
```

工具只會選擇最新的私人 `/start`，將 user ID 與 chat ID 寫回 `.env`，
不會顯示 token。

### 5. 驗證設定

```bash
.venv/bin/codex-tmux-telegram-bridge --env-file .env --check
```

成功時會看到：

```text
configuration valid; exact target is pane %...
```

`--check` 只檢查設定與 tmux target，不會向 Codex 輸入文字。

## 日常啟動與操作

每次要使用 bridge 時，在 Codex tmux 以外的另一個 SSH terminal 執行：

```bash
cd ~/modelcorp/codex-tmux-telegram-bridge
.venv/bin/codex-tmux-telegram-bridge --env-file .env
```

看到以下訊息後保持程序運行：

```text
bridge started for tmux session codex
```

現在可以在 bot 的私人 Telegram 聊天使用：

- 普通文字：直接送進現有 Codex session；Codex 工作中也可以傳送 steering。
- `/status`：確認 bridge、tmux session 與 Codex pane。
- `/tail`：立即查看最近的 Codex terminal 輸出。
- `/interrupt`：在 Codex 明確顯示 active work 時送出 Ctrl+C。
- `/help`：顯示命令列表。

停止 bridge：回到執行 bridge 的 terminal 按 `Ctrl+C`。這只會停止 Telegram
bridge，不會停止或重啟 tmux/Codex。要回到同一個 Codex terminal：

```bash
tmux attach -t '=codex'
```

## What it does

- Forwards authorized private text through tmux `load-buffer` and
  `paste-buffer`; prompt text is stdin data, never a shell command.
- Uses Enter to preserve Codex's native behavior: submit while idle and steer
  while a turn is active. It does not add a bridge busy state or prompt queue.
- Captures recent visible terminal output for `/tail` and optionally relays
  stable terminal updates.
- Supports only `/start`, `/status`, `/tail`, `/interrupt`, and `/help`.
- Persists Telegram offsets/update IDs and output hashes, but never prompt or
  terminal bodies.
- Requires one configured session with exactly one live pane and re-verifies
  the pane before input.

Runtime dependencies are Python 3.10+ and tmux. The bridge uses only Python's
standard library. Telegram bot chats are not equivalent to local-terminal
confidentiality; use this bridge on corporate systems only with authorization.

## Telegram behavior

- Ordinary text: pasted into the configured Codex composer and submitted with
  Enter. While Codex is generating or executing a tool, current Codex CLI
  versions treat Enter as steering input.
- `/status`: reports bridge/session availability, the exact pane ID, and a
  conservative Codex availability hint. It does not guess idle vs busy.
- `/tail`: sends the configured number of recent terminal lines immediately.
- `/interrupt`: sends Ctrl+C only when the terminal visibly shows active work
  or a modal request. This guard matters because Ctrl+C can exit an idle Codex
  CLI.
- `/help` and `/start`: show the command list.

Unauthorized users, mismatched chats, non-private chats, and non-text updates
are ignored. Unknown slash commands are forwarded to Codex like ordinary text.

### Approval dialog safety exception

Codex 0.166.0's approval UI is modal: pasted text is ignored and Enter accepts
the selected option. Consequently, the bridge refuses an ordinary prompt while
it recognizes an approval modal. It never presses an approval choice. Resolve
the dialog locally, or explicitly use `/interrupt` to cancel the request, then
resend the prompt.

This is the one exception to immediate forwarding. Normal generation and tool
execution are not blocked. The behavior is version-sensitive, so re-run the
tests after upgrading Codex.

## Output privacy and synchronization

`/tail` is explicit and always available. Automatic relay is **off by default**
to avoid copying terminal secrets to Telegram. To opt in:

```dotenv
AUTO_RELAY=true
AUTO_RELAY_STABLE_SECONDS=4
OUTPUT_REDACTION=basic
```

Basic redaction masks common bot/API/GitHub/AWS tokens and labeled secrets.
It is best-effort, not a data-loss-prevention system. `OUTPUT_REDACTION=off`
disables it.

Codex is an interactive full-screen TUI. tmux exposes screen snapshots, not
semantic answer events. The bridge debounces snapshots, compares a rolling
capture, and suppresses identical content; redraws or terminal resizing can
still produce a repeated or partial snapshot. `/tail` is the reliable manual
fallback. This MVP intentionally does not read Codex JSONL metadata or stream
reasoning/tool events.

## Reliability model

- Telegram long polling uses bounded retries and exponential backoff.
- A local process lock prevents two bridge instances from consuming and
  injecting the same updates.
- Updates are processed serially and their offsets/IDs are atomically saved.
- tmux input is serialized and uses a private named paste buffer.
- A crash in the tiny interval between tmux delivery and saving the Telegram
  offset has an unknowable outcome. On an uncertain post-delivery Telegram
  failure, the bridge records the update rather than replaying it and risking
  duplicate Codex input.
- Restarting the bridge never restarts or terminates Codex. Auto-relay begins
  with a fresh baseline rather than dumping old terminal content.

## Tests

Unit tests mock Telegram and tmux:

```bash
python -m unittest discover -v
```

The safe smoke test creates a uniquely named disposable tmux socket with a fake
terminal, checks literal/multiline delivery and Ctrl+C targeting, then removes
only that disposable server:

```bash
PYTHONPATH=. python scripts/smoke_tmux.py
```

It does not contact Telegram, run Codex, or touch another tmux socket.

If a container sandbox forbids Unix sockets, the subprocess transport check
still exercises real argv/stdin boundaries against a fake tmux executable:

```bash
PYTHONPATH=. python scripts/smoke_subprocess_transport.py
```

Manual end-to-end procedure:

1. Run the smoke test above.
2. In a separate disposable socket, run
   `tmux -L codex-bridge-manual new -s bridge-manual` and start a harmless
   line-reading program such as `python -u tests/manual/fake_terminal.py`.
3. Temporarily set `TMUX_SOCKET=codex-bridge-manual` and
   `TMUX_SESSION=bridge-manual`; use `--check` first.
4. With mocked Telegram tests, verify idle input, the fake busy marker, output
   capture, and interrupt. Approval-modal behavior is covered by a unit fixture
   so no permission is ever approved.
5. Kill only the disposable server:
   `tmux -L codex-bridge-manual kill-server`.
6. Restore the production socket/session values before starting the real bot.

Never run development tests against the production Codex session.

## Optional systemd user service

Copy and edit [`examples/codex-tmux-telegram-bridge.service`](examples/codex-tmux-telegram-bridge.service).
The example expects the repository under `~/src`, the virtual environment under
`~/.venvs`, and a mode-0600 environment file at
`~/.config/codex-tmux-telegram-bridge.env`.

```bash
mkdir -p ~/.config/systemd/user
cp examples/codex-tmux-telegram-bridge.service ~/.config/systemd/user/
chmod 600 ~/.config/codex-tmux-telegram-bridge.env
systemctl --user daemon-reload
systemctl --user enable --now codex-tmux-telegram-bridge.service
journalctl --user -u codex-tmux-telegram-bridge.service
```

Logs contain operational events and errors, not prompt/output bodies or bot
tokens.

## Scope and acknowledgements

This is deliberately single-user, single-chat, single-session, text-only code.
There is no webhook, HTTP server, Redis/database, remote shell, auto approval,
media, voice, multi-agent layer, OpenAI API call, or Codex App Server.

See [`NOTICE.md`](NOTICE.md) for the upstream projects studied and the
MIT-license acknowledgement.
