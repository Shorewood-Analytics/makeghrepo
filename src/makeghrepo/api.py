"""Offline planning and rendering for the shared template registry."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from makeghrepo import config, inputs, names


class InvalidInput(ValueError):
    """A template option or combination is invalid."""


@dataclass(frozen=True)
class Plan:
    """A scaffold request. Rendering uses only these options and an explicit directory."""

    name: str | None = None
    languages: tuple[str, ...] = ()
    owner: str | None = None
    private: bool = False
    lib: bool = False
    license: str | None = None
    description: str | None = None
    author: str | None = None
    year: str | None = None
    release_assets: bool = False
    merge_methods: tuple[str, ...] = config.DEFAULT_MERGE_METHODS
    no_ci: bool = False
    no_pr: bool = False

    def __post_init__(self) -> None:
        try:
            if isinstance(self.languages, str):
                raise TypeError("languages must be a sequence of words, not a single string")
            if not all(isinstance(word, str) for word in self.languages):
                raise InvalidInput("language names must be strings")
            langs = tuple(inputs.parse_languages(list(self.languages)))
            object.__setattr__(self, "languages", langs)
            if self.name is not None:
                if self.name.lower() in inputs.RESERVED_WORDS:
                    raise InvalidInput(f"{self.name!r} is a language word, not a repo name")
                object.__setattr__(self, "name", inputs.project_name(self.name, langs))
            if self.owner is not None:
                names.validate_owner(self.owner)
            for field in ("private", "lib", "release_assets", "no_ci", "no_pr"):
                if type(getattr(self, field)) is not bool:
                    raise InvalidInput(f"{field} must be a boolean")
            if self.lib and "python" not in langs:
                raise InvalidInput(
                    "--lib only applies to python; add `python` to the language list"
                )
            if self.private and (self.no_ci or self.no_pr):
                raise InvalidInput("--no-ci and --no-pr only apply to public repositories")
            if self.license not in (None, "none", "MIT"):
                raise InvalidInput(f"unsupported license {self.license!r}; choose MIT or none")
            object.__setattr__(
                self, "merge_methods", config.parse_merge_methods(self.merge_methods)
            )
        except (ValueError, AttributeError) as exc:
            raise InvalidInput(str(exc)) from exc


def plan(name: str | None = None, languages: Sequence[str] = (), **options) -> Plan:
    """Resolve language aliases and validate a template selection without effects."""
    if isinstance(languages, str):
        raise TypeError("languages must be a sequence of words, not a single string")
    return Plan(name, tuple(languages), **options)


def render(plan: Plan, dest: Path) -> None:
    """Render the same files as CLI --render into an empty or absent directory."""
    from makeghrepo import scaffold

    name = plan.name or "quiet-otter"
    scaffold.render(dest, {
        "project_name": name,
        "package_name": names.package_name(name, python="python" in plan.languages),
        "description": plan.description if plan.description is not None else "a test project",
        "author_name": plan.author if plan.author is not None else "Test User",
        "github_owner": plan.owner or "someone",
        "github_org": False,
        "year": plan.year if plan.year is not None else "2026",
        "private": plan.private,
        "no_ci": plan.no_ci,
        "no_pr": plan.no_pr,
        "py_lib": plan.lib,
        "project_license": plan.license or "none",
        "merge_methods": list(plan.merge_methods),
        "release_assets": plan.release_assets,
        "languages": list(plan.languages),
    })  # fmt: skip
