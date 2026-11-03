from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from typing import Callable


_ANSI = re.compile(
    r"(?:\x1B\][^\x07\x1B]*(?:\x07|\x1B\\)|\x1B[@-_][0-?]*[ -/]*[@-~])"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SECRET_PATTERNS = (
    re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9][A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bAKIA[A-Z0-9]{16}\b"),
)
_LABELED_SECRET = re.compile(
    r"(?i)\b(api[_-]?key|password|passwd|secret|token|otp)\s*([:=])\s*(\"[^\"]*\"|'[^']*'|\S+)"
)


def clean_terminal(text: str) -> str:
    text = _ANSI.sub("", text).replace("\r", "")
    text = _CONTROL.sub("", text)
    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


class Redactor:
    def __init__(self, mode: str = "basic") -> None:
        self.mode = mode

    def __call__(self, text: str) -> str:
        if self.mode == "off":
            return text
        for pattern in _SECRET_PATTERNS:
            text = pattern.sub("<redacted>", text)
        return _LABELED_SECRET.sub(r"\1\2<redacted>", text)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _new_content(previous: str, current: str, fallback_lines: int = 30) -> str:
    old = previous.splitlines()
    new = current.splitlines()
    limit = min(len(old), len(new))
    for overlap in range(limit, 0, -1):
        if old[-overlap:] == new[:overlap]:
            return "\n".join(new[overlap:]).strip()
    snapshot = "\n".join(new[-fallback_lines:]).strip()
    return f"Terminal snapshot updated:\n{snapshot}" if snapshot else ""


@dataclass
class OutputSynchronizer:
    stable_seconds: float = 4.0
    clock: Callable[[], float] = time.monotonic
    previous: str = ""
    previous_hash: str = ""
    candidate: str = ""
    candidate_since: float = 0.0
    initialized: bool = False

    def observe(self, raw: str) -> str | None:
        current = clean_terminal(raw)
        current_hash = digest(current)
        now = self.clock()
        if not self.initialized:
            self.initialized = True
            self.previous = current
            self.previous_hash = current_hash
            self.candidate = current
            self.candidate_since = now
            return None
        if current_hash == self.previous_hash:
            self.candidate = current
            self.candidate_since = now
            return None
        if current != self.candidate:
            self.candidate = current
            self.candidate_since = now
            return None
        if now - self.candidate_since < self.stable_seconds:
            return None
        delta = _new_content(self.previous, current)
        self.previous = current
        self.previous_hash = current_hash
        return delta or None
