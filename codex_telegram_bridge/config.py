from __future__ import annotations

import os
import re
import shlex
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


_TMUX_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class ConfigError(ValueError):
    pass


def read_env_file(path: Path) -> dict[str, str]:
    """Read a deliberately small .env subset without expanding shell syntax."""
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ConfigError(f"{path}:{number}: expected KEY=VALUE")
        key, value = line.split("=", 1)
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ConfigError(f"{path}:{number}: invalid environment name")
        value = value.strip()
        if value[:1] in {"'", '"'}:
            try:
                parsed = shlex.split(value, comments=False, posix=True)
            except ValueError as exc:
                raise ConfigError(f"{path}:{number}: {exc}") from exc
            if len(parsed) != 1:
                raise ConfigError(f"{path}:{number}: expected one quoted value")
            value = parsed[0]
        values[key] = value
    return values


def _boolean(value: str, name: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be true or false")


def _integer(value: str, name: str, minimum: int, maximum: int) -> int:
    try:
        result = int(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if not minimum <= result <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}")
    return result


@dataclass(frozen=True)
class Config:
    telegram_bot_token: str
    allowed_user_id: int
    chat_id: int
    tmux_socket: str = "codex"
    tmux_session: str = "codex"
    tail_lines: int = 80
    capture_lines: int = 120
    telegram_poll_timeout: int = 5
    auto_relay: bool = False
    auto_relay_stable_seconds: float = 4.0
    output_redaction: str = "basic"
    state_file: Path = Path("~/.local/state/codex-tmux-telegram-bridge/state.json")

    @property
    def exact_session_target(self) -> str:
        return f"={self.tmux_session}"


def load_config(env_file: Path, environ: Mapping[str, str] | None = None) -> Config:
    file_values = read_env_file(env_file)
    source = dict(file_values)
    source.update(dict(os.environ if environ is None else environ))

    def required(name: str) -> str:
        value = source.get(name, "").strip()
        if not value:
            raise ConfigError(f"{name} is required")
        return value

    token = required("TELEGRAM_BOT_TOKEN")
    try:
        allowed_user_id = int(required("TELEGRAM_ALLOWED_USER_ID"))
        chat_id = int(required("TELEGRAM_CHAT_ID"))
    except ValueError as exc:
        raise ConfigError("TELEGRAM_ALLOWED_USER_ID and TELEGRAM_CHAT_ID must be integers") from exc
    if allowed_user_id <= 0 or chat_id <= 0:
        raise ConfigError("the configured user and private chat IDs must be positive")

    socket = source.get("TMUX_SOCKET", "codex").strip()
    session = source.get("TMUX_SESSION", "codex").strip()
    for name, value in (("TMUX_SOCKET", socket), ("TMUX_SESSION", session)):
        if not _TMUX_NAME.fullmatch(value):
            raise ConfigError(f"{name} must match {_TMUX_NAME.pattern}")

    redaction = source.get("OUTPUT_REDACTION", "basic").strip().lower()
    if redaction not in {"basic", "off"}:
        raise ConfigError("OUTPUT_REDACTION must be basic or off")
    try:
        stable_seconds = float(source.get("AUTO_RELAY_STABLE_SECONDS", "4"))
    except ValueError as exc:
        raise ConfigError("AUTO_RELAY_STABLE_SECONDS must be a number") from exc
    if not 0 <= stable_seconds <= 300:
        raise ConfigError("AUTO_RELAY_STABLE_SECONDS must be between 0 and 300")

    return Config(
        telegram_bot_token=token,
        allowed_user_id=allowed_user_id,
        chat_id=chat_id,
        tmux_socket=socket,
        tmux_session=session,
        tail_lines=_integer(source.get("TAIL_LINES", "80"), "TAIL_LINES", 1, 2000),
        capture_lines=_integer(source.get("CAPTURE_LINES", "120"), "CAPTURE_LINES", 10, 5000),
        telegram_poll_timeout=_integer(
            source.get("TELEGRAM_POLL_TIMEOUT", "5"), "TELEGRAM_POLL_TIMEOUT", 1, 50
        ),
        auto_relay=_boolean(source.get("AUTO_RELAY", "false"), "AUTO_RELAY"),
        auto_relay_stable_seconds=stable_seconds,
        output_redaction=redaction,
        state_file=Path(source.get("STATE_FILE", str(Config.state_file))).expanduser(),
    )


def secret_file_warning(path: Path) -> str | None:
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        return None
    if mode & 0o077:
        return f"{path} is readable by group/others; run: chmod 600 {shlex.quote(str(path))}"
    return None
