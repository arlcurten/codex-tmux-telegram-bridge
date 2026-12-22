# Codex CLI ↔ Telegram tmux bridge

A small self-hosted bridge between one private Telegram chat and one existing
Codex CLI running in tmux. It does not start Codex, create another conversation,
call the OpenAI API, or change Codex settings.

## First-time setup

Requirements: Linux, Python 3.10+, tmux, and an installed/authenticated Codex
CLI.

### 1. Create a Telegram bot

1. Open the official `@BotFather` account in Telegram.
2. Send `/newbot` and follow its instructions.
3. Save the complete bot token.
4. Open a private chat with your new bot and press **Start**.

BotFather's payment options are not required.

### 2. Start Codex in tmux

If Codex is already running in the `codex` session, keep it running and skip
this step.

```bash
tmux new -s codex
codex
```

Detach with `Ctrl+B`, then `D`. The bridge expects exactly one live pane in
this session. To use a named socket instead, start tmux with
`tmux -L codex new -s codex`.

### 3. Install and configure the bridge

```bash
cd ~/[your_folder_name]/codex-tmux-telegram-bridge
python3 -m venv .venv
.venv/bin/python -m pip install -e .
cp .env.example .env
chmod 600 .env
```

Edit `.env`:

```dotenv
TELEGRAM_BOT_TOKEN=1234567890:replace-with-the-complete-token
TELEGRAM_ALLOWED_USER_ID=
TELEGRAM_CHAT_ID=

TMUX_SOCKET=default
TMUX_SESSION=codex
```

Use `TMUX_SOCKET=codex` if tmux was started with `tmux -L codex`.

After sending `/start` to the bot, detect your Telegram IDs:

```bash
.venv/bin/python scripts/configure_telegram_ids.py --env-file .env
```

Verify the exact target without sending input to Codex:

```bash
.venv/bin/codex-tmux-telegram-bridge --env-file .env --check
```

## Daily operation

Start the bridge from a separate SSH terminal:

```bash
cd ~/[your_folder_name]/codex-tmux-telegram-bridge
.venv/bin/codex-tmux-telegram-bridge --env-file .env
```

In the bot's private chat:

- Send text to prompt or steer the existing Codex session.
- `/status` checks the bridge and tmux target.
- `/tail` shows recent terminal output.
- `/interrupt` sends Ctrl+C to the Codex pane.
- `/help` shows the command list.

Stop the bridge with `Ctrl+C`; Codex and tmux keep running. Return to the same
terminal with `tmux attach -t '=codex'`, or with
`tmux -L codex attach -t '=codex'` when using the named socket.

## Architecture

```mermaid
flowchart LR
    T[Private Telegram chat] <-- Long polling --> B[Python bridge]
    B <-- Safe input and screen capture --> M[Configured tmux pane]
    M <--> C[Existing Codex CLI]
```

The bridge authorizes one user and private chat, targets one exact tmux pane,
and forwards text through tmux—not the Linux shell. Codex remains the source of
truth, including its steering, sandbox, and approval behavior. Approval dialogs
are never accepted automatically.

Automatic output relay is off by default; `/tail` remains available. To opt in,
set `AUTO_RELAY=true` and keep `OUTPUT_REDACTION=basic`. tmux output consists of
screen snapshots, so a redraw can occasionally produce partial output. Telegram
bot chats are not equivalent to local-terminal confidentiality.

## Tests and optional service

```bash
.venv/bin/python -m unittest discover -v
PYTHONPATH=. .venv/bin/python scripts/smoke_tmux.py
```

The smoke test uses a disposable tmux socket and never contacts Telegram or
Codex. A systemd user service example is available at
[`examples/codex-tmux-telegram-bridge.service`](examples/codex-tmux-telegram-bridge.service).
