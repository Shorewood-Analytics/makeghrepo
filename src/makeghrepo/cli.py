"""Create or resume a project with one policy from parsing through publication.

The CLI is the junction between local project generation and GitHub enforcement.
With no options, both policy bools are False: templates describe required PRs/CI
and configuration builds both rules. With --no-ci, only the check requirement is
omitted; the generated workflows and the PR/review-thread requirement remain.
With --no-pr, direct pushes are permitted but still need CI unless --no-ci is
also selected. Keeping these choices independent avoids contradictory promises.

Offline rendering passes the choices straight to the shared template and stops.
Creation passes them to that same renderer, then records them before local checks
can fail. Resume restores the original marker choices before any mutation; it
never rewrites generated text or treats an omitted flag as a change of policy.
Finally, GitHub configuration applies the effective choices to new rules while
refusing to weaken stricter live policy. That last refusal matters: the marker is
our retry record, not authority to undo a repository owner's later decisions.
Rust follows this same flow, with shared templates and offline parity tests.
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from enum import StrEnum
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Annotated

import typer

from makeghrepo import config, inputs, names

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


def _parse_methods(raw: str | None) -> tuple[str, ...] | None:
    try:
        return None if raw is None else config.parse_merge_methods(raw)
    except config.ConfigError as exc:
        raise fail(str(exc)) from exc


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _existing_dirs(base: Path, layout: str | None, owner: str, name: str) -> list[Path]:
    """Existing project folders for owner/name under the configured layout.

    A flat legacy folder only counts when its resume marker names this owner and
    name, so an unrelated folder that happens to share the name is never adopted.
    """
    from makeghrepo import gitops

    found = []
    for path in config.candidate_dirs(base, layout, owner, name):
        if not path.exists():
            continue
        if path == base / name and (layout or config.DEFAULT_LAYOUT) != "flat":
            marker = gitops.read_marker(path)
            if not marker or marker.get("owner") != owner or marker.get("name") != name:
                continue
        found.append(path)
    return found


def _onboard(
    owner: str | None,
    methods: tuple[str, ...] | None,
    *,
    base_dir: str | None = None,
    layout: str | None = None,
    visibility: str | None = None,
) -> config.Config:
    """Choose and save the default owner/organization and merge methods.

    Asks only when a terminal is attached; otherwise ``--owner`` must be given.
    The owner is verified against GitHub (yours, or an organization) before saving.
    GitHub still enforces who may create repositories in an organization at creation.
    """
    from makeghrepo import github

    try:
        current = config.load()
        user = names.validate_owner(github.current_user())
        if owner is None:
            if not _interactive():
                raise ValueError("no terminal: pass --owner LOGIN to set the default owner")
            choices = [user, *[o for o in github.user_orgs() if o.lower() != user.lower()]]
            typer.echo("Who should own new repositories by default?")
            for number, login in enumerate(choices, 1):
                typer.echo(f"  {number}. {login}" + ("  (your account)" if login == user else ""))
            default = next(
                (i for i, c in enumerate(choices, 1) if c.lower() == (current.owner or "").lower()),
                1,
            )
            pick = 0
            while not 1 <= pick <= len(choices):
                pick = typer.prompt("Choose a number", type=int, default=default)
            owner = choices[pick - 1]
        owner = names.validate_owner(owner)
        if owner.lower() != user.lower() and github.owner_type(owner) != "Organization":
            raise ValueError(f"{owner} is another user's account; choose yours or an organization")
        if methods is None:
            methods = current.merge_methods or config.DEFAULT_MERGE_METHODS
            if _interactive():
                answer = typer.prompt(
                    f"Merge methods to enable on new repos ({', '.join(config.MERGE_METHODS)}, "
                    "or all)", default=",".join(methods))  # fmt: skip
                methods = config.parse_merge_methods(answer)
        saved = replace(
            current,
            owner=owner,
            merge_methods=methods,
            base_dir=config.parse_base_dir(base_dir) if base_dir else current.base_dir,
            layout=config.parse_choice(layout, config.LAYOUTS, "layout")
            if layout
            else current.layout,
            visibility=config.parse_choice(visibility, config.VISIBILITIES, "visibility")
            if visibility
            else current.visibility,
        )
        path = config.save(saved)
    except (ValueError, RuntimeError, OSError) as exc:  # includes ConfigError, GhError
        raise fail(str(exc)) from exc
    typer.echo(
        f"saved {path}\n"
        f"  default owner: {owner}\n"
        f"  merge methods: {', '.join(methods)}\n"
        f"  visibility:    {saved.visibility or config.DEFAULT_VISIBILITY}\n"
        f"  base dir:      {saved.base_dir or config.DEFAULT_BASE_DIR}\n"
        f"  layout:        {saved.layout or config.DEFAULT_LAYOUT}"
    )
    return saved


def _dry_run(
    raw_name: str | None,
    langs: list[str],
    *,
    private: bool | None,
    lib: bool,
    project_license: ProjectLicense | None,
    render: Path | None,
    owner: str | None,
    merge_methods: tuple[str, ...] | None,
    release_assets: bool,
    no_ci: bool,
    no_pr: bool,
    render_only: tuple[str | None, ...],
) -> None:
    """Print the bootstrap plan without writing files, running commands or using the network.

    Offline by design (#154): the GitHub account, name availability and resume
    state are reported as unverified instead of looked up.
    """
    if render is not None:
        raise fail("--dry-run cannot be combined with --render; --render writes preview files")
    if any(value is not None for value in render_only):
        raise fail("--author, --description and --year require --render")
    if owner is not None:
        try:
            names.validate_owner(owner)
        except ValueError as exc:
            raise fail(str(exc)) from exc
    try:
        saved = config.load()
        env_owner = os.environ.get("MAKEGHREPO_OWNER")
        plan_owner = names.validate_owner(owner or env_owner or saved.owner or "your-account")
    except ValueError as exc:  # includes ConfigError
        raise fail(str(exc)) from exc
    base_dir = config.base_dir(saved)
    want_private = private if private is not None else saved.private
    if want_private and (no_ci or no_pr):
        raise fail("--no-ci and --no-pr only apply to public repositories")
    if raw_name is None:
        name = "random, chosen at creation"
        dest = config.project_dir(base_dir, saved.layout, plan_owner, "<random name>", want_private)
        exists = False
    else:
        try:
            name = _project_name(raw_name, langs)
        except ValueError as exc:
            raise fail(str(exc)) from exc
        dest = config.project_dir(base_dir, saved.layout, plan_owner, name, want_private)
        exists = any(
            p.exists() for p in config.candidate_dirs(base_dir, saved.layout, plan_owner, name)
        )
    typer.echo("Dry run only: no files or directories were written; no network requests were made.")
    typer.echo(f"Project: {name}")
    typer.echo(f"Languages: {', '.join(langs) or 'any language'}")
    typer.echo(f"Destination: {dest}")
    resume_note = "yes (a real run would try to resume it)" if exists else "no"
    typer.echo(f"Destination already exists: {resume_note}")
    source = "requested" if private is not None else "saved default"
    typer.echo(f"Visibility {source}: {'private' if want_private else 'public'}")
    if not want_private:
        typer.echo(f"Required pull request: {not no_pr}; required CI: {not no_ci}")
    typer.echo(f"Layout: {saved.layout or config.DEFAULT_LAYOUT} under {base_dir}")
    if owner is None and os.environ.get("MAKEGHREPO_OWNER"):
        owner_text = f"{os.environ['MAKEGHREPO_OWNER']} (from $MAKEGHREPO_OWNER)"
    elif owner is None and saved.owner:
        owner_text = f"{saved.owner} (saved default)"
    else:
        owner_text = owner or "the authenticated user (looked up at creation)"
    typer.echo(f"Owner requested: {owner_text}")
    methods = merge_methods or saved.merge_methods or config.DEFAULT_MERGE_METHODS
    typer.echo(f"Merge methods enabled on a new repository: {', '.join(methods)}")
    typer.echo(
        f"Release assets attached to releases: {'yes' if release_assets else 'no (default)'}"
    )
    typer.echo(f"License requested: {(project_license or ProjectLicense.NONE).value}")
    typer.echo(f"Python library layout: {'yes' if lib else 'no'}")
    typer.echo(
        "Plan: look up the GitHub account, render the project (or resume it), run local "
        "checks, commit, create the GitHub repository, apply settings, then push main."
    )
    typer.echo(
        "Unverified: GitHub identity/authentication, the owner's existence and type, "
        "repository availability and remote state, local resume metadata, and local tool "
        "availability."
    )


def _resume_policy(marker: dict, no_ci: bool, no_pr: bool) -> tuple[bool, bool]:
    """Restore immutable creation choices; flags never migrate a live policy.

    A bool option's False default means "no opt-out requested on this invocation",
    not "undo the stored opt-out". Consequently a plain resume restores True from
    the marker, while an explicit True against a recorded False is a conflict.
    Missing fields come from older releases and must retain enforcement. Reject
    nulls, numbers and strings rather than letting truthiness loosen that default.
    Python and Rust intentionally implement this same two-field state machine.
    """
    recorded = []
    for key, requested in (("no_ci", no_ci), ("no_pr", no_pr)):
        value = marker.get(key, False)
        if not isinstance(value, bool):
            raise ValueError("invalid recorded creation policy; review the resume marker")
        if requested and not value:
            raise ValueError(
                f"a resume never changes creation policy; re-run without --{key.replace('_', '-')}"
            )
        recorded.append(value)
    return recorded[0], recorded[1]


@app.command(
    help="Create a new GitHub repo, fully configured. Re-run the same command to resume.\n\n"
    f"Languages (any number, or none): {', '.join(LANGS)}.",
)
def main(
    words: Annotated[
        list[str] | None, typer.Argument(metavar="[NAME] [LANGUAGE]...", show_default=False)
    ] = None,
    private: Annotated[
        bool | None,
        typer.Option(
            "--private/--public",
            help="Repository visibility (default: your saved visibility, else public).",
            show_default=False,
        ),
    ] = None,
    no_ci: Annotated[
        bool,
        typer.Option(
            "--no-ci",
            help="Public only: do not require CI checks; workflows and local checks remain.",
        ),
    ] = False,
    no_pr: Annotated[
        bool,
        typer.Option(
            "--no-pr",
            help="Public only: do not require pull requests or PR reviews; "
            "CI remains required unless --no-ci.",
        ),
    ] = False,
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
    merge_methods_opt: Annotated[
        str | None,
        typer.Option(
            "--merge-methods",
            metavar="LIST",
            help="Merge methods to enable on the new repo: comma-separated squash,merge,rebase "
            "or all (default: all, or your saved default).",
        ),
    ] = None,
    release_assets: Annotated[
        bool,
        typer.Option(
            "--release-assets",
            help="Attach build artifacts (wheels, binaries, tarballs) to releases. "
            "Off by default: releases are a tag plus generated notes.",
        ),
    ] = False,
    base_dir_opt: Annotated[
        str | None,
        typer.Option("--base-dir", metavar="PATH", help="With --configure: where projects live."),
    ] = None,
    layout_opt: Annotated[
        str | None,
        typer.Option(
            "--layout",
            metavar="LAYOUT",
            help="With --configure: flat (BASE/NAME), owner (BASE/OWNER/NAME) or "
            "owner-visibility (BASE/OWNER/public|private/NAME).",
        ),
    ] = None,
    visibility_opt: Annotated[
        str | None,
        typer.Option(
            "--visibility",
            metavar="public|private",
            help="With --configure: default visibility for new repos.",
        ),
    ] = None,
    configure: Annotated[
        bool,
        typer.Option(
            "--configure",
            help="Choose and save your default owner/organization and merge methods, then exit.",
        ),
    ] = False,
    author: Annotated[str | None, typer.Option("--author", hidden=True)] = None,
    description: Annotated[str | None, typer.Option("--description", hidden=True)] = None,
    year: Annotated[str | None, typer.Option("--year", hidden=True)] = None,
) -> None:
    merge_methods = _parse_methods(merge_methods_opt)
    settings_given = any(v is not None for v in (base_dir_opt, layout_opt, visibility_opt))
    if settings_given and not configure:
        raise fail("--base-dir, --layout and --visibility require --configure")
    if configure:
        if (
            words
            or private is not None
            or lib
            or project_license
            or render
            or dry_run
            or release_assets
            or any(v is not None for v in (author, description, year))
        ):
            raise fail("--configure only accepts --owner and --merge-methods")
        _onboard(
            owner,
            merge_methods,
            base_dir=base_dir_opt,
            layout=layout_opt,
            visibility=visibility_opt,
        )
        return
    try:
        raw_name, langs = inputs.parse_words(list(words or []))
        # Reject invalid names before any authenticated gh operation. Normalization
        # is retained for compatibility; it never selects a different action. Apply
        # language-specific restrictions later: a resume uses its recorded languages.
        if raw_name is not None:
            names.validate_name(names.normalize_name(raw_name))
    except ValueError as exc:
        raise fail(str(exc)) from exc
    if lib and "python" not in langs:
        raise fail("--lib only applies to python; add `python` to the language list")
    if dry_run:
        _dry_run(
            raw_name,
            langs,
            private=private,
            lib=lib,
            project_license=project_license,
            render=render,
            owner=owner,
            merge_methods=merge_methods,
            release_assets=release_assets,
            no_ci=no_ci,
            no_pr=no_pr,
            render_only=(author, description, year),
        )
        return

    # Only validated positional actions reach the renderer. Copier remains the
    # rendering implementation; parsing/help/version need none of its probes.
    from makeghrepo import scaffold

    # Validate public-only semantics before rendering, authentication or Git init.
    # Private repositories already have a separate policy: disable Actions before
    # the initial push. Neither flag is permission to change that policy.
    if private and (no_ci or no_pr):
        raise fail("--no-ci and --no-pr only apply to public repositories")

    if render is not None:
        try:
            name = _project_name(raw_name if raw_name is not None else "quiet-otter", langs)
            offline_owner = names.validate_owner(owner if owner is not None else "someone")
            scaffold.render(render, {
                "project_name": name,
                "package_name": names.package_name(name, python="python" in langs),
                "description": description if description is not None else "a test project",
                "author_name": author if author is not None else "Test User",
                "github_owner": offline_owner,
                "github_org": False,  # offline: no lookup, so previews show the personal text
                "year": year if year is not None else "2026",
                "private": bool(private),
                "no_ci": no_ci,
                "no_pr": no_pr,
                "py_lib": lib,
                "project_license": (project_license or ProjectLicense.NONE).value,
                "merge_methods": list(merge_methods or config.DEFAULT_MERGE_METHODS),
                "release_assets": release_assets,
                "languages": langs,
            })  # fmt: skip
        except (ValueError, OSError) as exc:
            raise fail(str(exc)) from exc
        typer.echo(f"rendered {render}")
        return
    if any(value is not None for value in (author, description, year)):
        raise fail("--author, --description and --year require --render")

    # Help, version and offline rendering must work on a machine without git or
    # GitHub credentials, so these are imported only once a real run starts.
    from makeghrepo import github, gitops

    try:
        # The commit identity is always the authenticated user; the repository
        # owner may instead be an organization that user can create repos in.
        user = names.validate_owner(github.current_user())
        saved = config.load()
        if (
            owner is None
            and not os.environ.get("MAKEGHREPO_OWNER")
            and saved.owner is None
            and not config.config_path().exists()
            and _interactive()
        ):
            typer.echo("First run: choose where new repositories should live.")
            saved = _onboard(None, merge_methods)
        owner = names.validate_owner(
            owner or os.environ.get("MAKEGHREPO_OWNER") or saved.owner or user
        )
        base_dir = config.base_dir(saved)
        private_new = private if private is not None else saved.private
        if private_new and (no_ci or no_pr):
            raise ValueError("--no-ci and --no-pr only apply to public repositories")
        org = False
        if owner.lower() != user.lower():
            if github.owner_type(owner) != "Organization":
                raise ValueError(
                    f"--owner {owner} is another user's account; only your own account "
                    "or an organization can own the new repository"
                )
            org = True
        if raw_name:
            name = names.validate_name(names.normalize_name(raw_name))
        else:
            name = names.unique_random_name(
                lambda n: (
                    any(p.exists() for p in config.candidate_dirs(base_dir, saved.layout, owner, n))
                    or github.repo_exists(f"{owner}/{n}")
                )
            )
        repo = f"{owner}/{name}"
        existing = _existing_dirs(base_dir, saved.layout, owner, name)
        if len(existing) > 1:
            raise ValueError(
                f"{name} exists in more than one place ({', '.join(map(str, existing))}); "
                "remove or rename one before continuing"
            )
        dest = (
            existing[0]
            if existing
            else config.project_dir(base_dir, saved.layout, owner, name, private_new)
        )
        resume = bool(existing)
        on_github = github.repo_exists(repo)
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        raise fail(str(exc)) from exc

    want_private = private_new
    if resume:
        # makeghrepo git-inits right after rendering, so a dir without .git isn't ours.
        if not (dest / ".git").is_dir():
            raise fail(f"{dest} exists but isn't a git repo; pick another name")
        # Any git repo can sit at this path; only the marker proves makeghrepo made it.
        marker = gitops.read_marker(dest)
        if marker is None:
            raise fail(
                f"{dest} is a git repo makeghrepo didn't create "
                "(no .git/makeghrepo.json); pick another name"
            )
        if marker.get("owner") != owner or marker.get("name") != name:
            raise fail(
                f"{dest}'s recorded owner/name does not match {repo}; "
                "restore the original account and folder name before resuming"
            )
        try:
            gitops.validate_origin(dest, repo)
        except RuntimeError as exc:  # includes gitops.GitError
            raise fail(str(exc)) from exc
        recorded_methods = marker.get("merge_methods")
        if recorded_methods is None:
            # Created before methods were recorded: its merge settings are left exactly
            # as they are on GitHub (a rerun never widens or narrows a live repo).
            if merge_methods is not None:
                raise fail(
                    f"{repo} was created before merge methods were recorded, so its merge "
                    "settings are never changed. Re-run without --merge-methods"
                )
            merge_methods = config.DEFAULT_MERGE_METHODS
        else:
            try:
                recorded_methods = config.parse_merge_methods(list(recorded_methods))  # type: ignore[arg-type]
            except (config.ConfigError, TypeError) as exc:
                raise fail(f"{dest} has an invalid recorded merge-method list: {exc}") from exc
            if merge_methods is not None and merge_methods != recorded_methods:
                raise fail(
                    f"{repo} was created with merge methods {', '.join(recorded_methods)}; "
                    "a resume never changes them. Re-run without --merge-methods"
                )
            merge_methods = recorded_methods  # drives the ruleset if it is still missing
        if release_assets and marker.get("release_assets") is not True:
            raise fail(
                f"{repo} was created without release assets; a resume never re-renders "
                "its workflows. Re-run without --release-assets"
            )
        if private is True and not marker.get("private"):
            raise fail(f"{repo} was created public; re-run without --private or pick another name")
        if private is False and marker.get("private"):
            raise fail(f"{repo} was created private; re-run without --public or pick another name")
        want_private = bool(marker.get("private"))
        # Read policy before smoke tests/commits/configuration: conflicting flags
        # must fail without changing either the project or its remote settings.
        try:
            no_ci, no_pr = _resume_policy(marker, no_ci, no_pr)
        except ValueError as exc:
            raise fail(str(exc)) from exc
        if want_private and (no_ci or no_pr):
            raise fail("--no-ci and --no-pr only apply to public repositories")
        # Older makeghrepo versions always generated MIT, before recording a choice.
        recorded_license = marker.get("license", "MIT")
        if recorded_license not in ("none", "MIT"):
            raise fail(f"{dest} has an invalid recorded license; review its resume marker")
        if project_license is not None and project_license.value != recorded_license:
            raise fail(
                f"{repo} was created with license {recorded_license}; "
                "a resume never changes licensing. Re-run without --license"
            )
        recorded = [str(lang) for lang in marker.get("languages") or []]
        if any(lang not in LANGS for lang in recorded):
            raise fail(f"{dest} has an unknown recorded language; review its resume marker")
        if langs and langs != recorded:
            typer.echo(f"note: ignoring languages on resume; using {', '.join(recorded) or 'none'}")
        langs = recorded
        typer.echo(f"resuming {dest}")
    elif on_github:
        raise fail(f"{repo} already exists on GitHub")
    else:
        try:
            _project_name(name, langs)
        except ValueError as exc:
            raise fail(str(exc)) from exc
        merge_methods = merge_methods or saved.merge_methods or config.DEFAULT_MERGE_METHODS
        typer.echo(f"creating {dest} [{', '.join(langs) or 'any language'}]")
        author_name = gitops.author_from_git_config()[0] or user
        scaffold.render(dest, {
            "project_name": name,
            "package_name": names.package_name(name, python="python" in langs),
            "description": name,
            # Only the name: an email would be published in the repo.
            "author_name": author_name,
            "github_owner": owner,
            "github_org": org,
            "private": want_private,
            "no_ci": no_ci,
            "no_pr": no_pr,
            "py_lib": lib,
            "project_license": (project_license or ProjectLicense.NONE).value,
            "merge_methods": list(merge_methods),
            "release_assets": release_assets,
            "languages": langs,
        })  # fmt: skip
        gitops.init(dest)
        # A fresh host or CI runner may have no git identity configured anywhere;
        # fall back to the authenticated GitHub user so `git commit` never fails on that.
        gitops.ensure_identity(dest, author_name, f"{user}@users.noreply.github.com")
        # Written before the smoke test so an interrupted first run can still resume.
        # Store both bools even when False. Legacy absence means enforced, while
        # explicit True survives retries without requiring the user to repeat it.
        # This tool-owned marker is local Git metadata, never a committed secret.
        gitops.write_marker(dest, {
            "schema": 1,
            "name": name,
            "owner": owner,
            "private": want_private,
            "no_ci": no_ci,
            "no_pr": no_pr,
            "languages": langs,
            "lib": lib,
            "license": (project_license or ProjectLicense.NONE).value,
            "merge_methods": list(merge_methods),
            "release_assets": release_assets,
            "created_by": f"makeghrepo {_version()}",
        })  # fmt: skip

    if not resume or not gitops.has_commits(dest):  # earlier check/commit failed
        try:
            scaffold.smoke_test(dest, langs, typer.echo)
            gitops.commit_all(dest, "setup")
        except RuntimeError as exc:  # includes gitops.GitError
            raise fail(
                f"{exc}\nThis invocation stopped before its GitHub creation/push steps.\n"
                f"Earlier lookup {'found a repository' if on_github else 'found no repository'} "
                f"at https://github.com/{repo}; this is not a publication history check.\n"
                f"Local project retained at {dest}. Fix it, then re-run the same command."
            ) from exc

    creation_attempted = False
    try:
        if on_github:
            actual_private = github.is_private(repo)
            if want_private and not actual_private:
                raise fail(
                    f"{repo} is public on GitHub, but this project was created private. "
                    "Refusing to publish; makeghrepo never changes visibility. "
                    "Restore the remote's private visibility before retrying"
                )
            private = actual_private
            if private and (no_ci or no_pr):
                raise fail("--no-ci and --no-pr only apply to public repositories")
        else:
            private = want_private
            creation_attempted = True
            github.create_repo(repo, dest, name, private)
    except github.GhError as exc:
        effect = (
            "Remote creation was attempted; remote creation may have completed."
            if creation_attempted
            else (
                "Remote visibility lookup failed; "
                "creation/push was not attempted by this invocation."
            )
        )
        raise fail(
            f"{exc}\n{effect}\n"
            f"Inspect https://github.com/{repo} before any cleanup.\n"
            f"Local project is intact at {dest}; re-run to retry."
        ) from exc

    # Bootstrap only: a configuration rerun must never publish subsequent local work.
    try:
        pushed = on_github and gitops.remote_has_main(dest)
    except gitops.GitError as exc:
        raise fail(
            f"{exc}\nCould not check remote main; refusing to push. "
            f"Inspect https://github.com/{repo}.\n"
            f"Local project is intact at {dest}; re-run to retry."
        ) from exc
    push = None if pushed else lambda: gitops.push_main(dest)
    failed = github.configure_all(
        repo,
        private=private,
        no_ci=no_ci,
        no_pr=no_pr,
        push=push,
        log=typer.echo,
        org=org,
        new_repo=not on_github,  # merge flags only at creation; a rerun never widens
        merge_methods=merge_methods,
    )
    typer.echo(f"\nhttps://github.com/{repo}\ncd {dest}")
    if failed:
        typer.echo(f"{len(failed)} step(s) failed. Fix, then re-run: makeghrepo {name}")
        raise typer.Exit(2)
