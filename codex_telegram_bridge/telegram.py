from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable


LOG = logging.getLogger(__name__)
TELEGRAM_TEXT_LIMIT = 4096


class TelegramError(RuntimeError):
    pass


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def split_message(text: str, limit: int = 4000) -> list[str]:
    if not text:
        return ["(empty)"]
    chunks: list[str] = []
    remaining = text
    while utf16_units(remaining) > limit:
        units = 0
        end = 0
        preferred = -1
        for index, char in enumerate(remaining):
            weight = 2 if ord(char) > 0xFFFF else 1
            if units + weight > limit:
                break
            units += weight
            end = index + 1
            if char == "\n":
                preferred = end
        if preferred >= max(1, end // 3):
            end = preferred
        chunks.append(remaining[:end])
        remaining = remaining[end:]
    if remaining or not chunks:
        chunks.append(remaining)
    return chunks


class TelegramClient:
    def __init__(
        self,
        token: str,
        *,
        opener: Callable[..., Any] = urllib.request.urlopen,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._token = token
        self._base = f"https://api.telegram.org/bot{token}/"
        self._opener = opener
        self._sleep = sleeper

    def _safe_error(self, value: object) -> str:
        return str(value).replace(self._token, "<redacted-token>")[:500]

    def call(
        self, method: str, *, request_timeout: int = 20, attempts: int = 3, **params: Any
    ) -> Any:
        encoded = urllib.parse.urlencode(
            {key: json.dumps(value) if isinstance(value, (list, dict)) else value for key, value in params.items()}
        ).encode("utf-8")
        request = urllib.request.Request(
            self._base + method,
            data=encoded,
            headers={"User-Agent": "codex-tmux-telegram-bridge/0.1"},
            method="POST",
        )
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                with self._opener(request, timeout=request_timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                if not payload.get("ok"):
                    retry_after = ((payload.get("parameters") or {}).get("retry_after"))
                    if retry_after and attempt + 1 < attempts:
                        self._sleep(min(float(retry_after), 30.0))
                        continue
                    raise TelegramError(self._safe_error(payload.get("description", "Telegram API error")))
                return payload.get("result")
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                last_error = exc
                if attempt + 1 < attempts:
                    self._sleep(min(2**attempt, 8))
        raise TelegramError(self._safe_error(last_error or "Telegram request failed"))

    def get_updates(self, offset: int, poll_timeout: int) -> list[dict[str, Any]]:
        result = self.call(
            "getUpdates",
            request_timeout=poll_timeout + 10,
            attempts=2,
            offset=offset,
            timeout=poll_timeout,
            allowed_updates=["message"],
        )
        return result if isinstance(result, list) else []

    def send_message(self, chat_id: int, text: str) -> None:
        for chunk in split_message(text):
            self.call("sendMessage", chat_id=chat_id, text=chunk, disable_web_page_preview=True)
