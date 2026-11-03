#!/usr/bin/env python3
from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from codex_telegram_bridge.tmux import TmuxClient


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, check=False, capture_output=True, text=True)
    if check and result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"command failed ({result.returncode}): {detail}")
    return result


def main() -> int:
    socket_name = f"codex-tg-smoke-{os.getpid()}"
    session_name = "bridge-smoke"
    marker = Path(tempfile.gettempdir()) / f"codex-tg-shell-marker-{os.getpid()}"
    fake = Path(__file__).resolve().parents[1] / "tests/manual/fake_terminal.py"
    previous_tmpdir = os.environ.get("TMUX_TMPDIR")
    with tempfile.TemporaryDirectory(prefix="codex-tg-tmux-") as socket_dir:
        os.environ["TMUX_TMPDIR"] = socket_dir
        command = shlex.join([sys.executable, "-u", str(fake)])
        try:
            run(
                "tmux",
                "-L",
                socket_name,
                "new-session",
                "-d",
                "-s",
                session_name,
                command,
            )
            client = TmuxClient(socket_name, session_name)
            time.sleep(0.2)
            client.forward_text(f"literal $(touch {marker})")
            client.forward_text("line one\nline two")
            client.forward_text("SHOW_BUSY")
            time.sleep(0.3)
            before = client.capture(80)
            if marker.exists() or "RECEIVED:literal $(touch" not in before:
                raise RuntimeError("safe forwarding check failed")
            if "RECEIVED:line one" not in before or "RECEIVED:line two" not in before:
                raise RuntimeError("multiline forwarding check failed")
            client.interrupt()
            time.sleep(0.2)
            after = client.capture(80)
            if "INTERRUPTED" not in after:
                raise RuntimeError("Ctrl+C targeting check failed")
            print("disposable tmux smoke test passed")
            return 0
        finally:
            run("tmux", "-L", socket_name, "kill-server", check=False)
            marker.unlink(missing_ok=True)
            if previous_tmpdir is None:
                os.environ.pop("TMUX_TMPDIR", None)
            else:
                os.environ["TMUX_TMPDIR"] = previous_tmpdir


if __name__ == "__main__":
    raise SystemExit(main())
