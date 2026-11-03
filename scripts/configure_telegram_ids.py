#!/usr/bin/env python3
"""Fill the allowed Telegram user/chat IDs from the latest private /start."""

from __future__ import annotations

import argparse
import os
import re
import tempfile
from pathlib import Path

from codex_telegram_bridge.config import read_env_file
from codex_telegram_bridge.telegram import TelegramClient, TelegramError


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    path = args.env_file
    values = read_env_file(path)
    token = values.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing")
    if not re.fullmatch(r"\d{8,12}:[A-Za-z0-9_-]{20,}", token):
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN has the wrong format; copy the entire "
            "numbers:secret value from BotFather"
        )

    try:
        updates = TelegramClient(token).get_updates(0, 2)
    except TelegramError as exc:
        raise SystemExit(f"Telegram request failed: {exc}") from None

    starts: list[tuple[int, int, int]] = []
    for update in updates:
        message = update.get("message") if isinstance(update, dict) else None
        if not isinstance(message, dict):
            continue
        chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
        sender = message.get("from") if isinstance(message.get("from"), dict) else {}
        text = str(message.get("text") or "").split(maxsplit=1)
        if (
            chat.get("type") == "private"
            and text
            and text[0].split("@", 1)[0].lower() == "/start"
            and isinstance(sender.get("id"), int)
            and isinstance(chat.get("id"), int)
        ):
            starts.append((int(update.get("update_id", -1)), sender["id"], chat["id"]))
    if not starts:
        raise SystemExit("No private /start found. Send /start to the bot and retry.")

    _update_id, user_id, chat_id = max(starts)
    lines = path.read_text(encoding="utf-8").splitlines()
    replacements = {
        "TELEGRAM_ALLOWED_USER_ID": str(user_id),
        "TELEGRAM_CHAT_ID": str(chat_id),
    }
    found: set[str] = set()
    updated: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in replacements:
            line = f"{key}={replacements[key]}"
            found.add(key)
        updated.append(line)
    for key, value in replacements.items():
        if key not in found:
            updated.append(f"{key}={value}")

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent, text=True)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            handle.write("\n".join(updated) + "\n")
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass

    print(f"Configured Telegram user ID {user_id} and private chat ID {chat_id}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
