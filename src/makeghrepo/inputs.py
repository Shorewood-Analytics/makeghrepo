"""Positional grammar backed by the installed, declarative keyword registry.

Only a non-reserved first word can be a repository name. All later words must
dispatch to an explicit operation. Registry values are data, never Python names
to import or evaluate; flags are separately parsed by Typer's fixed option schema.
"""

from __future__ import annotations

from collections.abc import Sequence
from types import MappingProxyType

from makeghrepo import names, registry

LANGS = registry.load()

# Reuse the TOML registry shared with the renderer. A second JSON copy would
# create another source of truth without changing the dispatch or trust boundary.
RESERVED_WORDS = MappingProxyType(
    {word: ("language", lang.id) for lang in LANGS.values() for word in (lang.id, *lang.aliases)}
)


def parse_words(words: list[str]) -> tuple[str | None, list[str]]:
    """Return the optional name and approved language actions, preserving order.

    A reserved first word configures its declared action and leaves the name
    unset. A non-reserved first word is only a name; it is validated separately,
    never retried as code or another command. Unknown later words are errors.
    Repeated aliases collapse to one action without changing the user's order.
    """
    if words and RESERVED_WORDS.get(words[0].lower()) is None:
        return words[0], parse_languages(words[1:])
    return None, parse_languages(words)


def parse_languages(words: list[str]) -> list[str]:
    """Resolve words that must all be reserved language actions (ids or aliases).

    The library API uses this for its explicit language list; parse_words uses it
    for every word after an optional name. Unknown words are errors.
    """
    languages: list[str] = []
    for word in words:
        match RESERVED_WORDS.get(word.lower()):
            case ("language", str(language)):
                if language not in languages:
                    languages.append(language)
            case None:
                raise ValueError(
                    f"unknown language/tool word {word!r}; only the first word can name a repo"
                )
            case _:
                raise ValueError("unsupported action in the installed keyword registry")
    return languages


def project_name(raw: str, langs: Sequence[str]) -> str:
    name = names.validate_name(names.normalize_name(raw))
    strict = [lang for lang in langs if LANGS[lang].leading_letter]
    if strict and not name[0].isalpha():
        raise ValueError(
            f"{name!r} can't be a {strict[0]} package name: it must start with a letter. "
            "Pick another name"
        )
    return name
