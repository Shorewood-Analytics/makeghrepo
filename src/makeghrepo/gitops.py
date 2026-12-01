"""Local git operations by shelling out to the ``git`` CLI (standard library only)."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from contextlib import suppress
from pathlib import Path

REMOTE_LOOKUP_TIMEOUT = 30  # seconds for the read-only remote main probe
MARKER = "makeghrepo.json"  # lives inside .git, so it is never committed or pushed


class GitError(RuntimeError):
    """A ``git`` invocation failed, timed out, or could not start.

    ``returncode`` is git's exit status, or None when git never ran (not installed).
    """

    def __init__(
        self,
        args: tuple[str, ...],
        returncode: int | None,
        stderr: str = "",
        *,
        timeout: float | None = None,
    ) -> None:
        self.args_ = args
        self.returncode = returncode
        self.stderr = stderr.strip()
        detail = f": {self.stderr}" if self.stderr else ""
        status = "could not run" if returncode is None else f"exited with {returncode}"
        if timeout is not None:
            status = f"timed out after {timeout:g} seconds"
        super().__init__(f"git {' '.join(args)} {status}{detail}")


def _git(
    *args: str, cwd: Path | None = None, check: bool = True, timeout: float | None = None
) -> subprocess.CompletedProcess[str]:
    """Run ``git <args>`` (in ``cwd`` when given) and return the finished process.

    Raises GitError on a non-zero exit when ``check`` is true, and always when git
    cannot be started. Output is decoded as UTF-8 with replacement so a stray byte
    in a path or message can never raise.
    """
    command = ["git", *(["-C", str(cwd)] if cwd is not None else []), *args]
    # A read-only lookup can block in an SSH or credential helper. Give timed
    # calls their own process group so cancellation also stops those children.
    separate_group = timeout is not None and os.name == "posix"
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", start_new_session=separate_group,
        )  # fmt: skip
    except OSError as exc:  # git missing or not executable
        raise GitError(args, None, str(exc)) from exc
    with process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except BaseException as exc:  # interrupted waits must still reap the child
            if separate_group:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            process.wait()
            if isinstance(exc, subprocess.TimeoutExpired):
                raise GitError(args, process.returncode, timeout=timeout) from exc
            raise
    if check and process.returncode != 0:
        raise GitError(args, process.returncode, stderr)
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


# Same pattern as the `repo` job in the generated ci.yml (a test keeps them in sync).
JUNK_PATTERN = (
    r"(^|/)(\.DS_Store|\.env(\..+)?|\.netrc|credentials\.json|secrets\.[^/]+|[^/]+\.((db|sqlite3?)"
    r"(-journal|-wal|-shm)?|duckdb(\.wal)?|mdb|accdb|dump|pgdump|pem|key|p12|pfx))$"
)
_JUNK = re.compile(JUNK_PATTERN, re.IGNORECASE)


def junk_files(names: list[str]) -> list[str]:
    """The paths CI would reject: OS junk, databases, private keys and .env files."""
    return [name for name in names if _JUNK.search(name) and not name.endswith(".env.example")]


def write_marker(path: Path, data: dict[str, object]) -> None:
    """Record that makeghrepo created this repo, and with what intent (visibility, languages)."""
    (path / ".git" / MARKER).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def read_marker(path: Path) -> dict[str, object] | None:
    """The marker written by write_marker, or None if missing, unreadable or not schema 1."""
    try:
        data = json.loads((path / ".git" / MARKER).read_text())
    except OSError, ValueError:
        return None
    if not isinstance(data, dict) or data.get("schema") != 1:
        return None
    langs = data.get("languages")
    if not isinstance(data.get("private"), bool) or not isinstance(langs, list):
        return None
    if not all(isinstance(lang, str) for lang in langs):
        return None
    return data


def author_from_git_config() -> tuple[str, str]:
    """Return (name, email) from the user's global git config, or empty strings."""

    def get(key: str) -> str:
        # Exit 1 just means "not set". Any other failure (git missing, unreadable
        # config) is also treated as unset: this only picks a display name.
        try:
            proc = _git("config", "--global", "--get", key, check=False)
        except GitError:
            return ""
        return proc.stdout.strip() if proc.returncode == 0 else ""

    return get("user.name"), get("user.email")


def init(path: Path) -> None:
    _git("init", "--quiet", "--initial-branch=main", str(path))


def ensure_identity(path: Path, name: str, email: str) -> None:
    """Set commit identity on this repo only, if none is set at any config level.

    A fresh host or CI runner often has no ``user.name``/``user.email`` configured
    anywhere, and ``git commit`` refuses to run without one. Ask ``git config``
    itself so the check matches what ``git commit`` will see, including
    ``GIT_CONFIG_*`` env vars. Never touch the user's global config: a plain
    ``git config <key> <value>`` writes to this repo's own ``.git/config``.
    """
    for key, value in (("user.name", name), ("user.email", email)):
        if _git("config", "--get", key, cwd=path, check=False).returncode != 0:
            _git("config", key, value, cwd=path)


def has_commits(path: Path) -> bool:
    return _git("rev-parse", "--verify", "--quiet", "HEAD", cwd=path, check=False).returncode == 0


def commit_all(path: Path, message: str = "setup") -> None:
    """``git add --all && git commit -m <message>``, refusing anything CI would reject."""
    _git("add", "--all", cwd=path)
    # -z: NUL-separated and unquoted, so unusual file names are checked as written.
    staged = _git("diff", "--cached", "--name-only", "-z", cwd=path).stdout
    junk = junk_files([name for name in staged.split("\0") if name])
    if junk:
        raise RuntimeError(f"refusing to commit junk or secrets: {', '.join(junk)}")
    # The git CLI honors hooks and commit signing.
    _git("commit", "-m", message, cwd=path)


def push_main(path: Path) -> None:
    _git("push", "-u", "origin", "main", cwd=path)


def validate_origin(path: Path, full_name: str) -> None:
    """Refuse a resume whose effective fetch or push URLs target another repo.

    A missing origin is normal after a failed create; create_repo adds it later.
    Ask git for expanded URLs so pushurl and insteadOf rewrites are checked too.
    Never print an unexpected URL: it could contain embedded credentials.
    """
    if "origin" not in _git("remote", cwd=path).stdout.split():
        return
    allowed = {
        f"{prefix}{full_name}{suffix}".casefold()
        for prefix in (
            "https://github.com/",
            "git@github.com:",
            "ssh://git@github.com/",
            "ssh://git@github.com:22/",
            "ssh://git@ssh.github.com:443/",
        )
        for suffix in ("", ".git")
    }
    for options in (("--all",), ("--push", "--all")):
        urls = _git("remote", "get-url", *options, "origin", cwd=path).stdout.splitlines()
        if not urls or any(url.rstrip("/").casefold() not in allowed for url in urls):
            raise RuntimeError(
                f"origin does not match {full_name}; restore its GitHub fetch and push URLs "
                "before resuming"
            )


def remote_has_main(path: Path) -> bool:
    """Check main without treating a failed lookup as an empty remote.

    A successful empty response permits the bootstrap push. Missing origins,
    authentication failures and unreachable remotes must stop a configuration
    retry, otherwise it could publish subsequent local commits.
    """
    result = _git("ls-remote", "--heads", "origin", "main", cwd=path, timeout=REMOTE_LOOKUP_TIMEOUT)
    return bool(result.stdout.strip())
