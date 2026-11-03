from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from codex_telegram_bridge.bridge import Bridge, is_authorized
from codex_telegram_bridge.config import Config
from codex_telegram_bridge.state import BridgeState
from codex_telegram_bridge.state import InstanceAlreadyRunning, InstanceLock
from codex_telegram_bridge.tmux import SessionUnavailable


def message(*, user: int = 10, chat: int = 20, chat_type: str = "private", text: str = "hello"):
    return {"from": {"id": user}, "chat": {"id": chat, "type": chat_type}, "text": text}


class FakeTelegram:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    def send_message(self, chat_id: int, text: str) -> None:
        self.sent.append((chat_id, text))


class PollingTelegram(FakeTelegram):
    def __init__(self, stop_event: threading.Event) -> None:
        super().__init__()
        self.stop_event = stop_event

    def get_updates(self, _offset: int, _timeout: int):
        self.stop_event.set()
        duplicate = {"update_id": 7, "message": message(text="once")}
        return [duplicate, duplicate]


class FakeTmux:
    def __init__(self) -> None:
        self.forwarded: list[str] = []
        self.interrupted = 0
        self.missing = False

    def resolve_pane(self):
        if self.missing:
            raise SessionUnavailable("missing")
        return SimpleNamespace(pane_id="%1")

    def codex_availability(self):
        return ("yes", "codex")

    def capture(self, _lines: int) -> str:
        if self.missing:
            raise SessionUnavailable("missing")
        return "latest\noutput\n"

    def forward_text(self, text: str):
        if self.missing:
            raise SessionUnavailable("missing")
        self.forwarded.append(text)

    def interrupt(self):
        self.interrupted += 1


class BridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Config(
            telegram_bot_token="secret",
            allowed_user_id=10,
            chat_id=20,
            state_file=Path(self.temp.name) / "state.json",
        )
        self.telegram = FakeTelegram()
        self.tmux = FakeTmux()
        self.bridge = Bridge(self.config, self.telegram, self.tmux, BridgeState())

    def test_authorization_requires_user_chat_and_private_type(self) -> None:
        self.assertTrue(is_authorized(message(), 10, 20))
        self.assertFalse(is_authorized(message(user=11), 10, 20))
        self.assertFalse(is_authorized(message(chat=21), 10, 20))
        self.assertFalse(is_authorized(message(chat_type="group"), 10, 20))

    def test_unauthorized_message_is_ignored(self) -> None:
        self.bridge.handle_message(message(user=11))
        self.assertFalse(self.tmux.forwarded)
        self.assertFalse(self.telegram.sent)

    def test_ordinary_text_is_forwarded_unchanged(self) -> None:
        text = "first\nsecond"
        self.bridge.handle_message(message(text=text))
        self.assertEqual(self.tmux.forwarded, [text])

    def test_tail_sends_capture(self) -> None:
        self.bridge.handle_message(message(text="/tail"))
        self.assertEqual(self.telegram.sent[-1], (20, "latest\noutput"))

    def test_missing_session_returns_clear_error(self) -> None:
        self.tmux.missing = True
        self.bridge.handle_message(message(text="hello"))
        self.assertIn("unavailable", self.telegram.sent[-1][1])

    def test_interrupt_uses_tmux_client(self) -> None:
        self.bridge.handle_message(message(text="/interrupt"))
        self.assertEqual(self.tmux.interrupted, 1)


class RestartStateTests(unittest.TestCase):
    def test_restart_preserves_offset_dedup_and_no_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            state = BridgeState(offset=4, seen_update_ids=[1, 2, 3], last_output_hash="abc")
            state.mark_processed(4, path)
            loaded = BridgeState.load(path)
            self.assertEqual(loaded.offset, 5)
            self.assertEqual(loaded.seen_update_ids, [1, 2, 3, 4])
            self.assertEqual(loaded.last_output_hash, "abc")
            persisted = path.read_text(encoding="utf-8")
            self.assertNotIn("prompt", persisted)
            self.assertNotIn("terminal", persisted)

    def test_second_bridge_instance_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.lock"
            first = InstanceLock(path)
            second = InstanceLock(path)
            first.acquire()
            self.addCleanup(first.close)
            with self.assertRaises(InstanceAlreadyRunning):
                second.acquire()

    def test_duplicate_telegram_update_is_forwarded_once(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            stop_event = threading.Event()
            telegram = PollingTelegram(stop_event)
            tmux = FakeTmux()
            config = Config(
                telegram_bot_token="secret",
                allowed_user_id=10,
                chat_id=20,
                state_file=Path(directory) / "state.json",
            )
            bridge = Bridge(
                config, telegram, tmux, BridgeState(), stop_event=stop_event
            )
            bridge.run()
            self.assertEqual(tmux.forwarded, ["once"])
            self.assertEqual(BridgeState.load(config.state_file).offset, 8)
