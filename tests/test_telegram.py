from __future__ import annotations

import json
import unittest
import urllib.parse

from codex_telegram_bridge.telegram import TelegramClient


class Response:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self) -> bytes:
        return json.dumps({"ok": True, "result": []}).encode()


class TelegramClientTests(unittest.TestCase):
    def test_long_poll_uses_telegram_timeout_and_local_request_timeout(self) -> None:
        captured = {}

        def opener(request, **kwargs):
            captured["body"] = urllib.parse.parse_qs(request.data.decode())
            captured["timeout"] = kwargs["timeout"]
            return Response()

        client = TelegramClient("123:secret", opener=opener, sleeper=lambda _seconds: None)
        self.assertEqual(client.get_updates(42, 5), [])
        self.assertEqual(captured["timeout"], 15)
        self.assertEqual(captured["body"]["offset"], ["42"])
        self.assertEqual(captured["body"]["timeout"], ["5"])
        self.assertNotIn("timeout_param", captured["body"])
