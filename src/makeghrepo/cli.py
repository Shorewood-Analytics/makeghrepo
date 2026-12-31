"""makeghrepo [NAME] [LANGUAGE]... [--private]"""

from __future__ import annotations

import json
import re
import sys
from enum import StrEnum
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Annotated

import typer

from makeghrepo import inputs, names

app = typer.Typer(add_completion=True, context_settings={"help_option_names": ["-h", "--help"]})
LANGS = inputs.LANGS


class ProjectLicense(StrEnum):
    NONE = "none"
    MIT = "MIT"


def _version() -> str:
    try:
        return version("makeghrepo")
    except PackageNotFoundError:
        return "unknown"


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"makeghrepo {_version()}")
        raise typer.Exit()


def fail(msg: str) -> typer.Exit:
    typer.secho(msg, fg=typer.colors.RED, err=True)
    return typer.Exit(1)


def _project_name(raw: str, langs: list[str]) -> str:
    name = names.validate_name(names.normalize_name(raw))
    strict = [lang for lang in langs if LANGS[lang].leading_letter]
    if strict and not name[0].isalpha():
        raise ValueError(
            f"{name!r} can't be a {strict[0]} package name: it must start with a letter. "
            "Pick another name"
        )
    return name


@app.command(
    help="Create a shared workflow library through GitHub Actions. Repeat to resume.\n\n"
    f"Offline --render language options: {', '.join(LANGS)}.",
)
def main(
    words: Annotated[
        list[str] | None, typer.Argument(metavar="[NAME] [LANGUAGE]...", show_default=False)
    ] = None,
    private: Annotated[
        bool,
        typer.Option(
            "--private", "-p", help="Private, no Actions or publication to the public catalog."
        ),
    ] = False,
    lib: Annotated[
        bool,
        typer.Option("--lib", help="Use the library layout in offline Python previews"),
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
            help="Owner login or organization. Defaults to Shorewood-Analytics for cloud launches.",
        ),
    ] = None,
    collection: Annotated[
        str, typer.Option(help="Workflow collection repository.")
    ] = "Shorewood-Analytics/makeghrepo",
    agent: Annotated[
        str | None, typer.Option(help="Dedicated agent login with existing non-admin write access.")
    ] = None,
    president: Annotated[
        str | None, typer.Option(help="Self-requested, verified org president exception.")
    ] = None,
    catalog: Annotated[
        bool, typer.Option("--catalog", help="Read the versioned catalog as JSON.")
    ] = False,
    complete: Annotated[str | None, typer.Option(help="List matching public capabilities.")] = None,
    binding: Annotated[
        str | None, typer.Option(help="Verify an authorized private mapping for OWNER/NAME.")
    ] = None,
    invoke: Annotated[
        str | None, typer.Option(help="Dispatch a catalog capability with public JSON on stdin.")
    ] = None,
    refresh: Annotated[
        str | None, typer.Option(help="Refresh OWNER/REPO at its verified public main SHA.")
    ] = None,
    gui: Annotated[
        bool, typer.Option("--gui", help="Open the local launch dialog (requires Tk).")
    ] = False,
    author: Annotated[str | None, typer.Option("--author", hidden=True)] = None,
    description: Annotated[str | None, typer.Option("--description", hidden=True)] = None,
    year: Annotated[str | None, typer.Option("--year", hidden=True)] = None,
) -> None:
    from makeghrepo.cloud import api, bundle, contract
    from makeghrepo.cloud import catalog as resources
    from makeghrepo.cloud.launch import Plan, launch

    modes = sum(
        (
            catalog,
            complete is not None,
            binding is not None,
            invoke is not None,
            refresh is not None,
            gui,
        )
    )
    if modes:
        if (
            modes > 1
            or words
            or private
            or render
            or dry_run
            or lib
            or project_license
            or president is not None
            or agent is not None
            or any(v is not None for v in (author, description, year))
            or (owner is not None and not gui)
        ):
            raise fail("Select only one catalog or GUI operation without bootstrap arguments")
        try:
            if gui:
                from makeghrepo.gui import show

                show(owner or "Shorewood-Analytics", collection)
            elif refresh is not None:
                resources.refresh(collection, refresh, typer.echo)
            else:
                data = resources.read(collection)
                if binding is not None:
                    typer.echo(json.dumps(resources.binding(data, binding), sort_keys=True))
                elif complete is not None:
                    for match in resources.complete(data, complete):
                        typer.echo(match)
                else:
                    if invoke is not None:
                        text = sys.stdin.read(8193)
                        api.require(len(text.encode()) <= 8192, "Public input exceeds 8192 bytes")
                        data = resources.invoke(
                            data, invoke, json.loads(text), lambda line: typer.echo(line, err=True)
                        )
                    typer.echo(json.dumps(data, sort_keys=True))
        except (api.Blocked, ValueError, OSError, KeyError, TypeError) as exc:
            raise fail(
                str(exc) if isinstance(exc, api.Blocked) else "Invalid catalog request or response"
            ) from None
        return

    if any(contract.SENSITIVE.search(value) for value in words or []):
        raise fail("Remove sensitive data from the repository name or tool list")
    try:
        raw_name, langs = inputs.parse_words(list(words or []))
        if raw_name is not None:
            names.validate_name(names.normalize_name(raw_name))
    except ValueError as exc:
        raise fail(str(exc)) from exc
    if lib and "python" not in langs:
        raise fail("--lib only applies to python; add `python` to the language list")
    if dry_run and render is not None:
        raise fail("--dry-run cannot be combined with --render")
    if render is not None and (
        agent is not None or president is not None or collection != resources.DEFAULT
    ):
        raise fail("Cloud options cannot be combined with --render")
    if render is not None:
        from makeghrepo import scaffold

        try:
            name = _project_name(raw_name if raw_name is not None else "quiet-otter", langs)
            offline_owner = names.validate_owner(owner if owner is not None else "someone")
            scaffold.render(render, {
                "project_name": name,
                "package_name": names.package_name(name),
                "description": description if description is not None else "a test project",
                "author_name": author if author is not None else "Test User",
                "github_owner": offline_owner,
                "github_org": False,  # offline: no lookup, so previews show the personal text
                "year": year if year is not None else "2026",
                "private": private,
                "py_lib": lib,
                "project_license": (project_license or ProjectLicense.NONE).value,
                "languages": langs,
            })  # fmt: skip
        except (ValueError, OSError) as exc:
            raise fail(str(exc)) from exc
        typer.echo(f"rendered {render}")
        return
    if any(value is not None for value in (author, description, year)):
        raise fail("--author, --description and --year require --render")

    if raw_name is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]*", raw_name):
        raise fail("Use a repository name without owner, path, shell or control characters")
    if set(langs) - set(bundle.LANGUAGES):
        raise fail("Use --render for this language. The cloud library has a fixed toolchain.")
    try:
        plan = Plan(
            name=_project_name(raw_name or names.random_name(), langs),
            owner=owner if owner is not None else "Shorewood-Analytics",
            private=private,
            license=(project_license or ProjectLicense.NONE).value,
            president=president,
            agent=agent,
            collection=collection,
        )
    except ValueError as exc:
        raise fail(str(exc)) from exc
    if dry_run:
        typer.echo("Dry run only. No writes or network requests were made.")
        for line in plan.describe():
            typer.echo(line)
        typer.echo(
            "Unverified: GitHub identity, permissions, name availability and runner capacity."
        )
        return

    try:
        launch(plan, typer.echo)
    except (api.Blocked, OSError, ValueError, KeyError, TypeError) as exc:
        detail = (
            str(exc)
            if isinstance(exc, api.Blocked)
            else "Invalid response or inaccessible launch state"
        )
        raise fail(
            f"{detail}\nInspect https://github.com/{plan.repo} before cleanup. "
            f"Effects may be partial. Repeat with name {plan.name} and the same options to resume."
        ) from None
