"""The library API must match the command: same rejections, plan text, files and effects."""

from pathlib import Path

import gitcli
import golden_snapshots
import pytest
from typer.testing import CliRunner

import makeghrepo
from makeghrepo import api, github, gitops, scaffold
from makeghrepo.cli import app

runner = CliRunner()


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("MAKEGHREPO_DIR", str(tmp_path))
    monkeypatch.delenv("MAKEGHREPO_OWNER", raising=False)
    return tmp_path


@pytest.fixture
def gh(base, monkeypatch):
    """Fake GitHub, the same doubles test_cli uses: records calls, no network."""
    state = {"calls": [], "existing": set(), "failed": []}
    monkeypatch.setattr(github, "current_user", lambda: "me")
    monkeypatch.setattr(github, "repo_exists", lambda r: r in state["existing"])
    monkeypatch.setattr(github, "is_private", lambda r: False)
    monkeypatch.setattr(github, "create_repo", lambda *a: state["calls"].append(("create", *a)))
    monkeypatch.setattr(gitops, "remote_has_main", lambda _: False)

    def owner_type(login):
        state["calls"].append(("owner_type", login))
        kinds = {"acme": "Organization", "someone": "User"}
        if login not in kinds:
            raise github.GhError(f"gh api users/{login}\nHTTP 404: Not Found")
        return kinds[login]

    def configure_all(repo, *, private, push, log, org=False, new_repo=True):
        state["calls"].append(("configure", repo, private, push is not None, org))
        log("  ✓ fake settings")
        return state["failed"]

    monkeypatch.setattr(github, "owner_type", owner_type)
    monkeypatch.setattr(github, "configure_all", configure_all)
    monkeypatch.setattr(scaffold, "smoke_test", lambda *a: None)  # covered in test_template
    return state


def cli_error(args, *, quiet=True):
    """The message the command prints on stderr when it exits 1 for args."""
    result = runner.invoke(app, args, catch_exceptions=False)
    assert result.exit_code == 1, result.output
    if quiet:
        assert result.stdout == ""
    return result.stderr.removesuffix("\n")


# (command-line arguments, the equivalent plan() call)
REJECTED = [
    (["project", "cobol"], (("project", ["cobol"]), {})),
    (["!!!"], (("!!!",), {})),
    (["a" * 101], (("a" * 101,), {})),
    (["..", "python"], (("..", ["python"]), {})),
    (["", "python"], (("", ["python"]), {})),
    (["9lives", "rust"], (("9lives", ["rust"]), {})),
    (["7up", "ruby"], (("7up", ["ruby"]), {})),
    (["sample", "python\n"], (("sample", ["python\n"]), {})),
    (["python", "another-name"], ((None, ["python", "another-name"]), {})),
    (["project", "--lib"], (("project",), {"lib": True})),
    (["project", "rust", "--lib"], (("project", ["rust"]), {"lib": True})),
    (["project", "--owner", "../x"], (("project",), {"owner": "../x"})),
    (["sample", "--owner", "a-" * 20 + "a"], (("sample",), {"owner": "a-" * 20 + "a"})),
]


@pytest.mark.parametrize("mode", ["dry-run", "render"])
@pytest.mark.parametrize(("args", "call"), REJECTED)
def test_plan_rejects_what_the_command_rejects_with_its_message(base, args, call, mode):
    extra = ["-n"] if mode == "dry-run" else ["--render", str(base / "preview")]
    message = cli_error([*args, *extra])
    positional, keywords = call
    with pytest.raises(api.InvalidInput) as caught:
        api.plan(*positional, **keywords)
    assert str(caught.value) == message
    assert list(base.iterdir()) == []


def test_render_only_metadata_is_refused_like_the_command(base, gh):
    message = cli_error(["project", "--author", "someone"])
    planned = api.plan("project", author="someone")
    for refuse in (planned.describe, lambda: api.create(planned)):
        with pytest.raises(api.InvalidInput) as caught:
            refuse()
        assert str(caught.value) == message
    assert gh["calls"] == []
    assert list(base.iterdir()) == []


def test_plan_refuses_a_language_word_as_a_name_and_bad_options(base):
    with pytest.raises(api.InvalidInput, match="is a language word"):
        api.plan("Python", ["rust"])
    with pytest.raises(api.InvalidInput, match="unsupported license"):
        api.plan("x", license="GPL")
    with pytest.raises(TypeError):
        api.plan("x", "python")


@pytest.mark.parametrize(
    ("args", "call"),
    [
        (
            ["My Project", "python", "c++", "--private", "--license", "MIT", "--lib"],
            (("My Project", ["python", "c++"]), {"private": True, "license": "MIT", "lib": True}),
        ),
        (["python"], ((None, ["python"]), {})),
        ([], ((None,), {})),
        (["taken", "rust", "docker"], (("taken", ["rust", "docker"]), {})),
        (["thing", "--owner", "acme"], (("thing",), {"owner": "acme"})),
        (
            ["x", "golang", "go", "--license", "none"],
            (("x", ["golang", "go"]), {"license": "none"}),
        ),
    ],
)
def test_describe_is_the_dry_run_output(base, args, call):
    (base / "taken").mkdir()
    result = runner.invoke(app, [*args, "--dry-run"], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    positional, keywords = call
    planned = api.plan(*positional, **keywords)
    assert planned.describe() + "\n" == result.stdout
    assert planned.destination_exists is (planned.name == "taken")


def test_plan_fields_are_normalized(base):
    planned = api.plan("My Repo", ["c++", "Python", "cpp"], owner="acme", license="MIT")
    assert planned == api.Plan(
        name="my-repo", languages=("cpp", "python"), owner="acme", license="MIT"
    )
    assert planned.destination == base.resolve() / "my-repo"
    assert api.plan(None).destination is None


@pytest.mark.parametrize(
    ("args", "call"),
    [
        (["python"], ((None, ["python"]), {})),
        (["python", "--lib"], ((None, ["python"]), {"lib": True})),
        (
            ["js", "css", "api", "--private"],
            ((None, ["js", "css", "api"]), {"private": True}),
        ),
        (
            ["Ret Ro", "python", "rust", "docker", "--license", "MIT", "--owner", "Some-Org",
             "--author", "A B", "--description", "d", "--year", "2030"],
            (("Ret Ro", ["python", "rust", "docker"]),
             {"license": "MIT", "owner": "Some-Org", "author": "A B", "description": "d",
              "year": "2030"}),
        ),
    ],
)  # fmt: skip
def test_render_is_byte_identical_to_the_command(tmp_path, args, call):
    by_cli, by_api = tmp_path / "cli", tmp_path / "api"
    result = runner.invoke(app, [*args, "--render", str(by_cli)], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    positional, keywords = call
    api.render(api.plan(*positional, **keywords), by_api)
    # Names, bytes and owner-exec bits of every file.
    assert golden_snapshots.serialize(by_api) == golden_snapshots.serialize(by_cli)
    assert not (by_api / ".git").exists()


def test_render_refuses_a_nonempty_destination(tmp_path):
    (tmp_path / "keep.txt").write_text("keep")
    with pytest.raises(FileExistsError, match="not empty"):
        api.render(api.plan("sample"), tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["keep.txt"]


def test_create_runs_the_bootstrap_and_reports_what_it_applied(base, gh):
    lines = []
    result = api.create(api.plan("made", ["python", "c++"], owner="acme"), log=lines.append)

    assert result == api.Result(
        owner="acme",
        name="made",
        path=base.resolve() / "made",
        private=False,
        organization=True,
        languages=("python", "cpp"),
        license="none",
        resumed=False,
        created_remote=True,
        failed_steps=(),
    )
    assert result.repo == "acme/made" and result.url == "https://github.com/acme/made"
    assert result.ok
    assert gh["calls"][0] == ("owner_type", "acme")
    assert gh["calls"][1][:2] == ("create", "acme/made")
    assert gh["calls"][2] == ("configure", "acme/made", False, True, True)
    assert lines[0] == f"creating {result.path} [python, cpp]"
    assert lines[-1] == "  ✓ fake settings"
    assert gitcli.out(result.path, "log", "--format=%s") == "setup"
    assert gitops.read_marker(result.path)["owner"] == "acme"


def test_create_resumes_with_the_recorded_choices(base, gh, monkeypatch):
    api.create(api.plan("again", ["python"], private=True, license="MIT"))
    gh["existing"].add("me/again")
    gh["calls"].clear()
    lines = []
    monkeypatch.setattr(github, "is_private", lambda _: True)

    result = api.create(api.plan("again", ["rust"]), log=lines.append)
    assert (result.resumed, result.created_remote, result.private) == (True, False, True)
    assert (result.languages, result.license) == (("python",), "MIT")
    assert lines[:2] == [
        "note: ignoring languages on resume; using python",
        f"resuming {result.path}",
    ]
    assert gh["calls"] == [("configure", "me/again", True, True, False)]


def test_create_returns_failed_steps_instead_of_exiting(base, gh):
    gh["failed"] = ["project board"]
    result = api.create(api.plan("partial"))
    assert result.failed_steps == ("project board",)
    assert not result.ok


def test_create_failure_raises_the_typed_error_and_leaves_the_command_state(base, gh, monkeypatch):
    def create_then_fail(repo, *args):
        gh["existing"].add(repo)
        raise github.GhError("connection lost after remote creation")

    monkeypatch.setattr(github, "create_repo", create_then_fail)
    with pytest.raises(api.GitHubError) as caught:
        api.create(api.plan("uncertain", ["python"]))
    dest = base.resolve() / "uncertain"
    assert isinstance(caught.value.__cause__, github.GhError)
    assert "remote creation may have completed" in str(caught.value)
    assert gitops.read_marker(dest) is not None
    assert gitcli.out(dest, "log", "--format=%s") == "setup"

    # The command, in a fresh directory, prints exactly this message and keeps the same state.
    cli_base = base / "cli"
    cli_base.mkdir()
    monkeypatch.setenv("MAKEGHREPO_DIR", str(cli_base))
    gh["existing"].clear()
    message = cli_error(["uncertain", "python"], quiet=False)
    assert message == str(caught.value).replace(str(dest), str(cli_base.resolve() / "uncertain"))
    cli_dest = cli_base.resolve() / "uncertain"
    assert gitops.read_marker(cli_dest).keys() == gitops.read_marker(dest).keys()
    assert gitcli.out(cli_dest, "log", "--format=%s") == "setup"
    assert sorted(p.name for p in cli_dest.iterdir()) == sorted(p.name for p in dest.iterdir())


def test_create_check_failure_publishes_nothing(base, gh, monkeypatch):
    def broken(*args):
        raise RuntimeError("ruff failed")

    monkeypatch.setattr(scaffold, "smoke_test", broken)
    with pytest.raises(api.LocalCheckError, match="before its GitHub creation/push steps"):
        api.create(api.plan("fixme", ["python"]))
    assert gh["calls"] == []
    assert gitops.read_marker(base / "fixme") is not None


@pytest.mark.parametrize(
    ("prepare", "error", "message"),
    [
        (lambda gh, base: gh["existing"].add("me/remote-only"), api.TargetConflict,
         "me/remote-only already exists on GitHub"),
        (lambda gh, base: (base / "remote-only").mkdir(), api.TargetConflict,
         "exists but isn't a git repo"),
        (lambda gh, base: None, api.InvalidInput, "another user's account"),
    ],
)  # fmt: skip
def test_create_refusals_are_typed(base, gh, prepare, error, message):
    prepare(gh, base)
    owner = "someone" if error is api.InvalidInput else None
    with pytest.raises(error, match=message):
        api.create(api.plan("remote-only", owner=owner))
    assert not any(call[0] in ("create", "configure") for call in gh["calls"])


def test_missing_gh_is_a_typed_error(base, monkeypatch):
    def no_gh():
        raise FileNotFoundError(2, "No such file or directory", "gh")

    monkeypatch.setattr(github, "current_user", no_gh)
    with pytest.raises(api.MissingTool, match="'gh'"):
        api.create(api.plan("x"))
    assert list(base.iterdir()) == []


def test_the_package_exports_the_api():
    assert makeghrepo.plan is api.plan
    assert makeghrepo.render is api.render
    assert makeghrepo.create is api.create
    assert issubclass(makeghrepo.GitHubError, makeghrepo.MakeghrepoError)
    assert (Path(makeghrepo.__file__).parent / "py.typed").is_file()
