from __future__ import annotations

import logging
import threading
from typing import Any

from .config import Config
from .output import OutputSynchronizer, Redactor, clean_terminal
from .state import BridgeState
from .telegram import TelegramClient, TelegramError
from .tmux import (
    AmbiguousTarget,
    ApprovalModalOpen,
    NotInterruptible,
    SessionUnavailable,
    TmuxClient,
    TmuxError,
)


LOG = logging.getLogger(__name__)

HELP = """Codex tmux remote

Send ordinary text to steer the existing Codex CLI session.
/status — bridge and tmux status
/tail — latest terminal output
/interrupt — send Ctrl+C to active Codex work
/help — show this help"""


def is_authorized(message: dict[str, Any], allowed_user_id: int, chat_id: int) -> bool:
    sender = message.get("from") if isinstance(message.get("from"), dict) else {}
    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    return (
        chat.get("type") == "private"
        and sender.get("id") == allowed_user_id
        and chat.get("id") == chat_id
    )


def command_name(text: str) -> str | None:
    first = text.strip().split(maxsplit=1)[0] if text.strip() else ""
    if not first.startswith("/"):
        return None
    name = first.split("@", 1)[0].lower()
    return name if name in {"/start", "/status", "/tail", "/interrupt", "/help"} else None


class Bridge:
    def __init__(
        self,
        config: Config,
        telegram: TelegramClient,
        tmux: TmuxClient,
        state: BridgeState,
        *,
        stop_event: threading.Event | None = None,
    ) -> None:
        self.config = config
        self.telegram = telegram
        self.tmux = tmux
        self.state = state
        self.stop_event = stop_event or threading.Event()
        self.redact = Redactor(config.output_redaction)
        self.sync = OutputSynchronizer(stable_seconds=config.auto_relay_stable_seconds)

    def send(self, text: str) -> None:
        self.telegram.send_message(self.config.chat_id, text)

    def _status(self) -> str:
        try:
            pane = self.tmux.resolve_pane()
            availability, command = self.tmux.codex_availability()
            return (
                "Bridge: running\n"
                "tmux session: available\n"
                f"configured session: {self.config.tmux_session}\n"
                f"target pane: {pane.pane_id}\n"
                f"Codex appears available: {availability} (foreground command: {command})"
            )
        except (SessionUnavailable, AmbiguousTarget) as exc:
            return (
                "Bridge: running\n"
                "tmux session: unavailable\n"
                f"configured session: {self.config.tmux_session}\n"
                f"detail: {exc}"
            )

    def _tail(self) -> None:
        output = self.redact(clean_terminal(self.tmux.capture(self.config.tail_lines)))
        self.send(output or "(terminal is empty)")

    def _forward(self, text: str) -> None:
        self.tmux.forward_text(text)

    def handle_message(self, message: dict[str, Any]) -> None:
        if not is_authorized(message, self.config.allowed_user_id, self.config.chat_id):
            LOG.debug("ignored unauthorized or non-private Telegram message")
            return
        text = message.get("text")
        if not isinstance(text, str) or not text.strip():
            return
        command = command_name(text)
        try:
            if command in {"/start", "/help"}:
                self.send(HELP)
            elif command == "/status":
                self.send(self._status())
            elif command == "/tail":
                self._tail()
            elif command == "/interrupt":
                self.tmux.interrupt()
                self.send("Ctrl+C sent to the configured Codex pane.")
            else:
                self._forward(text)
        except ApprovalModalOpen:
            self.send(
                "Codex is showing an approval dialog. The prompt was not sent because Enter could approve it. "
                "Resolve the approval locally, or use /interrupt to cancel the active request, then resend."
            )
        except NotInterruptible as exc:
            self.send(str(exc))
        except (SessionUnavailable, AmbiguousTarget) as exc:
            self.send(f"Configured tmux session is unavailable: {exc}")
        except TmuxError as exc:
            self.send(f"tmux delivery failed: {exc}")

    def handle_update(self, update: dict[str, Any]) -> None:
        message = update.get("message")
        if isinstance(message, dict):
            self.handle_message(message)

    def poll_output(self) -> None:
        if not self.config.auto_relay:
            return
        try:
            snapshot = self.redact(clean_terminal(self.tmux.capture(self.config.capture_lines)))
            delta = self.sync.observe(snapshot)
            if delta:
                self.send(delta)
            if self.sync.previous_hash and self.state.last_output_hash != self.sync.previous_hash:
                self.state.last_output_hash = self.sync.previous_hash
                self.state.save(self.config.state_file)
        except (SessionUnavailable, AmbiguousTarget):
            return
        except TelegramError as exc:
            LOG.warning("automatic terminal relay failed: %s", exc)

    def run(self) -> None:
        LOG.info("bridge started for tmux session %s", self.config.tmux_session)
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                updates = self.telegram.get_updates(
                    self.state.offset, self.config.telegram_poll_timeout
                )
                backoff = 1.0
                for update in sorted(
                    updates,
                    key=lambda value: value.get("update_id", -1)
                    if isinstance(value.get("update_id"), int)
                    else -1,
                ):
                    update_id = update.get("update_id")
                    if not isinstance(update_id, int):
                        continue
                    if update_id < self.state.offset or update_id in self.state.seen_update_ids:
                        self.state.offset = max(self.state.offset, update_id + 1)
                        self.state.save(self.config.state_file)
                        continue
                    try:
                        self.handle_update(update)
                    except TelegramError as exc:
                        # Delivery into tmux may already have happened. Do not replay an
                        # uncertain Telegram update and risk duplicate Codex input.
                        LOG.error("Telegram response failed after processing update: %s", exc)
                    except Exception:
                        LOG.exception("unexpected update-processing failure")
                    finally:
                        self.state.mark_processed(update_id, self.config.state_file)
                self.poll_output()
            except TelegramError as exc:
                LOG.warning("Telegram polling failed; retrying: %s", exc)
                self.stop_event.wait(backoff)
                backoff = min(backoff * 2, 30.0)
        LOG.info("bridge stopped; Codex and tmux were left running")
