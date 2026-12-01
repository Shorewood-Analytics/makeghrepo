"""The library resolves the same template options and renders the same files as the CLI."""


import golden_snapshots
import pytest
from typer.testing import CliRunner

from makeghrepo import api
from makeghrepo.cli import app

runner = CliRunner()


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("MAKEGHREPO_DIR", str(tmp_path))
    monkeypatch.delenv("MAKEGHREPO_OWNER", raising=False)
    return tmp_path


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


def test_direct_plan_validates_visibility_and_normalizes_aliases():
    with pytest.raises(api.InvalidInput, match="boolean"):
        api.Plan("test", private="false")
    assert api.Plan("My Repo", ("golang", "go")).languages == ("go",)
