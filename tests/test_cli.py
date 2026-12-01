import builtins
import json
import os
import socket
import subprocess
from pathlib import Path

import gitcli
import pytest
from typer.testing import CliRunner

from makeghrepo import github, gitops, inputs, scaffold
from makeghrepo.cli import app

runner = CliRunner()


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """Fake GitHub: records calls; repos in `existing` already exist."""
    state = {
        "calls": [],
        "existing": set(),
        "failed": [],
        "new_repo": [],
        # Logins the fake GitHub knows besides the authenticated user "me".
        "owner_types": {"acme": "Organization", "someone": "User"},
    }
    monkeypatch.setenv("MAKEGHREPO_DIR", str(tmp_path))
    monkeypatch.delenv("MAKEGHREPO_OWNER", raising=False)
    monkeypatch.setattr(github, "current_user", lambda: "me")
    monkeypatch.setattr(github, "repo_exists", lambda r: r in state["existing"])
    monkeypatch.setattr(github, "is_private", lambda r: False)
    monkeypatch.setattr(github, "create_repo", lambda *a: state["calls"].append(("create", *a)))
    monkeypatch.setattr(gitops, "remote_has_main", lambda _: False)

    def owner_type(login):
        state["calls"].append(("owner_type", login))
        if login not in state["owner_types"]:
            raise github.GhError(f"gh api users/{login}\nHTTP 404: Not Found")
        return state["owner_types"][login]

    monkeypatch.setattr(github, "owner_type", owner_type)

    def configure_all(
        repo,
        *,
        private,
        push,
        log,
        org=False,
        new_repo=True,
        merge_methods=None,
        no_ci=False,
        no_pr=False,
    ):
        state["policy"] = (no_ci, no_pr)
        state["calls"].append(("configure", repo, private, push is not None, org))
        state["new_repo"].append(new_repo)
        state["merge_methods"] = merge_methods
        return state["failed"]

    monkeypatch.setattr(github, "configure_all", configure_all)
    monkeypatch.setattr(scaffold, "smoke_test", lambda *a: None)  # covered in test_template
    return state


@pytest.fixture
def forbid_effects(monkeypatch):
    """Make any file write, subprocess, network connection or gh/git/render call fail."""

    def forbidden(*args, **kwargs):
        raise AssertionError("dry-run attempted an external or mutating operation")

    original_open = builtins.open
    original_path_open = Path.open
    original_os_open = os.open
    write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

    def read_only_open(file, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+"):
            forbidden(file, mode)
        return original_open(file, mode, *args, **kwargs)

    def read_only_path_open(path, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+"):
            forbidden(path, mode)
        return original_path_open(path, mode, *args, **kwargs)

    def read_only_os_open(path, flags, *args, **kwargs):
        if flags & write_flags:
            forbidden(path, flags)
        return original_os_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", read_only_open)
    monkeypatch.setattr(Path, "open", read_only_path_open)
    monkeypatch.setattr(os, "open", read_only_os_open)
    for name in ("write_text", "write_bytes", "mkdir", "touch"):
        monkeypatch.setattr(Path, name, forbidden)
    for name in ("mkdir", "remove", "rename", "replace"):
        monkeypatch.setattr(os, name, forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    for name in (
        "api",
        "gh",
        "current_user",
        "owner_type",
        "repo_exists",
        "is_private",
        "create_repo",
    ):
        monkeypatch.setattr(github, name, forbidden)
    monkeypatch.setattr(github, "configure_all", forbidden)
    monkeypatch.setattr(scaffold, "render", forbidden)
    monkeypatch.setattr(scaffold, "smoke_test", forbidden)
    for name in ("init", "write_marker", "ensure_identity", "commit_all", "push_main"):
        monkeypatch.setattr(gitops, name, forbidden)


def test_effect_guard_catches_a_write(tmp_path, forbid_effects):
    """Positive control: the guard used by the dry-run tests really trips."""
    with pytest.raises(AssertionError, match="dry-run attempted"):
        (tmp_path / "x").write_text("x")
    with pytest.raises(AssertionError, match="dry-run attempted"):
        github.current_user()


@pytest.mark.parametrize("dry_flag", ["--dry-run", "-n"])
def test_dry_run_shows_plan_without_effects(tmp_path, gh, forbid_effects, dry_flag):
    args = ["My Project", "python", "c++", "--private", "--license", "MIT", "--lib", dry_flag]
    result = runner.invoke(app, args, catch_exceptions=False)

    assert result.exit_code == 0, result.output
    assert "Project: my-project" in result.output
    assert "Languages: python, cpp" in result.output
    assert f"Destination: {tmp_path / 'my-project'}" in result.output
    assert "Destination already exists: no" in result.output
    assert "Visibility requested: private" in result.output
    assert "License requested: MIT" in result.output
    assert "Python library layout: yes" in result.output
    assert "no network requests were made" in result.output
    assert "Unverified:" in result.output
    assert list(tmp_path.iterdir()) == []
    assert gh["calls"] == []


def test_dry_run_without_a_name_does_not_look_one_up(tmp_path, gh, forbid_effects):
    result = runner.invoke(app, ["python", "-n"], catch_exceptions=False)

    assert result.exit_code == 0, result.output
    assert "Project: random, chosen at creation" in result.output
    assert list(tmp_path.iterdir()) == []


def test_dry_run_reports_an_existing_destination(tmp_path, gh):
    (tmp_path / "taken").mkdir()
    result = runner.invoke(app, ["taken", "-n"], catch_exceptions=False)

    assert result.exit_code == 0, result.output
    assert "Destination already exists: yes" in result.output
    assert list((tmp_path / "taken").iterdir()) == []
    assert gh["calls"] == []


@pytest.mark.parametrize("dry_flag", ["--dry-run", "-n"])
@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["project", "cobol"], "'cobol'"),
        (["!!!"], "invalid repo name"),
        (["a" * 101], "invalid repo name"),
        (["9lives", "rust"], "must start with a letter"),
        (["project", "--lib"], "--lib only applies to python"),
        (["project", "--render", "preview"], "cannot be combined with --render"),
        (["project", "--author", "someone"], "require --render"),
        (["project", "--owner", "../x"], "invalid GitHub owner"),
    ],
)
def test_dry_run_rejects_invalid_requests_without_effects(
    tmp_path, gh, forbid_effects, args, message, dry_flag
):
    result = runner.invoke(app, [*args, dry_flag], catch_exceptions=False)

    assert result.exit_code == 1
    assert message in result.output
    assert list(tmp_path.iterdir()) == []
    assert gh["calls"] == []


def test_name_and_languages(tmp_path, gh):
    result = runner.invoke(app, ["My Repo", "python", "c++"])
    assert result.exit_code == 0, result.output
    repo = tmp_path / "my-repo"
    assert gitcli.out(repo, "log", "--format=%s").splitlines() == ["setup"]
    assert gitcli.out(repo, "branch", "--show-current") == "main"
    assert gitcli.out(repo, "status", "--porcelain") == ""
    tracked = gitcli.out(repo, "ls-files")
    assert "pyproject.toml" in tracked and "src/main.cpp" in tracked
    assert gh["calls"][0][:3] == ("create", "me/my-repo", tmp_path / "my-repo")
    assert gh["calls"][1] == ("configure", "me/my-repo", False, True, False)
    assert gh["new_repo"] == [True]  # a fresh repo gets every merge method


def test_no_args_random_name_any_language(tmp_path, gh):
    result = runner.invoke(app, [])
    assert result.exit_code == 0, result.output
    (created,) = tmp_path.iterdir()
    assert "-" in created.name
    assert not (created / "pyproject.toml").exists()


def test_language_first_means_random_name(tmp_path, gh):
    result = runner.invoke(app, ["rust"])
    assert result.exit_code == 0, result.output
    (created,) = tmp_path.iterdir()
    assert created.name != "rust" and (created / "Cargo.toml").exists()


def test_private(tmp_path, gh):
    result = runner.invoke(app, ["secret", "python", "--private"])
    assert result.exit_code == 0, result.output
    assert gh["calls"][0][-1] is True
    assert not (tmp_path / "secret/.github/workflows/codeql.yml").exists()


def test_dry_run_reports_requested_owner(tmp_path, gh, forbid_effects):
    result = runner.invoke(app, ["thing", "--owner", "acme", "-n"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    assert "Owner requested: acme" in result.output
    assert "the owner's existence and type" in result.output
    assert gh["calls"] == []  # offline: the owner is not looked up


@pytest.mark.parametrize("source", ["flag", "env"])
def test_owner_organization_creates_the_repo_in_the_org(tmp_path, gh, monkeypatch, source):
    args = ["thing", "python"]
    if source == "flag":
        args += ["--owner", "acme"]
    else:
        monkeypatch.setenv("MAKEGHREPO_OWNER", "acme")
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert gh["calls"][0] == ("owner_type", "acme")
    assert gh["calls"][1][:2] == ("create", "acme/thing")
    assert gh["calls"][2] == ("configure", "acme/thing", False, True, True)
    repo = tmp_path / "thing"
    assert gitops.read_marker(repo)["owner"] == "acme"
    # The commit identity stays the authenticated user, never the organization.
    assert gitcli.out(repo, "config", "user.email") == "me@users.noreply.github.com"
    readme = (repo / "README.md").read_text()
    agents = (repo / "AGENTS.md").read_text()
    assert "`acme` organization repository grants no bypass" in readme
    assert "without a PR or passing CI" not in readme
    assert "no direct-push exception for anyone" in agents
    assert "Only the human owner's own work" not in agents
    assert "https://github.com/acme/thing" in result.output


def test_owner_may_name_the_authenticated_user(tmp_path, gh):
    result = runner.invoke(app, ["thing", "--owner", "me"])
    assert result.exit_code == 0, result.output
    assert gh["calls"][0][:2] == ("create", "me/thing")  # no owner lookup needed
    assert gh["calls"][1] == ("configure", "me/thing", False, True, False)
    assert "The owner (`me`) may push" in (tmp_path / "thing/README.md").read_text()


@pytest.mark.parametrize(
    ("owner", "message"),
    [
        ("someone", "another user's account"),
        ("nobody", "HTTP 404"),
        ("bad name", "invalid GitHub owner"),
    ],
)
def test_owner_that_cannot_own_the_repo_stops_before_any_effect(tmp_path, gh, owner, message):
    result = runner.invoke(app, ["thing", "--owner", owner])
    assert result.exit_code == 1, result.output
    assert message in result.output
    assert not any(call[0] in ("create", "configure") for call in gh["calls"])
    assert list(tmp_path.iterdir()) == []


def test_resume_keeps_the_recorded_organization_owner(tmp_path, gh):
    assert runner.invoke(app, ["thing", "--owner", "acme"]).exit_code == 0
    gh["existing"].add("acme/thing")
    gh["calls"].clear()
    result = runner.invoke(app, ["thing", "--owner", "acme"])
    assert result.exit_code == 0, result.output
    assert gh["calls"] == [("owner_type", "acme"), ("configure", "acme/thing", False, True, True)]
    gh["calls"].clear()
    # Without the owner the same folder resolves to a personal repo: refuse, don't republish.
    result = runner.invoke(app, ["thing"])
    assert result.exit_code == 1, result.output
    assert "recorded owner/name does not match me/thing" in result.output
    assert gh["calls"] == []


@pytest.mark.parametrize("private", [False, True])
@pytest.mark.parametrize("choice", [None, "none", "MIT"])
def test_license_is_opt_in_and_recorded(tmp_path, gh, private, choice):
    args = ["licensing", "python"]
    if private:
        args += ["--private"]
    if choice is not None:
        args += ["--license", choice]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    dest = tmp_path / "licensing"
    assert gitops.read_marker(dest)["license"] == (choice or "none")
    assert (dest / "LICENSE").exists() is (choice == "MIT")


def test_unsupported_license_is_rejected_before_github(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(github, "current_user", lambda: calls.append("user"))
    result = runner.invoke(app, ["licensing", "--license", "arbitrary"])
    assert result.exit_code == 2
    assert "arbitrary" in result.output
    assert calls == []
    assert not (tmp_path / "licensing").exists()


@pytest.mark.parametrize("choice", ["none", "MIT"])
@pytest.mark.parametrize("explicit", [False, True])
def test_resume_preserves_license_files_and_recorded_choice(tmp_path, gh, choice, explicit):
    assert runner.invoke(app, ["licensing", "--license", choice]).exit_code == 0
    dest = tmp_path / "licensing"
    license_path = dest / "LICENSE"
    license_path.write_text("Custom terms added after bootstrap.\n")
    marker_before = (dest / ".git/makeghrepo.json").read_bytes()
    args = ["licensing", "--license", choice] if explicit else ["licensing"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert license_path.read_text() == "Custom terms added after bootstrap.\n"
    assert (dest / ".git/makeghrepo.json").read_bytes() == marker_before


@pytest.mark.parametrize("choice,requested", [("none", "MIT"), ("MIT", "none")])
def test_resume_refuses_an_explicit_license_change(tmp_path, gh, choice, requested):
    assert runner.invoke(app, ["licensing", "--license", choice]).exit_code == 0
    gh["calls"].clear()
    result = runner.invoke(app, ["licensing", "--license", requested])
    assert result.exit_code == 1
    assert "a resume never changes licensing" in result.output
    assert gh["calls"] == []
    assert (tmp_path / "licensing/LICENSE").exists() is (choice == "MIT")


def test_resume_legacy_marker_retains_mit(tmp_path, gh):
    assert runner.invoke(app, ["licensing", "--license", "MIT"]).exit_code == 0
    dest = tmp_path / "licensing"
    marker = gitops.read_marker(dest)
    del marker["license"]
    gitops.write_marker(dest, marker)
    license_before = (dest / "LICENSE").read_bytes()
    assert runner.invoke(app, ["licensing"]).exit_code == 0
    assert (dest / "LICENSE").read_bytes() == license_before
    assert "license" not in gitops.read_marker(dest)
    gh["calls"].clear()
    result = runner.invoke(app, ["licensing", "--license", "none"])
    assert result.exit_code == 1
    assert "was created with license MIT" in result.output
    assert gh["calls"] == []


@pytest.mark.parametrize("invalid", [None, False, "arbitrary"])
def test_resume_rejects_an_invalid_recorded_license(tmp_path, gh, invalid):
    assert runner.invoke(app, ["licensing"]).exit_code == 0
    dest = tmp_path / "licensing"
    gitops.write_marker(dest, {**gitops.read_marker(dest), "license": invalid})
    gh["calls"].clear()
    result = runner.invoke(app, ["licensing"])
    assert result.exit_code == 1
    assert "invalid recorded license" in result.output
    assert gh["calls"] == []


def test_lib_flag_requires_python(tmp_path, gh):
    result = runner.invoke(app, ["x", "rust", "--lib"])
    assert result.exit_code == 1
    assert "--lib" in result.output
    assert not (tmp_path / "x").exists()


def test_lib_flag(tmp_path, gh):
    result = runner.invoke(app, ["nolib", "python", "--lib"])
    assert result.exit_code == 0, result.output
    pyproject = (tmp_path / "nolib/pyproject.toml").read_text()
    assert "[project.scripts]" not in pyproject
    assert (tmp_path / "nolib/src/nolib/py.typed").exists()


def test_unknown_language(tmp_path, gh):
    result = runner.invoke(app, ["x", "cobol"])
    assert result.exit_code == 1
    assert "cobol" in result.output
    assert not (tmp_path / "x").exists()


@pytest.mark.parametrize(
    "args",
    [
        ["..", "python"],
        ["", "python"],
        ["python", "another-name"],
        ["sample", "cobol"],
        ["sample", "python\n"],
        ["sample", "--lib"],
    ],
)
def test_invalid_input_stops_before_auth_or_render(tmp_path, monkeypatch, args):
    def forbidden(*args, **kwargs):
        raise AssertionError("invalid input reached an external operation")

    monkeypatch.setenv("MAKEGHREPO_DIR", str(tmp_path))
    monkeypatch.setattr(github, "current_user", forbidden)
    monkeypatch.setattr(scaffold, "render", forbidden)
    # A forbidden call must escape, not masquerade as the expected validation exit.
    result = runner.invoke(app, args, catch_exceptions=False)
    assert result.exit_code == 1, result.output
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("operation", ["identity", "render"])
def test_invalid_input_guard_detects_forbidden_calls(tmp_path, gh, monkeypatch, operation):
    def broken_dispatch(words):
        if operation == "identity":
            github.current_user()
        else:
            scaffold.render(tmp_path, {})

    # Exercise the actual regression guard with a deliberately broken dispatcher.
    # Removing catch_exceptions=False above would make this positive control fail.
    monkeypatch.setattr(inputs, "parse_words", broken_dispatch)
    with pytest.raises(AssertionError, match="invalid input reached an external operation"):
        test_invalid_input_stops_before_auth_or_render(tmp_path, monkeypatch, ["..", "python"])


def test_unknown_resume_language_is_rejected(tmp_path, gh):
    assert runner.invoke(app, ["again", "python"]).exit_code == 0
    dest = tmp_path / "again"
    marker = gitops.read_marker(dest)
    gitops.write_marker(dest, {**marker, "languages": ["python", "arbitrary-action"]})
    gh["calls"].clear()
    result = runner.invoke(app, ["again"])
    assert result.exit_code == 1
    assert "unknown recorded language" in result.output
    assert gh["calls"] == []


def test_resume_validates_recorded_languages_instead_of_ignored_arguments(tmp_path, gh):
    assert runner.invoke(app, ["7up", "python"]).exit_code == 0
    result = runner.invoke(app, ["7up", "rust"])
    assert result.exit_code == 0, result.output
    assert "ignoring languages on resume; using python" in result.output


def test_rerun_resumes_without_rescaffolding(tmp_path, gh):
    assert runner.invoke(app, ["again", "python"]).exit_code == 0
    gh["existing"].add("me/again")
    gh["calls"].clear()
    result = runner.invoke(app, ["again"])
    assert result.exit_code == 0, result.output
    assert "resuming" in result.output
    # repo exists on GitHub: no create, just re-apply settings (push since main isn't there)
    assert [c[0] for c in gh["calls"]] == ["configure"]
    assert gh["new_repo"][-1] is False  # a rerun never widens merge methods
    assert gitcli.out(tmp_path / "again", "rev-list", "--count", "HEAD") == "1"


def test_existing_non_git_dir_is_refused(tmp_path, gh):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "file").write_text("x")
    assert runner.invoke(app, ["taken"]).exit_code == 1
    assert gh["calls"] == []


def test_exists_on_github_only_is_refused(tmp_path, gh):
    gh["existing"].add("me/remote-only")
    assert runner.invoke(app, ["remote-only"]).exit_code == 1
    assert not (tmp_path / "remote-only").exists()


def test_failed_steps_exit_2_with_rerun_hint(tmp_path, gh):
    gh["failed"] = ["project board"]
    result = runner.invoke(app, ["partial"])
    assert result.exit_code == 2
    assert "re-run: makeghrepo partial" in result.output


def test_failed_check_then_rerun_finishes_the_commit(tmp_path, gh, monkeypatch):
    def broken(*a):
        raise RuntimeError("ruff failed")

    monkeypatch.setattr(scaffold, "smoke_test", broken)
    result = runner.invoke(app, ["fixme", "python"])
    assert result.exit_code == 1 and "re-run the same command" in result.output
    assert gh["calls"] == []  # nothing published

    monkeypatch.setattr(scaffold, "smoke_test", lambda *a: None)  # user fixed it
    result = runner.invoke(app, ["fixme", "python"])
    assert result.exit_code == 0, result.output
    assert gitcli.out(tmp_path / "fixme", "log", "--format=%s").splitlines() == ["setup"]
    assert gh["calls"][0][0] == "create"


@pytest.mark.parametrize("remote_exists", [False, True])
def test_check_failure_reports_observed_effects_and_exact_target(
    tmp_path, gh, monkeypatch, remote_exists
):
    def broken(*args):
        raise RuntimeError("native extension failed: missing ruby.h")

    monkeypatch.setattr(scaffold, "smoke_test", broken)
    # The first attempt leaves a marker but no commit; a later invocation can
    # observe a remote made by an earlier version, external actor or attempt.
    assert runner.invoke(app, ["recover", "ruby"]).exit_code == 1
    if remote_exists:
        gh["existing"].add("me/recover")
    result = runner.invoke(app, ["recover"])
    assert result.exit_code == 1
    assert "Nothing was published" not in result.output
    assert "before its GitHub creation/push steps" in result.output
    observation = "found a repository" if remote_exists else "found no repository"
    assert f"{observation} at https://github.com/me/recover" in result.output
    assert str(tmp_path / "recover") in result.output
    assert gh["calls"] == []


def test_remote_create_failure_reports_uncertain_effect_and_target(tmp_path, gh, monkeypatch):
    def create_then_fail(repo, *args):
        gh["existing"].add(repo)
        raise github.GhError("connection lost after remote creation")

    monkeypatch.setattr(github, "create_repo", create_then_fail)
    result = runner.invoke(app, ["uncertain"])
    assert result.exit_code == 1
    assert "remote creation may have completed" in result.output
    assert "https://github.com/me/uncertain" in result.output
    assert str(tmp_path / "uncertain") in result.output
    assert "me/uncertain" in gh["existing"]
    assert gitops.read_marker(tmp_path / "uncertain") is not None


def test_remote_read_failure_does_not_claim_creation_was_attempted(tmp_path, gh, monkeypatch):
    assert runner.invoke(app, ["existing"]).exit_code == 0
    gh["existing"].add("me/existing")
    gh["calls"].clear()

    def read_fails(repo):
        raise github.GhError("visibility lookup unavailable")

    monkeypatch.setattr(github, "is_private", read_fails)
    result = runner.invoke(app, ["existing"])
    assert result.exit_code == 1
    assert "creation/push was not attempted by this invocation" in result.output
    assert "remote creation may have completed" not in result.output
    assert "https://github.com/me/existing" in result.output
    assert gh["calls"] == []


def test_rerun_after_failed_create_keeps_private(tmp_path, gh, monkeypatch):
    def create_fails(*a):
        raise github.GhError("network down")

    monkeypatch.setattr(github, "create_repo", create_fails)
    assert runner.invoke(app, ["hush", "--private"]).exit_code == 1

    monkeypatch.setattr(github, "create_repo", lambda *a: gh["calls"].append(("create", *a)))
    result = runner.invoke(app, ["hush"])  # --private forgotten on the re-run
    assert result.exit_code == 0, result.output
    assert gh["calls"][0][-1] is True


def _fail_create(monkeypatch):
    def create_fails(*a):
        raise github.GhError("network down")

    monkeypatch.setattr(github, "create_repo", create_fails)


def test_create_writes_the_resume_marker(tmp_path, gh):
    assert runner.invoke(app, ["marked", "python", "--private"]).exit_code == 0
    marker = gitops.read_marker(tmp_path / "marked")
    assert marker is not None
    assert marker["name"] == "marked" and marker["owner"] == "me"
    assert marker["private"] is True and marker["languages"] == ["python"]
    assert marker["lib"] is False and str(marker["created_by"]).startswith("makeghrepo ")
    assert "makeghrepo.json" not in gitcli.out(tmp_path / "marked", "ls-files")


def test_unrelated_git_repo_is_refused(tmp_path, gh):
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    gitcli.init(foreign)
    (foreign / "secrets.txt").write_text("not for github")
    result = runner.invoke(app, ["foreign"])
    assert result.exit_code == 1
    assert "didn't create" in result.output
    assert gh["calls"] == []


def test_corrupt_marker_is_refused(tmp_path, gh, monkeypatch):
    _fail_create(monkeypatch)
    assert runner.invoke(app, ["broken"]).exit_code == 1
    (tmp_path / "broken" / ".git" / "makeghrepo.json").write_text("{not json")
    result = runner.invoke(app, ["broken"])
    assert result.exit_code == 1 and "didn't create" in result.output
    assert gh["calls"] == []


def test_private_flag_on_a_repo_created_public_is_refused(tmp_path, gh, monkeypatch):
    _fail_create(monkeypatch)
    assert runner.invoke(app, ["open"]).exit_code == 1
    result = runner.invoke(app, ["open", "--private"])
    assert result.exit_code == 1
    assert "was created public" in result.output
    assert gh["calls"] == []


def test_private_flag_on_a_public_github_repo_is_refused(tmp_path, gh):
    assert runner.invoke(app, ["shown"]).exit_code == 0
    gh["existing"].add("me/shown")
    marker = tmp_path / "shown" / ".git" / "makeghrepo.json"
    data = json.loads(marker.read_text())
    marker.write_text(json.dumps({**data, "private": True}))  # meant private; GitHub says public
    gh["calls"].clear()
    result = runner.invoke(app, ["shown", "--private"])
    assert result.exit_code == 1
    assert "public on GitHub" in result.output
    assert gh["calls"] == []


def test_resume_uses_the_marker_languages(tmp_path, gh, monkeypatch):
    seen = []

    def broken(dest, langs, log):
        seen.append(list(langs))
        raise RuntimeError("check failed")

    monkeypatch.setattr(scaffold, "smoke_test", broken)
    assert runner.invoke(app, ["polyglot", "python"]).exit_code == 1
    result = runner.invoke(app, ["polyglot", "rust"])
    assert result.exit_code == 1
    assert "ignoring languages on resume; using python" in result.output
    assert seen == [["python"], ["python"]]


@pytest.mark.parametrize("remote_has_main", [False, True])
def test_resume_private_intent_refuses_public_remote_without_flag(
    tmp_path, gh, monkeypatch, remote_has_main
):
    assert runner.invoke(app, ["hush", "--private"]).exit_code == 0
    gh["existing"].add("me/hush")
    gh["calls"].clear()
    monkeypatch.setattr(gitops, "remote_has_main", lambda _: remote_has_main)
    result = runner.invoke(app, ["hush"])
    assert result.exit_code == 1
    assert "public on GitHub" in result.output
    assert gh["calls"] == []


def test_resume_private_intent_accepts_private_remote_without_flag(tmp_path, gh, monkeypatch):
    assert runner.invoke(app, ["hush", "--private"]).exit_code == 0
    gh["existing"].add("me/hush")
    gh["calls"].clear()
    monkeypatch.setattr(github, "is_private", lambda _: True)
    result = runner.invoke(app, ["hush"])
    assert result.exit_code == 0, result.output
    assert gh["calls"] == [("configure", "me/hush", True, True, False)]


def test_rust_refuses_a_name_starting_with_a_digit(tmp_path, gh):
    result = runner.invoke(app, ["7up", "rust"])
    assert result.exit_code == 1
    assert "must start with a letter" in result.output
    assert not (tmp_path / "7up").exists()
    assert gh["calls"] == []


def test_python_accepts_a_name_starting_with_a_digit(tmp_path, gh):
    assert runner.invoke(app, ["7up", "python"]).exit_code == 0
    assert (tmp_path / "7up" / "src" / "_7up").is_dir()


def test_resume_lookup_failure_never_pushes_or_configures(tmp_path, gh, monkeypatch):
    assert runner.invoke(app, ["again"]).exit_code == 0
    gh["existing"].add("me/again")
    gh["calls"].clear()
    dest = tmp_path / "again"
    (dest / "later.txt").write_text("local work that must not be published")
    gitops.commit_all(dest, "later local work")
    before = gitcli.out(dest, "rev-parse", "HEAD")

    def unreachable(_):
        raise gitops.GitError(("ls-remote",), 128, "temporary connection failure")

    monkeypatch.setattr(gitops, "remote_has_main", unreachable)
    result = runner.invoke(app, ["again"])
    assert result.exit_code == 1
    assert "Could not check remote main; refusing to push" in result.output
    assert gh["calls"] == []
    assert gitcli.out(dest, "rev-parse", "HEAD") == before


# ---- default owner, onboarding and merge methods ----


def _saved(**kwargs):
    from makeghrepo import config

    config.save(config.Config(**kwargs))


def test_new_repo_enables_every_merge_method_and_records_it(tmp_path, gh):
    assert runner.invoke(app, ["methods"]).exit_code == 0
    assert gh["merge_methods"] == ("merge", "squash", "rebase")
    assert gitops.read_marker(tmp_path / "methods")["merge_methods"] == [
        "merge", "squash", "rebase",
    ]  # fmt: skip
    assert gh["new_repo"] == [True]


def test_merge_methods_flag_and_saved_default(tmp_path, gh):
    assert runner.invoke(app, ["one", "--merge-methods", "squash,rebase"]).exit_code == 0
    assert gh["merge_methods"] == ("squash", "rebase")
    _saved(merge_methods=("merge",))
    assert runner.invoke(app, ["two"]).exit_code == 0
    assert gh["merge_methods"] == ("merge",)
    assert runner.invoke(app, ["three", "--merge-methods", "all"]).exit_code == 0
    assert gh["merge_methods"] == ("merge", "squash", "rebase")


def test_invalid_merge_methods_stop_before_github(tmp_path, gh):
    result = runner.invoke(app, ["bad", "--merge-methods", "octopus"])
    assert result.exit_code == 1
    assert "octopus" in result.output
    assert gh["calls"] == []


def test_saved_default_owner_is_used_and_flag_and_env_beat_it(tmp_path, gh, monkeypatch):
    _saved(owner="acme")
    assert runner.invoke(app, ["one"]).exit_code == 0
    assert ("configure", "acme/one", False, True, True) in gh["calls"]
    assert runner.invoke(app, ["two", "--owner", "me"]).exit_code == 0
    assert ("configure", "me/two", False, True, False) in gh["calls"]
    monkeypatch.setenv("MAKEGHREPO_OWNER", "me")
    assert runner.invoke(app, ["three"]).exit_code == 0
    assert ("configure", "me/three", False, True, False) in gh["calls"]


def test_a_broken_config_file_is_an_error_not_a_silent_fallback(tmp_path, gh):
    from makeghrepo import config

    path = config.config_path()
    path.write_text('owner = "../evil"\n')
    result = runner.invoke(app, ["oops"])
    assert result.exit_code == 1
    assert gh["calls"] == []


def test_configure_saves_an_organization_default(tmp_path, gh):
    from makeghrepo import config

    result = runner.invoke(app, ["--configure", "--owner", "acme", "--merge-methods", "squash"])
    assert result.exit_code == 0, result.output
    assert config.load() == config.Config("acme", ("squash",))
    assert not gh["calls"] or all(c[0] == "owner_type" for c in gh["calls"])


def test_configure_refuses_another_users_account(tmp_path, gh):
    from makeghrepo import config

    result = runner.invoke(app, ["--configure", "--owner", "someone"])
    assert result.exit_code == 1
    assert "another user's account" in result.output
    assert config.load() == config.Config()


def test_configure_without_a_terminal_needs_an_owner(tmp_path, gh):
    result = runner.invoke(app, ["--configure"])
    assert result.exit_code == 1
    assert "--owner" in result.output


def test_configure_rejects_project_arguments(tmp_path, gh):
    result = runner.invoke(app, ["--configure", "thing", "--owner", "acme"])
    assert result.exit_code == 1
    assert "only accepts" in result.output


def test_configure_offers_the_account_and_organizations(tmp_path, gh, monkeypatch):
    from makeghrepo import config

    monkeypatch.setattr(github, "user_orgs", lambda: ["acme", "Me"])
    monkeypatch.setattr("makeghrepo.cli._interactive", lambda: True)
    result = runner.invoke(app, ["--configure"], input="2\n\n")
    assert result.exit_code == 0, result.output
    assert "1. me  (your account)" in result.output
    assert "2. acme" in result.output
    assert "Me" not in result.output.replace("Merge", "")  # own account listed once
    assert config.load() == config.Config("acme", ("merge", "squash", "rebase"))


def test_first_interactive_run_asks_where_repos_should_live(tmp_path, gh, monkeypatch):
    from makeghrepo import config

    monkeypatch.setattr(github, "user_orgs", lambda: ["acme"])
    monkeypatch.setattr("makeghrepo.cli._interactive", lambda: True)
    result = runner.invoke(app, ["first"], input="2\n\n")
    assert result.exit_code == 0, result.output
    assert "First run" in result.output
    assert ("configure", "acme/first", False, True, True) in gh["calls"]
    assert config.load().owner == "acme"
    gh["calls"].clear()
    assert runner.invoke(app, ["second"]).exit_code == 0  # no second prompt
    assert ("configure", "acme/second", False, True, True) in gh["calls"]


def test_non_interactive_first_run_keeps_the_personal_default(tmp_path, gh):
    from makeghrepo import config

    assert runner.invoke(app, ["quiet"]).exit_code == 0
    assert ("configure", "me/quiet", False, True, False) in gh["calls"]
    assert not config.config_path().exists()


def test_resume_of_a_legacy_marker_leaves_merge_settings_alone_and_refuses_a_change(tmp_path, gh):
    assert runner.invoke(app, ["old"]).exit_code == 0
    dest = tmp_path / "old"
    marker = gitops.read_marker(dest)
    del marker["merge_methods"]
    gitops.write_marker(dest, marker)
    gh["existing"].add("me/old")
    gh["new_repo"].clear()
    result = runner.invoke(app, ["old"])
    assert result.exit_code == 0, result.output
    assert gh["new_repo"] == [False]  # the live repo's merge settings are never touched
    result = runner.invoke(app, ["old", "--merge-methods", "all"])
    assert result.exit_code == 1
    assert "never changed" in result.output


def test_resume_never_reapplies_merge_flags_but_keeps_the_recorded_methods(tmp_path, gh):
    assert runner.invoke(app, ["kept", "--merge-methods", "squash,rebase"]).exit_code == 0
    gh["existing"].add("me/kept")
    gh["new_repo"].clear()
    assert runner.invoke(app, ["kept"]).exit_code == 0
    assert gh["new_repo"] == [False]  # someone may have narrowed the live repo since; never widen
    assert gh["merge_methods"] == ("squash", "rebase")  # only used if the ruleset is still missing


def test_dry_run_reports_owner_source_and_methods(tmp_path, gh, request):
    _saved(owner="acme", merge_methods=("squash", "rebase"))
    request.getfixturevalue("forbid_effects")  # only after the config exists
    result = runner.invoke(app, ["plan", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "Owner requested: acme (saved default)" in result.output
    assert "Merge methods enabled on a new repository: squash, rebase" in result.output


# ---- release assets are opt-in ----


def test_release_assets_are_off_by_default_and_recorded(tmp_path, gh):
    assert runner.invoke(app, ["plain", "python"]).exit_code == 0
    dest = tmp_path / "plain"
    assert gitops.read_marker(dest)["release_assets"] is False
    release = (dest / ".github/workflows/release.yml").read_text()
    assert "upload-artifact" not in release
    assert "dist/*" not in release
    auto = (dest / ".github/workflows/auto-release.yml").read_text()
    assert "upload-artifact" not in auto
    assert "uv build" not in auto


def test_release_assets_flag_attaches_files(tmp_path, gh):
    assert runner.invoke(app, ["bundled", "python", "--release-assets"]).exit_code == 0
    dest = tmp_path / "bundled"
    assert gitops.read_marker(dest)["release_assets"] is True
    assert "upload-artifact" in (dest / ".github/workflows/release.yml").read_text()
    assert "dist/*" in (dest / ".github/workflows/auto-release.yml").read_text()


def test_private_repos_ship_no_workflows_whatever_the_flags(tmp_path, gh):
    result = runner.invoke(app, ["hush", "python", "--private", "--release-assets"])
    assert result.exit_code == 0, result.output
    dest = tmp_path / "hush"
    assert not [p for p in (dest / ".github").rglob("*") if p.is_file() and "workflows" in str(p)]
    assert not (dest / ".github/dependabot.yml").exists()


def test_resume_refuses_release_assets_the_repo_was_not_created_with(tmp_path, gh):
    assert runner.invoke(app, ["later", "python"]).exit_code == 0
    gh["existing"].add("me/later")
    result = runner.invoke(app, ["later", "--release-assets"])
    assert result.exit_code == 1
    assert "a resume never re-renders" in result.output


@pytest.mark.parametrize("flag", ["--release-assets", "--no-ci", "--no-pr"])
def test_configure_rejects_creation_only_options(gh, flag):
    result = runner.invoke(app, ["--configure", "--owner", "acme", flag])
    assert not Path(os.environ["MAKEGHREPO_CONFIG"]).exists()
    assert result.exit_code == 1
    assert "only accepts" in result.output


def test_dry_run_reports_release_assets(tmp_path, gh):
    assert "Release assets attached to releases: no (default)" in (
        runner.invoke(app, ["p", "--dry-run"]).output
    )
    assert "Release assets attached to releases: yes" in (
        runner.invoke(app, ["p", "--dry-run", "--release-assets"]).output
    )


# ---- where projects live, and default visibility ----


def test_layout_owner_puts_projects_under_the_owner_folder(tmp_path, gh):
    _saved(owner="acme", layout="owner")
    assert runner.invoke(app, ["thing"]).exit_code == 0
    assert (tmp_path / "acme" / "thing" / ".git").is_dir()
    assert not (tmp_path / "thing").exists()


def test_layout_owner_visibility_splits_public_and_private(tmp_path, gh):
    _saved(owner="acme", layout="owner-visibility")
    assert runner.invoke(app, ["pub"]).exit_code == 0
    assert runner.invoke(app, ["priv", "--private"]).exit_code == 0
    assert (tmp_path / "acme" / "public" / "pub" / ".git").is_dir()
    assert (tmp_path / "acme" / "private" / "priv" / ".git").is_dir()


def test_saved_base_dir_is_used_when_the_env_var_is_not_set(tmp_path, gh, monkeypatch):
    monkeypatch.delenv("MAKEGHREPO_DIR")
    _saved(base_dir=str(tmp_path / "elsewhere"))
    assert runner.invoke(app, ["moved"]).exit_code == 0
    assert (tmp_path / "elsewhere" / "moved" / ".git").is_dir()


def test_saved_visibility_default_and_explicit_overrides(tmp_path, gh):
    _saved(visibility="private")
    assert runner.invoke(app, ["quiet"]).exit_code == 0
    assert gitops.read_marker(tmp_path / "quiet")["private"] is True
    assert runner.invoke(app, ["loud", "--public"]).exit_code == 0
    assert gitops.read_marker(tmp_path / "loud")["private"] is False
    _saved(visibility="public")
    assert runner.invoke(app, ["plain"]).exit_code == 0
    assert gitops.read_marker(tmp_path / "plain")["private"] is False


def test_legacy_flat_project_is_resumed_in_place_after_choosing_a_layout(tmp_path, gh):
    assert runner.invoke(app, ["old", "--owner", "acme"]).exit_code == 0  # flat, no config
    gh["existing"].add("acme/old")
    _saved(owner="acme", layout="owner")
    result = runner.invoke(app, ["old"])
    assert result.exit_code == 0, result.output
    assert "resuming" in result.output
    assert str(tmp_path / "old") in result.output
    assert not (tmp_path / "acme").exists()  # nothing was moved or duplicated


def test_unrelated_flat_folder_is_not_adopted_by_a_non_flat_layout(tmp_path, gh):
    (tmp_path / "pdf").mkdir()
    (tmp_path / "pdf" / "notes.txt").write_text("someone else's work")
    _saved(owner="acme", layout="owner")
    assert runner.invoke(app, ["pdf"]).exit_code == 0
    assert (tmp_path / "acme" / "pdf" / ".git").is_dir()
    assert (tmp_path / "pdf" / "notes.txt").read_text() == "someone else's work"


def test_a_project_in_two_places_is_refused(tmp_path, gh):
    assert runner.invoke(app, ["twin", "--owner", "acme"]).exit_code == 0
    gh["existing"].add("acme/twin")
    (tmp_path / "acme" / "twin").mkdir(parents=True)
    _saved(owner="acme", layout="owner")
    result = runner.invoke(app, ["twin"])
    assert result.exit_code == 1
    assert "more than one place" in result.output


def test_resume_refuses_a_public_flag_on_a_private_project(tmp_path, gh):
    assert runner.invoke(app, ["hid", "--private"]).exit_code == 0
    gh["existing"].add("me/hid")
    result = runner.invoke(app, ["hid", "--public"])
    assert result.exit_code == 1
    assert "created private" in result.output


def test_configure_saves_location_settings_and_keeps_the_rest(tmp_path, gh):
    from makeghrepo import config

    _saved(merge_methods=("squash",))
    result = runner.invoke(
        app,
        ["--configure", "--owner", "acme", "--layout", "owner", "--visibility", "public",
         "--base-dir", str(tmp_path / "gh")],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    assert config.load() == config.Config(
        "acme", ("squash",), str(tmp_path / "gh"), "owner", "public"
    )


@pytest.mark.parametrize("flag", [["--layout", "owner"], ["--visibility", "private"]])
def test_location_flags_require_configure(tmp_path, gh, flag):
    result = runner.invoke(app, ["thing", *flag])
    assert result.exit_code == 1
    assert "require --configure" in result.output


def test_configure_rejects_a_bad_layout(tmp_path, gh):
    result = runner.invoke(app, ["--configure", "--owner", "acme", "--layout", "sideways"])
    assert result.exit_code == 1
    assert "invalid layout" in result.output


def test_dry_run_shows_the_resolved_location_and_visibility(tmp_path, gh):
    _saved(owner="acme", layout="owner-visibility", visibility="private")
    out = runner.invoke(app, ["plan", "-n"]).output
    assert str(tmp_path / "acme" / "private" / "plan") in out
    assert "Visibility saved default: private" in out
    out = runner.invoke(app, ["plan", "-n", "--public"]).output
    assert str(tmp_path / "acme" / "public" / "plan") in out
    assert "Visibility requested: public" in out


@pytest.mark.parametrize(
    "no_ci,no_pr", [(False, False), (True, False), (False, True), (True, True)]
)
def test_creation_policy_persists_across_resume(tmp_path, gh, no_ci, no_pr):
    args = ["policy", *(["--no-ci"] if no_ci else []), *(["--no-pr"] if no_pr else [])]
    assert runner.invoke(app, args).exit_code == 0
    dest = tmp_path / "policy"
    assert gh["policy"] == (no_ci, no_pr)
    marker_before = (dest / ".git/makeghrepo.json").read_bytes()
    marker = gitops.read_marker(dest)
    assert (marker["no_ci"], marker["no_pr"]) == (no_ci, no_pr)
    result = runner.invoke(app, ["policy"])
    assert result.exit_code == 0, result.output
    assert gh["policy"] == (no_ci, no_pr)
    assert (dest / ".git/makeghrepo.json").read_bytes() == marker_before


@pytest.mark.parametrize("option", ["--no-ci", "--no-pr"])
def test_conflicting_creation_policy_is_rejected_before_mutation(tmp_path, gh, option):
    assert runner.invoke(app, ["policy"]).exit_code == 0
    gh["calls"].clear()
    result = runner.invoke(app, ["policy", option])
    assert result.exit_code == 1 and "a resume never changes creation policy" in result.output
    assert not gh["calls"]


def test_legacy_policy_defaults_remain_enforced(tmp_path, gh):
    assert runner.invoke(app, ["policy"]).exit_code == 0
    dest = tmp_path / "policy"
    marker = gitops.read_marker(dest)
    del marker["no_ci"], marker["no_pr"]
    gitops.write_marker(dest, marker)
    assert runner.invoke(app, ["policy"]).exit_code == 0
    assert gh["policy"] == (False, False)
    gh["calls"].clear()
    result = runner.invoke(app, ["policy", "--no-ci"])
    assert result.exit_code == 1 and not gh["calls"]


@pytest.mark.parametrize("key", ["no_ci", "no_pr"])
@pytest.mark.parametrize("value", [None, 0, "false", []])
def test_invalid_policy_marker_stops_before_mutation(tmp_path, gh, key, value):
    assert runner.invoke(app, ["policy"]).exit_code == 0
    dest = tmp_path / "policy"
    gitops.write_marker(dest, {**gitops.read_marker(dest), key: value})
    gh["calls"].clear()
    result = runner.invoke(app, ["policy"])
    assert result.exit_code == 1 and "invalid recorded creation policy" in result.output
    assert not gh["calls"]


@pytest.mark.parametrize("options", [["--no-ci"], ["--no-pr"], ["--no-ci", "--no-pr"]])
def test_private_rejects_opt_out_before_creation(tmp_path, gh, options):
    result = runner.invoke(app, ["policy", "--private", *options])
    assert result.exit_code == 1 and "only apply to public" in result.output
    assert not gh["calls"] and not (tmp_path / "policy").exists()


def test_resume_private_rejects_opt_out_without_repeating_private(tmp_path, gh):
    assert runner.invoke(app, ["policy", "--private"]).exit_code == 0
    gh["calls"].clear()
    result = runner.invoke(app, ["policy", "--no-ci"])
    assert result.exit_code == 1 and not gh["calls"]
