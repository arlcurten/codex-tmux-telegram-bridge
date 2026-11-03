from __future__ import annotations

import itertools
import os
import re
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable, Sequence


class TmuxError(RuntimeError):
    pass


class SessionUnavailable(TmuxError):
    pass


class AmbiguousTarget(TmuxError):
    pass


class ApprovalModalOpen(TmuxError):
    pass


class NotInterruptible(TmuxError):
    pass


@dataclass(frozen=True)
class Pane:
    pane_id: str
    session_name: str
    pid: int
    current_command: str
    dead: bool


def looks_like_approval(screen: str) -> bool:
    """Conservatively recognize current Codex approval option labels.

    Codex's approval overlay ignores pasted text and Enter accepts the selected
    choice. Refusing input here prevents an ordinary Telegram prompt from
    becoming an unintended approval.
    """
    tail = "\n".join(screen.splitlines()[-60:])
    yes = re.search(r"(?m)^\s*(?:›\s*)?(?:\d+[.)]\s*)?Yes, (?:proceed|just this once|grant|and )", tail)
    no = re.search(r"(?m)^\s*(?:›\s*)?(?:\d+[.)]\s*)?No, (?:continue|and |but )", tail)
    return bool(yes and no)


def looks_interruptible(screen: str) -> bool:
    lowered = screen.lower()
    return looks_like_approval(screen) or bool(
        re.search(r"\b(?:esc|ctrl\+c|ctrl-c) to interrupt\b", lowered)
        or ("working (" in lowered and "interrupt" in lowered)
    )


class TmuxClient:
    def __init__(
        self,
        socket_name: str,
        session_name: str,
        *,
        tmux_binary: str = "tmux",
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.socket_name = socket_name
        self.session_name = session_name
        self.tmux_binary = tmux_binary
        self.runner = runner
        self._lock = threading.Lock()
        self._buffers = itertools.count(1)

    @property
    def exact_session_target(self) -> str:
        return f"={self.session_name}"

    def _run(self, args: Sequence[str], input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        command = [self.tmux_binary, "-L", self.socket_name, *args]
        kwargs = {
            "capture_output": True,
            "text": True,
            "timeout": 15,
            "stdin": subprocess.DEVNULL,
        }
        if input_text is not None:
            kwargs.pop("stdin")
            kwargs["input"] = input_text
        try:
            result = self.runner(command, **kwargs)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SessionUnavailable("tmux command failed") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "tmux command failed").strip()
            raise SessionUnavailable(detail[:300])
        return result

    def resolve_pane(self) -> Pane:
        self._run(["has-session", "-t", self.exact_session_target])
        result = self._run(
            [
                "list-panes",
                "-s",
                "-t",
                self.exact_session_target,
                "-F",
                "#{pane_id}\t#{session_name}\t#{pane_pid}\t#{pane_current_command}\t#{pane_dead}",
            ]
        )
        panes: list[Pane] = []
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) != 5 or parts[1] != self.session_name:
                continue
            try:
                panes.append(Pane(parts[0], parts[1], int(parts[2]), parts[3], parts[4] == "1"))
            except ValueError:
                continue
        live = [pane for pane in panes if not pane.dead]
        if not live:
            raise SessionUnavailable(f"tmux session {self.session_name!r} has no live pane")
        if len(live) != 1:
            raise AmbiguousTarget(
                f"tmux session {self.session_name!r} has {len(live)} live panes; exactly one is required"
            )
        return live[0]

    def _assert_pane(self, pane: Pane) -> None:
        result = self._run(
            ["display-message", "-p", "-t", pane.pane_id, "#{session_name}\t#{pane_dead}"]
        )
        if result.stdout.strip() != f"{self.session_name}\t0":
            raise SessionUnavailable("configured tmux pane changed before delivery")

    def _capture_pane(self, pane: Pane, lines: int, *, visible_only: bool = False) -> str:
        args = ["capture-pane", "-p", "-J"]
        if not visible_only:
            args.extend(["-S", f"-{max(1, lines)}"])
        args.extend(["-t", pane.pane_id])
        return self._run(args).stdout

    def capture(self, lines: int) -> str:
        pane = self.resolve_pane()
        self._assert_pane(pane)
        return self._capture_pane(pane, lines)

    def capture_visible(self) -> str:
        pane = self.resolve_pane()
        self._assert_pane(pane)
        return self._capture_pane(pane, 0, visible_only=True)

    def forward_text(self, text: str) -> Pane:
        payload = text.rstrip("\n")
        if not payload:
            raise TmuxError("empty Telegram message")
        with self._lock:
            pane = self.resolve_pane()
            self._assert_pane(pane)
            if looks_like_approval(self._capture_pane(pane, 0, visible_only=True)):
                raise ApprovalModalOpen("Codex approval modal is open")
            buffer_name = f"codex-tg-{os.getpid()}-{next(self._buffers)}"
            self._run(["load-buffer", "-b", buffer_name, "-"], input_text=payload)
            try:
                self._assert_pane(pane)
                if looks_like_approval(self._capture_pane(pane, 0, visible_only=True)):
                    raise ApprovalModalOpen("Codex approval modal appeared before delivery")
                self._run(
                    ["paste-buffer", "-p", "-d", "-b", buffer_name, "-t", pane.pane_id]
                )
                self._assert_pane(pane)
                self._run(["send-keys", "-t", pane.pane_id, "Enter"])
            except Exception:
                try:
                    self._run(["delete-buffer", "-b", buffer_name])
                except TmuxError:
                    pass
                raise
            return pane

    def interrupt(self) -> Pane:
        with self._lock:
            pane = self.resolve_pane()
            self._assert_pane(pane)
            screen = self._capture_pane(pane, 0, visible_only=True)
            if not looks_interruptible(screen):
                raise NotInterruptible(
                    "Codex does not show an active operation; Ctrl+C was not sent because it can exit an idle CLI"
                )
            self._assert_pane(pane)
            self._run(["send-keys", "-t", pane.pane_id, "C-c"])
            return pane

    def codex_availability(self) -> tuple[str, str]:
        pane = self.resolve_pane()
        command = pane.current_command.strip()
        if command.lower() == "codex":
            return "yes", command
        if command.lower() in {"node", "codex.js"}:
            return "likely", command
        return "unknown", command or "-"
