from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from codex_telegram_bridge.config import ConfigError, load_config, secret_file_warning


class ConfigTests(unittest.TestCase):
    def test_loads_required_values_and_safe_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text(
                "TELEGRAM_BOT_TOKEN='123:secret'\n"
                "TELEGRAM_ALLOWED_USER_ID=10\n"
                "TELEGRAM_CHAT_ID=20\n",
                encoding="utf-8",
            )
            config = load_config(env_file, environ={})
            self.assertEqual(config.telegram_bot_token, "123:secret")
            self.assertFalse(config.auto_relay)
            self.assertEqual(config.output_redaction, "basic")

    def test_rejects_tmux_target_syntax(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text(
                "TELEGRAM_BOT_TOKEN=x\nTELEGRAM_ALLOWED_USER_ID=1\n"
                "TELEGRAM_CHAT_ID=1\nTMUX_SESSION=codex:other\n",
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_config(env_file, environ={})

    def test_warns_about_readable_secret_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("x", encoding="utf-8")
            path.chmod(0o644)
            self.assertIsNotNone(secret_file_warning(path))
