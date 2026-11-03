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

## First-time setup

Complete these steps once.

### 1. Prepare the `codex` tmux session

If Codex is already running in a session named `codex`, skip the creation
step. To create the session on tmux's default socket:

```bash
tmux new -s codex
codex
```

Press `Ctrl+B`, then `D` to detach. To return to the same Codex session later:

```bash
tmux attach -t '=codex'
```

The bridge requires this session to have exactly one live pane. Check it with:

```bash
tmux list-panes -s -t '=codex' \
  -F 'pane=#{pane_id} session=#{session_name} command=#{pane_current_command}'
```

If you created the session with `tmux -L codex new -s codex`, set
`TMUX_SOCKET=codex` instead of `TMUX_SOCKET=default` below.

### 2. Create a Telegram bot

1. Open the official `@BotFather` account in Telegram.
2. Send `/newbot`, then choose a display name and a username ending in `bot`.
3. Save the complete token from BotFather. Its format is `numbers:secret`.
4. Open a private chat with the bot by its `@username`, then press **Start**
   or send `/start`.

The BotFather **Payments** option is unrelated and not required. Never paste
the bot token into Telegram messages, issues, or Git commits.

### 3. Install the bridge

```bash
cd ~/modelcorp/codex-tmux-telegram-bridge
python3 -m venv .venv
.venv/bin/python -m pip install -e .
cp .env.example .env
chmod 600 .env
```

Edit `.env`, add the BotFather token, and configure the tmux target:

```dotenv
TELEGRAM_BOT_TOKEN=1234567890:replace-with-the-complete-token
TELEGRAM_ALLOWED_USER_ID=
TELEGRAM_CHAT_ID=

TMUX_SOCKET=default
TMUX_SESSION=codex
```

If you created tmux with `tmux -L codex ...`, use `TMUX_SOCKET=codex`.

### 4. Detect the Telegram user ID and chat ID

After sending `/start` in the bot's private chat, run:

```bash
.venv/bin/python scripts/configure_telegram_ids.py --env-file .env
```

The helper selects the latest private `/start` update and writes its user ID
and chat ID to `.env`. It does not display the token.

### 5. Validate the configuration

```bash
.venv/bin/codex-tmux-telegram-bridge --env-file .env --check
```

On success, it prints:

```text
configuration valid; exact target is pane %...
```

`--check` only validates the configuration and tmux target. It does not send
input to Codex.

## Daily startup and operation

Whenever you want to use the bridge, run it from a separate SSH terminal—not
from inside the Codex tmux session:

```bash
cd ~/modelcorp/codex-tmux-telegram-bridge
.venv/bin/codex-tmux-telegram-bridge --env-file .env
```

Keep the process running after this message appears:

```text
bridge started for tmux session codex
```

You can now use the bot's private Telegram chat:

- Ordinary text is sent directly to the existing Codex session. You can also
  send steering instructions while Codex is working.
- `/status` checks the bridge, tmux session, and Codex pane.
- `/tail` immediately shows recent Codex terminal output.
- `/interrupt` sends Ctrl+C when Codex visibly has active work.
- `/help` shows the command list.

To stop the bridge, press `Ctrl+C` in the terminal where it is running. This
stops only the Telegram bridge; it does not stop or restart tmux or Codex. To
return to the same Codex terminal:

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
