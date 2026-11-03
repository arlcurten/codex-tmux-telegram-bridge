from __future__ import annotations

import unittest

from codex_telegram_bridge.output import OutputSynchronizer, Redactor, clean_terminal
from codex_telegram_bridge.telegram import split_message, utf16_units


class OutputTests(unittest.TestCase):
    def test_terminal_cleanup_and_redaction(self) -> None:
        text = "\x1b[31mhello\x1b[0m\r\napi_key=supersecret\n"
        self.assertEqual(Redactor()(clean_terminal(text)), "hello\napi_key=<redacted>")

    def test_duplicate_output_is_suppressed(self) -> None:
        now = [0.0]
        sync = OutputSynchronizer(stable_seconds=1, clock=lambda: now[0])
        self.assertIsNone(sync.observe("one\ntwo"))
        now[0] = 1
        self.assertIsNone(sync.observe("one\ntwo"))
        self.assertIsNone(sync.observe("one\ntwo\nthree"))
        now[0] = 2.1
        self.assertEqual(sync.observe("one\ntwo\nthree"), "three")
        self.assertIsNone(sync.observe("one\ntwo\nthree"))

    def test_redraw_falls_back_to_bounded_snapshot(self) -> None:
        now = [0.0]
        sync = OutputSynchronizer(stable_seconds=0, clock=lambda: now[0])
        sync.observe("old")
        sync.observe("changed")
        result = sync.observe("changed")
        self.assertEqual(result, "Terminal snapshot updated:\nchanged")

    def test_telegram_splitting_counts_utf16_units(self) -> None:
        text = ("😀" * 2500) + "\nend"
        chunks = split_message(text, limit=4000)
        self.assertGreater(len(chunks), 1)
        self.assertEqual("".join(chunks), text)
        self.assertTrue(all(utf16_units(chunk) <= 4000 for chunk in chunks))
