from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # pragma: no cover - the supported deployment target is Linux
    fcntl = None


class InstanceAlreadyRunning(RuntimeError):
    pass


class InstanceLock:
    """Prevent two bridge processes from polling and injecting the same updates."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: Any = None

    def acquire(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._handle = self.path.open("a+", encoding="utf-8")
        os.chmod(self.path, 0o600)
        if fcntl is None:
            return
        try:
            fcntl.flock(self._handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self._handle.close()
            self._handle = None
            raise InstanceAlreadyRunning("another bridge process holds the state lock") from exc

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


@dataclass
class BridgeState:
    offset: int = 0
    seen_update_ids: list[int] = field(default_factory=list)
    last_output_hash: str = ""

    @classmethod
    def load(cls, path: Path) -> "BridgeState":
        try:
            raw: Any = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        seen = raw.get("seen_update_ids", [])
        try:
            offset = max(0, int(raw.get("offset", 0)))
        except (TypeError, ValueError):
            offset = 0
        return cls(
            offset=offset,
            seen_update_ids=[int(item) for item in seen if isinstance(item, int)][-128:]
            if isinstance(seen, list)
            else [],
            last_output_hash=str(raw.get("last_output_hash", ""))[:128],
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        payload = json.dumps(
            {
                "offset": self.offset,
                "seen_update_ids": self.seen_update_ids[-128:],
                "last_output_hash": self.last_output_hash,
            },
            separators=(",", ":"),
        )
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent, text=True)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                fd = -1
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            os.chmod(path, 0o600)
        finally:
            if fd >= 0:
                os.close(fd)
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    def mark_processed(self, update_id: int, path: Path) -> None:
        if update_id not in self.seen_update_ids:
            self.seen_update_ids.append(update_id)
            self.seen_update_ids = self.seen_update_ids[-128:]
        self.offset = max(self.offset, update_id + 1)
        self.save(path)
