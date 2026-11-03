#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> int:
    args = sys.argv[1:]
    action = args[2] if len(args) > 2 else ""
    input_text = sys.stdin.read() if action == "load-buffer" else ""
    log = Path(os.environ["FAKE_TMUX_LOG"])
    with log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"args": args, "input": input_text}) + "\n")
    if action == "list-panes":
        print("%9\tbridge-smoke\t123\tcodex\t0")
    elif action == "display-message":
        print("bridge-smoke\t0")
    elif action == "capture-pane":
        print(os.environ.get("FAKE_TMUX_SCREEN", "Working (1s • esc to interrupt)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
