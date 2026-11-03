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
standard library.

## 1. Create the Telegram bot and IDs

1. Open the official `@BotFather` chat in Telegram.
2. Send `/newbot`, choose its name and unique username, and copy the bot token.
3. Open a **private** chat with the new bot and send `/start`.
4. Obtain your numeric user/chat IDs. For a one-person private bot chat these
   are normally the same positive integer. A local `getUpdates` check avoids
   putting the token in shell history:

   ```bash
   read -rsp 'Bot token: ' TG_TOKEN; echo
   curl -sS "https://api.telegram.org/bot${TG_TOKEN}/getUpdates"
   unset TG_TOKEN
   ```

   In the latest private message, use `message.from.id` for
   `TELEGRAM_ALLOWED_USER_ID` and `message.chat.id` for `TELEGRAM_CHAT_ID`.

Treat the bot token as a password. Do not send it through Telegram or commit
it. Telegram bot chats are not equivalent to local-terminal confidentiality;
use this bridge on corporate systems only with authorization.

## 2. Prepare the existing Codex tmux session

If the intended session already exists, do not create another one. Confirm it
contains exactly one pane:

```bash
tmux -L codex list-panes -s -t '=codex' -F '#{pane_id} #{session_name} #{pane_current_command}'
```

For a new session, the normal setup is:

```bash
tmux -L codex new -s codex
codex
```

Detach with `Ctrl+B`, then `D`. Return to the identical session later with:

```bash
tmux -L codex attach -t '=codex'
```

The bridge never creates, kills, restarts, or detaches this session.

## 3. Install and configure

```bash
cd codex-tmux-telegram-bridge
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
cp .env.example .env
chmod 600 .env
```

Edit `.env`:

```dotenv
TELEGRAM_BOT_TOKEN=123456789:replace-me
TELEGRAM_ALLOWED_USER_ID=123456789
TELEGRAM_CHAT_ID=123456789
TMUX_SOCKET=codex
TMUX_SESSION=codex
```

Validate the exact tmux target without contacting Telegram or typing into the
pane:

```bash
codex-tmux-telegram-bridge --env-file .env --check
```

Then start the bridge:

```bash
codex-tmux-telegram-bridge --env-file .env
```

Stopping this process with `Ctrl+C` or SIGTERM stops only the bridge. tmux and
Codex remain running.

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
