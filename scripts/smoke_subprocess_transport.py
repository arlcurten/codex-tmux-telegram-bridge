#!/usr/bin/env python3
"""Exercise real subprocess/argv/stdin handling when tmux sockets are sandboxed."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from codex_telegram_bridge.tmux import TmuxClient


def main() -> int:
    fake = Path(__file__).resolve().parents[1] / "tests/manual/fake_tmux.py"
    with tempfile.TemporaryDirectory(prefix="codex-tg-subprocess-") as directory:
        log = Path(directory) / "calls.jsonl"
        marker = Path(directory) / "must-not-exist"
        previous_log = os.environ.get("FAKE_TMUX_LOG")
        previous_screen = os.environ.get("FAKE_TMUX_SCREEN")
        os.environ["FAKE_TMUX_LOG"] = str(log)
        os.environ["FAKE_TMUX_SCREEN"] = "Working (1s • esc to interrupt)"
        try:
            client = TmuxClient(
                "bridge-smoke-socket", "bridge-smoke", tmux_binary=str(fake)
            )
            prompt = f"line one\n$(touch {marker})"
            client.forward_text(prompt)
            client.capture(25)
            client.interrupt()
            calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            loads = [call for call in calls if call["args"][2] == "load-buffer"]
            sends = [call for call in calls if call["args"][2] == "send-keys"]
            captures = [call for call in calls if call["args"][2] == "capture-pane"]
            if len(loads) != 1 or loads[0]["input"] != prompt or marker.exists():
                raise RuntimeError("stdin/literal prompt transport check failed")
            if not any(call["args"][-2:] == ["%9", "Enter"] for call in sends):
                raise RuntimeError("submit target check failed")
            if not any(call["args"][-2:] == ["%9", "C-c"] for call in sends):
                raise RuntimeError("interrupt target check failed")
            if not any("-25" in call["args"] and call["args"][-1] == "%9" for call in captures):
                raise RuntimeError("capture target check failed")
            print("subprocess transport integration test passed")
            return 0
        finally:
            if previous_log is None:
                os.environ.pop("FAKE_TMUX_LOG", None)
            else:
                os.environ["FAKE_TMUX_LOG"] = previous_log
            if previous_screen is None:
                os.environ.pop("FAKE_TMUX_SCREEN", None)
            else:
                os.environ["FAKE_TMUX_SCREEN"] = previous_screen


if __name__ == "__main__":
    raise SystemExit(main())
