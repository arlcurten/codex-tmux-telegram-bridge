from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from pathlib import Path

from .bridge import Bridge
from .config import ConfigError, load_config, secret_file_warning
from .state import BridgeState, InstanceAlreadyRunning, InstanceLock
from .telegram import TelegramClient
from .tmux import TmuxClient


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Bridge one Codex tmux session to Telegram")
    result.add_argument("--env-file", type=Path, default=Path(".env"))
    result.add_argument("--check", action="store_true", help="validate config and tmux target, then exit")
    return result


def main() -> int:
    args = parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = load_config(args.env_file)
    except ConfigError as exc:
        logging.error("configuration error: %s", exc)
        return 2
    warning = secret_file_warning(args.env_file)
    if warning:
        logging.warning(warning)

    tmux = TmuxClient(config.tmux_socket, config.tmux_session)
    if args.check:
        try:
            pane = tmux.resolve_pane()
        except Exception as exc:  # diagnostic CLI path
            logging.error("tmux target unavailable: %s", exc)
            return 1
        logging.info("configuration valid; exact target is pane %s", pane.pane_id)
        return 0

    stop_event = threading.Event()
    instance_lock = InstanceLock(config.state_file.with_suffix(".lock"))
    try:
        instance_lock.acquire()
    except InstanceAlreadyRunning as exc:
        logging.error("%s", exc)
        return 1

    def stop(_signum: int, _frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    bridge = Bridge(
        config,
        TelegramClient(config.telegram_bot_token),
        tmux,
        BridgeState.load(config.state_file),
        stop_event=stop_event,
    )
    try:
        bridge.run()
        return 0
    finally:
        instance_lock.close()


if __name__ == "__main__":
    sys.exit(main())
