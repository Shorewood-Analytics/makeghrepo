"""User defaults: owner, merge methods, visibility, and where projects live locally.

Stored in ``$MAKEGHREPO_CONFIG``, else ``$XDG_CONFIG_HOME/makeghrepo/config.toml``,
else ``~/.config/makeghrepo/config.toml``. The file holds two non-secret values and is
validated on every read and write; an unreadable or invalid file is an error, never
silently ignored, because a wrong default owner would publish a repository under the
wrong account.

Precedence for the owner is ``--owner``, then ``$MAKEGHREPO_OWNER``, then this file,
then the authenticated user. The base directory is ``$MAKEGHREPO_DIR``, then this
file, then ``~/code/GitHub``. Nothing here names a particular owner or organization.
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from makeghrepo import names

MERGE_METHODS = ("merge", "squash", "rebase")  # GitHub order, as in the ruleset policy
# New repositories enable every merge method (roadmap #9). Repositories created before
# this setting existed were squash-only and keep that until someone reconciles them.
DEFAULT_MERGE_METHODS: tuple[str, ...] = MERGE_METHODS
LEGACY_MERGE_METHODS: tuple[str, ...] = ("squash",)


# Where a project lives under the base directory. Existing flat checkouts keep working:
# a non-flat layout still finds a project that this tool created in the flat location.
LAYOUTS = ("flat", "owner", "owner-visibility")
VISIBILITIES = ("public", "private")
DEFAULT_BASE_DIR = "~/code/GitHub"
DEFAULT_LAYOUT = "flat"
DEFAULT_VISIBILITY = "public"
_KEYS = {"owner", "merge_methods", "base_dir", "layout", "visibility"}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    owner: str | None = None
    merge_methods: tuple[str, ...] | None = None  # None: not configured
    base_dir: str | None = None
    layout: str | None = None
    visibility: str | None = None

    @property
    def private(self) -> bool:
        return (self.visibility or DEFAULT_VISIBILITY) == "private"


def parse_choice(value: object, choices: tuple[str, ...], what: str) -> str:
    if not isinstance(value, str) or value.lower() not in choices:
        raise ConfigError(f"invalid {what} {value!r}; choose from {', '.join(choices)}")
    return value.lower()


def parse_base_dir(value: object) -> str:
    """A non-empty absolute or ``~`` path, kept as written (``~`` expands at use)."""
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ConfigError("base_dir must be a non-empty path")
    value = value.strip()
    if not (value.startswith("~") or Path(value).is_absolute()):
        raise ConfigError(f"base_dir {value!r} must be absolute or start with ~")
    return value


def base_dir(cfg: Config) -> Path:
    """``$MAKEGHREPO_DIR``, else the saved base directory, else ``~/code/GitHub``."""
    raw = os.environ.get("MAKEGHREPO_DIR") or cfg.base_dir or DEFAULT_BASE_DIR
    return Path(raw).expanduser().resolve()


def project_dir(base: Path, layout: str | None, owner: str, name: str, private: bool) -> Path:
    """Where a new project goes. ``owner`` and ``name`` are validated logins/names."""
    layout = layout or DEFAULT_LAYOUT
    if layout == "owner":
        return base / owner / name
    if layout == "owner-visibility":
        return base / owner / ("private" if private else "public") / name
    return base / name


def candidate_dirs(base: Path, layout: str | None, owner: str, name: str) -> list[Path]:
    """Every place this project could already be, most specific first.

    The configured layout comes first, then the flat legacy location, so projects
    created before a layout was chosen are still found and resumed in place.
    """
    layout = layout or DEFAULT_LAYOUT
    found: list[Path] = []
    if layout == "owner-visibility":
        found += [base / owner / v / name for v in VISIBILITIES]
    elif layout == "owner":
        found.append(base / owner / name)
    found.append(base / name)
    return found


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
    unknown = sorted(set(data) - _KEYS)
    if unknown:
        raise ConfigError(f"{path}: unknown setting(s) {', '.join(unknown)}")
    owner = data.get("owner")
    methods = data.get("merge_methods")
    try:
        extra = {
            "base_dir": parse_base_dir(data["base_dir"]) if "base_dir" in data else None,
            "layout": parse_choice(data["layout"], LAYOUTS, "layout") if "layout" in data else None,
            "visibility": (
                parse_choice(data["visibility"], VISIBILITIES, "visibility")
                if "visibility" in data
                else None
            ),
        }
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
    return Config(owner=owner, merge_methods=methods, **extra)


def save(config: Config, path: Path | None = None) -> Path:
    """Write ``config`` atomically with owner-only permissions; return the path."""
    path = path or config_path()
    lines = ["# makeghrepo defaults. Safe to edit; contains no secrets.\n"]
    if config.owner is not None:
        lines.append(f'owner = "{names.validate_owner(config.owner)}"\n')
    if config.merge_methods is not None:
        methods = ", ".join(f'"{m}"' for m in parse_merge_methods(config.merge_methods))
        lines.append(f"merge_methods = [{methods}]\n")
    if config.base_dir is not None:
        lines.append(f"base_dir = {json.dumps(parse_base_dir(config.base_dir))}\n")
    if config.layout is not None:
        lines.append(f'layout = "{parse_choice(config.layout, LAYOUTS, "layout")}"\n')
    if config.visibility is not None:
        lines.append(
            f'visibility = "{parse_choice(config.visibility, VISIBILITIES, "visibility")}"\n'
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("".join(lines))
    os.replace(tmp, path)
    return path
