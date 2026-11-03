from __future__ import annotations

import signal
import sys


def interrupted(_signum: int, _frame: object) -> None:
    print("INTERRUPTED", flush=True)


signal.signal(signal.SIGINT, interrupted)
print("FAKE_CODEX_READY", flush=True)
for line in sys.stdin:
    value = line.rstrip("\n")
    print(f"RECEIVED:{value}", flush=True)
    if value == "SHOW_BUSY":
        print("Working (1s • esc to interrupt)", flush=True)
