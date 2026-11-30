"""Create repositories from Python with the CLI's exact validation, planning and effects.

The ``makeghrepo`` command is a thin adapter over this module::

    from makeghrepo import api

    plan = api.plan("quiet-otter", ["python"], private=True)
    print(plan.describe())  # the text `makeghrepo quiet-otter python --private -n` prints
    api.render(plan, Path("preview"))  # the files `--render preview` writes
    result = api.create(plan, log=print)  # the bootstrap the command runs

Errors are MakeghrepoError subclasses whose text is the message the command
prints; nothing here exits the process. Unexpected failures the command never
handled (for example a git or Copier crash while creating the project) still
propagate unchanged, leaving the same state the command would.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from makeghrepo import inputs, names

LICENSES = ("none", "MIT")
# Fixed --render preview values: no lookup, so previews are reproducible.
PREVIEW_NAME = "quiet-otter"
PREVIEW_OWNER = "someone"
PREVIEW_DESCRIPTION = "a test project"
PREVIEW_AUTHOR = "Test User"
PREVIEW_YEAR = "2026"

_RENDER_ONLY = "--author, --description and --year require --render"


class MakeghrepoError(Exception):
    """Base class; ``str(error)`` is the message the command prints before exiting 1."""


class InvalidInput(MakeghrepoError, ValueError):
    """The request itself is invalid: name, languages, owner, license or option mix."""


class MissingTool(MakeghrepoError):
    """A required program (``gh``) could not be started."""


class TargetConflict(MakeghrepoError):
    """The destination folder or GitHub repository cannot be used for this request.

    Raised for folders makeghrepo did not create, resume metadata that disagrees
    with the request or the remote, a repository that already exists on GitHub,
    and running out of free random names.
    """


class LocalCheckError(MakeghrepoError):
    """Local checks or the first commit failed; this call stopped before GitHub
    creation or push steps and kept the local project for a retry."""


class GitHubError(MakeghrepoError):
    """A GitHub request (``gh``) or remote lookup failed; the cause is chained.

    The message states which remote effects may already have happened.
    """


def _version() -> str:
    try:
        return version("makeghrepo")
    except PackageNotFoundError:
        return "unknown"


def _base_dir() -> Path:
    return Path(os.environ.get("MAKEGHREPO_DIR", "~/code/GitHub")).expanduser().resolve()


def _project_name(raw: str, langs: Sequence[str]) -> str:
    """Normalize and validate a name, including language package-name rules."""
    name = names.validate_name(names.normalize_name(raw))
    strict = [lang for lang in langs if inputs.LANGS[lang].leading_letter]
    if strict and not name[0].isalpha():
        raise ValueError(
            f"{name!r} can't be a {strict[0]} package name: it must start with a letter. "
            "Pick another name"
        )
    return name


@dataclass(frozen=True)
class Plan:
    """A validated request. Build it with ``plan()``; the fields are normalized.

    ``name`` is None when a random name is chosen at creation. ``owner`` is the
    explicitly requested owner; None means ``$MAKEGHREPO_OWNER`` or the
    authenticated user, looked up at creation. ``license`` is None when not
    requested (a new project then gets none; a resume keeps its recorded choice).
    ``description``, ``author`` and ``year`` are preview metadata for ``render()``.
    """

    name: str | None
    languages: tuple[str, ...]
    owner: str | None = None
    private: bool = False
    lib: bool = False
    license: str | None = None
    description: str | None = None
    author: str | None = None
    year: str | None = None

    @property
    def destination(self) -> Path | None:
        """``$MAKEGHREPO_DIR/<name>`` (default ``~/code/GitHub``), resolved now; None if random."""
        return None if self.name is None else _base_dir() / self.name

    @property
    def destination_exists(self) -> bool:
        """Whether a real run would try to resume the destination (checked now)."""
        destination = self.destination
        return destination is not None and destination.exists()

    def describe(self) -> str:
        """The exact text ``--dry-run`` prints for this request (no trailing newline).

        Reads ``$MAKEGHREPO_DIR`` and whether the destination exists; writes
        nothing, runs nothing and makes no network request.
        """
        if any(value is not None for value in (self.author, self.description, self.year)):
            raise InvalidInput(_RENDER_ONLY)
        if self.name is None:
            name, dest, exists = "random, chosen at creation", _base_dir() / "<random name>", False
        else:
            name, dest = self.name, _base_dir() / self.name
            exists = dest.exists()
        resume_note = "yes (a real run would try to resume it)" if exists else "no"
        return "\n".join([
            "Dry run only: no files or directories were written; no network requests were made.",
            f"Project: {name}",
            f"Languages: {', '.join(self.languages) or 'any language'}",
            f"Destination: {dest}",
            f"Destination already exists: {resume_note}",
            f"Visibility requested: {'private' if self.private else 'public'}",
            f"Owner requested: {self.owner or 'the authenticated user (looked up at creation)'}",
            f"License requested: {self.license or 'none'}",
            f"Python library layout: {'yes' if self.lib else 'no'}",
            "Plan: look up the GitHub account, render the project (or resume it), run local "
            "checks, commit, create the GitHub repository, apply settings, then push main.",
            "Unverified: GitHub identity/authentication, the owner's existence and type, "
            "repository availability and remote state, local resume metadata, and local tool "
            "availability.",
        ])  # fmt: skip


@dataclass(frozen=True)
class Result:
    """What ``create()`` did. ``failed_steps`` lists GitHub settings that failed;
    re-running the same request retries them (the command exits 2 for these)."""

    owner: str
    name: str
    path: Path
    private: bool
    organization: bool
    languages: tuple[str, ...]
    license: str
    resumed: bool
    created_remote: bool
    failed_steps: tuple[str, ...]

    @property
    def repo(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repo}"

    @property
    def ok(self) -> bool:
        return not self.failed_steps


def _plan(
    name: str | None,
    languages: Sequence[str],
    *,
    owner: str | None,
    private: bool,
    lib: bool,
    license: str | None,
    description: str | None,
    author: str | None,
    year: str | None,
    offline_checks: bool,
) -> Plan:
    """Validate a request. ``offline_checks`` adds the owner syntax and the
    language-specific name rules that ``--dry-run`` and ``--render`` apply up
    front; the bootstrap applies those later, after its GitHub lookups, because a
    resume uses the recorded languages rather than the requested ones."""
    if isinstance(languages, str):
        raise TypeError("languages must be a sequence of words, not a single string")
    if license is not None and license not in LICENSES:
        raise InvalidInput(f"unsupported license {license!r}; use one of: {', '.join(LICENSES)}")
    try:
        langs = inputs.parse_languages(list(languages))
        if name is not None:
            if name.lower() in inputs.RESERVED_WORDS:
                raise ValueError(
                    f"{name!r} is a language word, not a repo name; pass it in languages"
                )
            # Normalization is retained for compatibility; it never selects an action.
            name = names.validate_name(names.normalize_name(name))
        if lib and "python" not in langs:
            raise ValueError("--lib only applies to python; add `python` to the language list")
        if offline_checks:
            if name is not None:
                _project_name(name, langs)
            if owner is not None:
                names.validate_owner(owner)
    except ValueError as exc:
        raise InvalidInput(str(exc)) from exc
    return Plan(
        name=name,
        languages=tuple(langs),
        owner=owner,
        private=bool(private),
        lib=bool(lib),
        license=None if license is None else str(license),
        description=description,
        author=author,
        year=None if year is None else str(year),
    )


def plan(
    name: str | None,
    languages: Sequence[str] = (),
    *,
    owner: str | None = None,
    private: bool = False,
    lib: bool = False,
    license: str | None = None,
    description: str | None = None,
    author: str | None = None,
    year: str | None = None,
) -> Plan:
    """Validate a request without network access or writes, like ``--dry-run``.

    ``name`` is normalized (``My Repo`` -> ``my-repo``); None picks a random name
    at creation. ``languages`` takes language ids or aliases (``c++``); repeats
    collapse. A name that is itself a language word is refused (the command line
    would read it as a language). ``license`` is ``"none"``, ``"MIT"`` or None.
    Raises InvalidInput with the command's message for anything it rejects.
    """
    return _plan(
        name,
        languages,
        owner=owner,
        private=private,
        lib=lib,
        license=license,
        description=description,
        author=author,
        year=year,
        offline_checks=True,
    )


def render(plan: Plan, dest: Path) -> None:
    """Render the project into ``dest`` offline, byte-identical to ``--render DIR``.

    No checks, git repository, resume marker or GitHub access. Unset values use
    the fixed preview defaults (``quiet-otter``, owner ``someone``, ``Test User``,
    ``a test project``, ``2026``). ``dest`` must be absent or empty: raises
    FileExistsError (an OSError) otherwise.
    """
    # Copier is imported only when rendering, so help and planning need none of its probes.
    from makeghrepo import scaffold

    try:
        name = _project_name(plan.name if plan.name is not None else PREVIEW_NAME, plan.languages)
        owner = names.validate_owner(plan.owner if plan.owner is not None else PREVIEW_OWNER)
    except ValueError as exc:
        raise InvalidInput(str(exc)) from exc
    scaffold.render(dest, {
        "project_name": name,
        "package_name": names.package_name(name),
        "description": plan.description if plan.description is not None else PREVIEW_DESCRIPTION,
        "author_name": plan.author if plan.author is not None else PREVIEW_AUTHOR,
        "github_owner": owner,
        "github_org": False,  # offline: no lookup, so previews show the personal text
        "year": plan.year if plan.year is not None else PREVIEW_YEAR,
        "private": plan.private,
        "py_lib": plan.lib,
        "project_license": plan.license or "none",
        "languages": list(plan.languages),
    })  # fmt: skip


def create(plan: Plan, *, log: Callable[[str], None] | None = None) -> Result:
    """Create (or resume) the local project and its GitHub repository.

    The same effects, order and resume rules as running the command: look up the
    account, render or resume ``$MAKEGHREPO_DIR/<name>``, run local checks,
    commit, create the repository, apply settings and push ``main``. Progress
    lines go to ``log`` (default: discarded). Synchronous; needs ``git`` and an
    authenticated ``gh``. Re-running with the same plan resumes a partial run.
    """
    say: Callable[[str], None] = log if log is not None else (lambda _line: None)
    if any(value is not None for value in (plan.author, plan.description, plan.year)):
        raise InvalidInput(_RENDER_ONLY)

    # Help, version and offline rendering work without git or GitHub credentials,
    # so these are imported only once a real run starts.
    from makeghrepo import github, gitops, scaffold

    base_dir = _base_dir()
    try:
        # The commit identity is always the authenticated user; the repository
        # owner may instead be an organization that user can create repos in.
        user = names.validate_owner(github.current_user())
        owner = names.validate_owner(plan.owner or os.environ.get("MAKEGHREPO_OWNER") or user)
        org = False
        if owner.lower() != user.lower():
            if github.owner_type(owner) != "Organization":
                raise ValueError(
                    f"--owner {owner} is another user's account; only your own account "
                    "or an organization can own the new repository"
                )
            org = True
        if plan.name:
            name = names.validate_name(names.normalize_name(plan.name))
        else:
            name = names.unique_random_name(
                lambda n: (base_dir / n).exists() or github.repo_exists(f"{owner}/{n}")
            )
        repo = f"{owner}/{name}"
        dest = base_dir / name
        resume = dest.exists()
        on_github = github.repo_exists(repo)
    except github.GhError as exc:
        raise GitHubError(str(exc)) from exc
    except json.JSONDecodeError as exc:  # an unreadable gh response, not bad input
        raise GitHubError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidInput(str(exc)) from exc
    except FileNotFoundError as exc:
        raise MissingTool(str(exc)) from exc
    except RuntimeError as exc:  # no free random name
        raise TargetConflict(str(exc)) from exc

    langs = list(plan.languages)
    want_private = plan.private
    license_choice = plan.license or "none"
    if resume:
        # makeghrepo git-inits right after rendering, so a dir without .git isn't ours.
        if not (dest / ".git").is_dir():
            raise TargetConflict(f"{dest} exists but isn't a git repo; pick another name")
        # Any git repo can sit at this path; only the marker proves makeghrepo made it.
        marker = gitops.read_marker(dest)
        if marker is None:
            raise TargetConflict(
                f"{dest} is a git repo makeghrepo didn't create "
                "(no .git/makeghrepo.json); pick another name"
            )
        if marker.get("owner") != owner or marker.get("name") != name:
            raise TargetConflict(
                f"{dest}'s recorded owner/name does not match {repo}; "
                "restore the original account and folder name before resuming"
            )
        try:
            gitops.validate_origin(dest, repo)
        except gitops.GitError as exc:
            raise MakeghrepoError(str(exc)) from exc
        except RuntimeError as exc:
            raise TargetConflict(str(exc)) from exc
        if plan.private and not marker.get("private"):
            raise TargetConflict(
                f"{repo} was created public; re-run without --private or pick another name"
            )
        want_private = bool(marker.get("private"))
        # Older makeghrepo versions always generated MIT, before recording a choice.
        recorded_license = marker.get("license", "MIT")
        if recorded_license not in LICENSES:
            raise TargetConflict(
                f"{dest} has an invalid recorded license; review its resume marker"
            )
        if plan.license is not None and plan.license != recorded_license:
            raise TargetConflict(
                f"{repo} was created with license {recorded_license}; "
                "a resume never changes licensing. Re-run without --license"
            )
        license_choice = str(recorded_license)
        recorded = [str(lang) for lang in marker.get("languages") or []]
        if any(lang not in inputs.LANGS for lang in recorded):
            raise TargetConflict(
                f"{dest} has an unknown recorded language; review its resume marker"
            )
        if langs and langs != recorded:
            say(f"note: ignoring languages on resume; using {', '.join(recorded) or 'none'}")
        langs = recorded
        say(f"resuming {dest}")
    elif on_github:
        raise TargetConflict(f"{repo} already exists on GitHub")
    else:
        try:
            _project_name(name, langs)
        except ValueError as exc:
            raise InvalidInput(str(exc)) from exc
        say(f"creating {dest} [{', '.join(langs) or 'any language'}]")
        author_name = gitops.author_from_git_config()[0] or user
        scaffold.render(dest, {
            "project_name": name,
            "package_name": names.package_name(name),
            "description": name,
            # Only the name: an email would be published in the repo.
            "author_name": author_name,
            "github_owner": owner,
            "github_org": org,
            "private": plan.private,
            "py_lib": plan.lib,
            "project_license": license_choice,
            "languages": langs,
        })  # fmt: skip
        gitops.init(dest)
        # A fresh host or CI runner may have no git identity configured anywhere;
        # fall back to the authenticated GitHub user so `git commit` never fails on that.
        gitops.ensure_identity(dest, author_name, f"{user}@users.noreply.github.com")
        # Written before the smoke test so an interrupted first run can still resume.
        gitops.write_marker(dest, {
            "schema": 1,
            "name": name,
            "owner": owner,
            "private": plan.private,
            "languages": langs,
            "lib": plan.lib,
            "license": license_choice,
            "created_by": f"makeghrepo {_version()}",
        })  # fmt: skip

    if not resume or not gitops.has_commits(dest):  # earlier check/commit failed
        try:
            scaffold.smoke_test(dest, langs, say)
            gitops.commit_all(dest, "setup")
        except RuntimeError as exc:  # includes gitops.GitError
            raise LocalCheckError(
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
                raise TargetConflict(
                    f"{repo} is public on GitHub, but this project was created private. "
                    "Refusing to publish; makeghrepo never changes visibility. "
                    "Restore the remote's private visibility before retrying"
                )
            private = actual_private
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
        raise GitHubError(
            f"{exc}\n{effect}\n"
            f"Inspect https://github.com/{repo} before any cleanup.\n"
            f"Local project is intact at {dest}; re-run to retry."
        ) from exc

    # Bootstrap only: a configuration rerun must never publish subsequent local work.
    try:
        pushed = on_github and gitops.remote_has_main(dest)
    except gitops.GitError as exc:
        raise GitHubError(
            f"{exc}\nCould not check remote main; refusing to push. "
            f"Inspect https://github.com/{repo}.\n"
            f"Local project is intact at {dest}; re-run to retry."
        ) from exc
    push = None if pushed else lambda: gitops.push_main(dest)
    failed = github.configure_all(
        repo, private=private, push=push, log=say, org=org, new_repo=not on_github
    )
    return Result(
        owner=owner,
        name=name,
        path=dest,
        private=private,
        organization=org,
        languages=tuple(langs),
        license=license_choice,
        resumed=resume,
        created_remote=not on_github,
        failed_steps=tuple(failed),
    )
