"""One private, atomic, credential-free launch receipt per account and target."""

from __future__ import annotations

import fcntl
import json
import os
import secrets
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .api import Blocked, require


class Receipt(dict):
    def __init__(self, path: Path, plan: dict):
        self.path = path
        require(not path.is_symlink(), "Refusing a linked launch receipt")
        if path.exists():
            meta = path.stat()
            require(
                stat.S_ISREG(meta.st_mode)
                and meta.st_uid == os.geteuid()
                and not meta.st_mode & 0o077,
                "Use an owner-only launch receipt",
            )
            try:
                super().__init__(json.loads(path.read_text()))
            except ValueError, TypeError:
                raise Blocked(f"Unreadable launch receipt. Inspect {path}") from None
            require(self.get("plan") == plan, f"Launch options changed. Inspect {path}")
        else:
            super().__init__(plan=plan, nonce=secrets.token_hex(16))
            self.save()

    def save(self, **values) -> None:
        self.update(values)
        with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False) as stream:
            json.dump(self, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stream.name, self.path)


@contextmanager
def receipt(repo: str, plan: dict):
    directory = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "makeghrepo"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    meta = directory.lstat()
    require(
        stat.S_ISDIR(meta.st_mode) and meta.st_uid == os.geteuid() and not meta.st_mode & 0o077,
        "Expected a private makeghrepo state directory owned by the caller",
    )
    stem = repo.lower().replace("/", "+")
    fd = os.open(directory / f"{stem}.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Blocked(f"Another launch is active for {repo}") from None
        yield Receipt(directory / f"{stem}.json", plan)
