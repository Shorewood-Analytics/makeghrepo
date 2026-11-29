"""User defaults: the default repository owner and merge methods.

Stored in ``$MAKEGHREPO_CONFIG``, else ``$XDG_CONFIG_HOME/makeghrepo/config.toml``,
else ``~/.config/makeghrepo/config.toml``. The file holds two non-secret values and is
validated on every read and write; an unreadable or invalid file is an error, never
silently ignored, because a wrong default owner would publish a repository under the
wrong account.

Precedence for the owner is ``--owner``, then ``$MAKEGHREPO_OWNER``, then this file,
then the authenticated user.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from makeghrepo import names

MERGE_METHODS = ("squash", "merge", "rebase")
# New repositories enable every merge method (roadmap #9). Repositories created before
# this setting existed were squash-only and keep that until someone reconciles them.
DEFAULT_MERGE_METHODS: tuple[str, ...] = MERGE_METHODS
LEGACY_MERGE_METHODS: tuple[str, ...] = ("squash",)


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    owner: str | None = None
    merge_methods: tuple[str, ...] | None = None  # None: not configured


def config_path() -> Path:
    explicit = os.environ.get("MAKEGHREPO_CONFIG")
    if explicit:
        return Path(explicit).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "makeghrepo" / "config.toml"


def parse_merge_methods(raw: str | list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """Validate a comma-separated string or a sequence; return the canonical order.

    ``all`` means every method. Duplicates collapse; order is always squash, merge,
    rebase so equal choices compare equal (the resume marker relies on that).
    """
    items = [p.strip().lower() for p in (raw.split(",") if isinstance(raw, str) else raw)]
    items = [p for p in items if p]
    if items == ["all"]:
        items = list(MERGE_METHODS)
    unknown = [p for p in items if p not in MERGE_METHODS]
    if unknown or not items:
        raise ConfigError(
            f"invalid merge method(s) {', '.join(unknown) or '(none)'}; "
            f"choose from {', '.join(MERGE_METHODS)} or 'all'"
        )
    return tuple(m for m in MERGE_METHODS if m in items)


def load(path: Path | None = None) -> Config:
    path = path or config_path()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Config()
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    unknown = sorted(set(data) - {"owner", "merge_methods"})
    if unknown:
        raise ConfigError(f"{path}: unknown setting(s) {', '.join(unknown)}")
    owner = data.get("owner")
    methods = data.get("merge_methods")
    try:
        if owner is not None:
            if not isinstance(owner, str):
                raise ValueError("owner must be a string")
            owner = names.validate_owner(owner)
        if methods is not None:
            if not isinstance(methods, list) or not all(isinstance(m, str) for m in methods):
                raise ValueError("merge_methods must be a list of strings")
            methods = parse_merge_methods(methods)
    except ValueError as exc:  # includes ConfigError
        raise ConfigError(f"{path}: {exc}") from exc
    return Config(owner=owner, merge_methods=methods)


def save(config: Config, path: Path | None = None) -> Path:
    """Write ``config`` atomically with owner-only permissions; return the path."""
    path = path or config_path()
    lines = ["# makeghrepo defaults. Safe to edit; contains no secrets.\n"]
    if config.owner is not None:
        lines.append(f'owner = "{names.validate_owner(config.owner)}"\n')
    if config.merge_methods is not None:
        methods = ", ".join(f'"{m}"' for m in parse_merge_methods(config.merge_methods))
        lines.append(f"merge_methods = [{methods}]\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("".join(lines))
    os.replace(tmp, path)
    return path
