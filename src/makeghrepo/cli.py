"""makeghrepo [NAME] [LANGUAGE]... [--private]"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from makeghrepo import api, inputs, names

app = typer.Typer(add_completion=True, context_settings={"help_option_names": ["-h", "--help"]})
LANGS = inputs.LANGS


class ProjectLicense(StrEnum):
    NONE = "none"
    MIT = "MIT"


def _version() -> str:
    return api._version()


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"makeghrepo {_version()}")
        raise typer.Exit()


def fail(msg: str) -> typer.Exit:
    typer.secho(msg, fg=typer.colors.RED, err=True)
    return typer.Exit(1)


@app.command(
    help="Create a new GitHub repo, fully configured. Re-run the same command to resume.\n\n"
    f"Languages (any number, or none): {', '.join(LANGS)}.",
)
def main(
    words: Annotated[
        list[str] | None, typer.Argument(metavar="[NAME] [LANGUAGE]...", show_default=False)
    ] = None,
    private: Annotated[bool, typer.Option("--private")] = False,
    lib: Annotated[
        bool,
        typer.Option(
            "--lib", help="python: library layout, no console script (like uv init --lib)"
        ),
    ] = False,
    project_license: Annotated[
        ProjectLicense | None,
        typer.Option(
            "--license", help="Project license: none by default; MIT only when requested."
        ),
    ] = None,
    render: Annotated[
        Path | None,
        typer.Option(
            "--render", metavar="DIR", help="Render offline into DIR; no checks, repo or GitHub."
        ),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            "-n",
            help="Show the plan; write nothing, run nothing, no network. Not --render.",
        ),
    ] = False,
    show_version: Annotated[
        bool,
        typer.Option("--version", callback=_show_version, is_eager=True, help="Show the version."),
    ] = False,
    owner: Annotated[
        str | None,
        typer.Option(
            "--owner",
            metavar="LOGIN",
            help="Account or organization that owns the new repo (default: you, or "
            "$MAKEGHREPO_OWNER). With --render: the owner name in the preview.",
        ),
    ] = None,
    author: Annotated[str | None, typer.Option("--author", hidden=True)] = None,
    description: Annotated[str | None, typer.Option("--description", hidden=True)] = None,
    year: Annotated[str | None, typer.Option("--year", hidden=True)] = None,
) -> None:
    try:
        raw_name, langs = inputs.parse_words(list(words or []))
        # Reject invalid names before any authenticated gh operation. Normalization
        # is retained for compatibility; it never selects a different action. Apply
        # language-specific restrictions later: a resume uses its recorded languages.
        request = api._plan(
            raw_name,
            langs,
            owner=owner,
            private=private,
            lib=lib,
            license=project_license,
            description=description,
            author=author,
            year=year,
            offline_checks=False,
        )
    except ValueError as exc:  # includes api.InvalidInput
        raise fail(str(exc)) from exc
    if dry_run:
        # Offline by design (#154): the GitHub account, name availability and
        # resume state are reported as unverified instead of looked up.
        if render is not None:
            raise fail("--dry-run cannot be combined with --render; --render writes preview files")
        if any(value is not None for value in (author, description, year)):
            raise fail("--author, --description and --year require --render")
        try:
            if owner is not None:
                names.validate_owner(owner)  # the dry run has always checked this first
            planned = api.plan(
                raw_name, langs, owner=owner, private=private, lib=lib, license=project_license
            )
        except ValueError as exc:
            raise fail(str(exc)) from exc
        typer.echo(planned.describe())
        return

    if render is not None:
        try:
            preview = api.plan(
                raw_name,
                langs,
                owner=owner,
                private=private,
                lib=lib,
                license=project_license,
                description=description,
                author=author,
                year=year,
            )
            api.render(preview, render)
        except (ValueError, OSError) as exc:
            raise fail(str(exc)) from exc
        typer.echo(f"rendered {render}")
        return

    try:
        result = api.create(request, log=typer.echo)
    except api.MakeghrepoError as exc:
        raise fail(str(exc)) from exc
    typer.echo(f"\n{result.url}\ncd {result.path}")
    if result.failed_steps:
        typer.echo(
            f"{len(result.failed_steps)} step(s) failed. Fix, then re-run: makeghrepo {result.name}"
        )
        raise typer.Exit(2)
