import gitcli
import pytest
from typer.testing import CliRunner

from makeghrepo import gitops
from makeghrepo.cli import app


@pytest.mark.parametrize("changed", ["owner", "name", "id", "private", "default_branch"])
def test_resume_refuses_a_different_target(cloud, changed):
    args = ["sample", "--owner", "acme"]
    cloud["lose_patch"] = True
    runner = CliRunner()
    assert runner.invoke(app, args).exit_code == 1
    if changed == "owner":
        cloud["repos"]["acme/sample"]["owner"]["id"] = 900
    else:
        field = "full_name" if changed == "name" else changed
        cloud["repos"]["acme/sample"][field] = {
            "full_name": "other/sample",
            "id": 900,
            "private": True,
            "default_branch": "changed",
        }[field]
    cloud["events"].clear()
    result = runner.invoke(app, args)
    assert result.exit_code == 1, result.output
    assert "changed" in result.output
    assert all(method == "GET" for method, _ in cloud["events"])


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/me/sample.git",
        "https://github.com/me/sample",
        "git@github.com:me/sample.git",
        "ssh://git@github.com/me/sample.git",
        "ssh://git@github.com:22/me/sample.git",
        "ssh://git@ssh.github.com:443/me/sample.git",
        "https://github.com/ME/SAMPLE.git/",
    ],
)
def test_matching_origin_is_accepted(tmp_path, url):
    gitcli.init_with_origin(tmp_path, url)
    gitops.validate_origin(tmp_path, "me/sample")


def test_absent_origin_after_failed_create_is_allowed(tmp_path):
    gitops.init(tmp_path)
    gitops.validate_origin(tmp_path, "me/sample")


@pytest.mark.parametrize("override", ["pushurl", "insteadOf", "pushInsteadOf"])
def test_effective_push_destination_is_checked(tmp_path, override):
    gitcli.init_with_origin(tmp_path, "https://github.com/me/sample.git")
    if override == "pushurl":
        gitcli.git(
            tmp_path, "config", "--add", "remote.origin.pushurl", "git@github.com:me/sample.git"
        )
        gitcli.git(
            tmp_path, "config", "--add", "remote.origin.pushurl", "git@github.com:other/public.git"
        )
    else:
        gitcli.git(
            tmp_path,
            "config",
            f"url.https://github.com/other/.{override}",
            "https://github.com/me/",
        )
    with pytest.raises(RuntimeError, match="origin does not match"):
        gitops.validate_origin(tmp_path, "me/sample")
