import builtins
import json
import os
import socket
import subprocess
from pathlib import Path

import pytest
from cloud_github import GENERATOR, OWNER
from typer.testing import CliRunner

from makeghrepo import github, gitops, scaffold
from makeghrepo.cli import app
from makeghrepo.cloud import api

runner = CliRunner()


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
    monkeypatch.setattr(api, "request", forbidden)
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


PUBLIC = OWNER["login"] + "/sample"
PRIVATE = PUBLIC + "-private"


def call(*args, success=True, payload=""):
    result = runner.invoke(app, list(args), input=payload)
    if success and result.exception:
        raise result.exception
    assert (result.exit_code == 0) == success, result.output
    return result


@pytest.mark.parametrize("dry_flag", ["--dry-run", "-n"])
@pytest.mark.parametrize("args", [[], ["sample", "rust"], ["sample", "--private"]])
def test_dry_run_has_no_effects(forbid_effects, args, dry_flag):
    result = call(*args, dry_flag)
    assert "https://github.com/Shorewood-Analytics/" in result.output
    assert "Unverified" in result.output
    assert (
        "public registration" in result.output
        if "--private" in args
        else ("Private companion" in result.output)
    )


@pytest.mark.parametrize(
    "args",
    [
        ["../other"],
        ["owner/repo"],
        ["bad;command"],
        ["abc\n"],
        ["!!"],
        ["5starts-with-number"],
        ["x" * 56],
        ["example", "--owner", "a/b"],
        ["example", "--owner", ""],
        ["example", "unknown"],
        ["example", "js"],
        ["example", "--lib"],
        ["example", "--license", "ISC"],
        ["example", "--author", "Name"],
        ["example", "--collection", "org/../../wrong"],
        ["example", "--president", "me", "-p"],
        ["example", "--dry-run", "--render", "."],
        ["example", "--catalog"],
        ["--catalog", "--complete", "a"],
        ["--gui", "--render", "."],
    ],
)
def test_invalid_input_is_rejected_before_auth_or_render(forbid_effects, args):
    call(*args, success=False)


@pytest.mark.parametrize("choice", [None, "none", "MIT"])
def test_provision_and_verified_private_join(tmp_path, cloud, choice):
    args = ["sample", "swift", "rust"]
    if choice:
        args += ["--license", choice]
    result = call(*args)
    assert f"Ready  https://github.com/{PUBLIC}" in result.output
    assert "6/6" in result.output and "/actions/runs/" in result.output
    assert set(cloud["trees"]) == {PUBLIC, PRIVATE}
    assert cloud["repos"][PUBLIC]["private"] is False and cloud["repos"][PRIVATE]["private"]
    assert ("LICENSE" in cloud["trees"][PUBLIC]) == (choice == "MIT")
    assert set(cloud["trees"][PRIVATE]) == {
        ".gitignore",
        "ops/config.json",
        ".makeghrepo/binding.json",
    }
    assert cloud["actions"] == {PUBLIC: True, PRIVATE: False}
    assert len(cloud["projects"]) == len(cloud["issues"]) == len(cloud["items"]) == 1
    assert cloud["policies"] == [{"name": "main", "type": "branch"}]
    assert cloud["security"] == [
        "vulnerability-alerts",
        "automated-security-fixes",
        "private-vulnerability-reporting",
    ]
    history, gate = cloud["rules"]
    assert history["bypass_actors"] == gate["bypass_actors"] == []
    assert [rule["type"] for rule in gate["rules"]] == [
        "pull_request",
        "required_status_checks",
        "merge_queue",
    ]
    assert gate["rules"][1]["parameters"]["required_status_checks"] == [
        {"context": "ci", "integration_id": 15368}
    ]
    public_records = json.dumps([cloud["catalog"], cloud["trees"][PUBLIC], cloud["runs"]])
    assert PRIVATE not in public_records
    assert "SYNTHETIC_PRIVATE_CONFIGURATION" not in public_records
    (receipt,) = (tmp_path / "state/makeghrepo").glob("*.json")
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert "SYNTHETIC_PRIVATE_CONFIGURATION" not in receipt.read_text()
    mapping = json.loads(call("--binding", PUBLIC).output)
    assert mapping["source_id"] == 100 and mapping["repository_id"] == 101
    assert "Already provisioned" in call(*args).output
    assert len(cloud["runs"]) == 3


def test_private_only_has_no_actions_or_public_metadata(cloud):
    result = call("sample", "--private")
    assert "Private integration is blocked" in result.output
    assert cloud["actions"] == {PUBLIC: False}
    assert not any(path.lower().startswith(".github/workflows/") for path in cloud["trees"][PUBLIC])
    assert cloud["projects"] and cloud["issues"]
    assert not cloud["rules"] and not cloud["policies"] and not cloud["security"]
    (run,) = cloud["runs"].values()
    assert run["repository"]["full_name"] == GENERATOR
    assert set(run["inputs"]) == {"request"}
    assert PUBLIC not in json.dumps([cloud["catalog"], run])
    assert all("environments" not in path for _, path in cloud["events"])


@pytest.mark.parametrize("owner", ["another-org", "tester"])
def test_owner_override_and_feature_availability(owner, cloud):
    result = call("sample", "--owner", owner)
    assert f"{owner}/sample" in cloud["repos"]
    personal = owner == "tester"
    assert ("Personal repository" in result.output) is personal
    assert (len(cloud["rules"][1]["rules"]) == 2) is personal
    assert not cloud["rules"][1]["bypass_actors"]


def test_exception_requires_own_verified_org_identity(cloud):
    args = ["sample", "--president"]
    call(*args, "somebody-else", success=False)
    cloud["role"] = "member"
    call(*args, "tester", success=False)
    assert not cloud["repos"]
    cloud["role"] = "admin"
    call(*args, "tester")
    history, gate = cloud["rules"]
    assert not history["bypass_actors"]
    assert gate["bypass_actors"] == [{"actor_type": "User", "actor_id": 9, "bypass_mode": "always"}]


@pytest.mark.parametrize("change", [["-p"], ["--license", "MIT"], ["--president", "tester"]])
def test_resume_does_not_reinterpret_existing_intent(cloud, change):
    cloud["lose_create"] = True
    call("sample", success=False)
    cloud["events"].clear()
    assert "Launch options changed" in call("sample", *change, success=False).output
    assert all(method == "GET" for method, _ in cloud["events"])


@pytest.mark.parametrize("target", [PUBLIC, PRIVATE])
def test_existing_public_or_companion_stops_before_dispatch(cloud, target):
    cloud["repos"][target] = {
        "id": 99,
        "full_name": target,
        "private": target == PRIVATE,
        "owner": OWNER,
        "default_branch": "main",
        "permissions": {"admin": True},
        "archived": False,
        "fork": False,
        "description": "human-owned",
    }
    assert "already exists" in call("sample", success=False).output
    assert all(method == "GET" for method, _ in cloud["events"])


@pytest.mark.parametrize(
    "path", ["user", f"repos/{PUBLIC}", f"repos/{PRIVATE}", f"repos/{GENERATOR}"]
)
def test_inaccessible_repo_is_never_treated_as_available(cloud, path):
    cloud["fail"] = "GET " + path
    result = call("sample", success=False)
    assert "HTTP 403" in result.output and PUBLIC in result.output
    assert not cloud["runs"] and not cloud["repos"]


@pytest.mark.parametrize(
    "step", ["lose_create", "lose_patch", "provision.yml", "ci.yml", "catalog.yml"]
)
def test_lost_response_is_reconciled_without_duplicate_effects(cloud, step):
    if step.endswith(".yml"):
        cloud["lose_dispatch"] = step
    else:
        cloud[step] = True
    result = call("sample", success=False)
    assert "partial" in result.output and "resume" in result.output
    resumed = call("sample")
    assert "Ready" in resumed.output
    assert len(cloud["runs"]) == 3
    assert len(cloud["rules"]) == 2 and len(cloud["items"]) == 1
    assert sum(path.endswith("/git/refs/heads/main") for _, path in cloud["events"]) == 2


@pytest.mark.parametrize(
    "failure",
    [
        f"PUT repos/{PRIVATE}/actions/permissions",
        f"POST repos/{PUBLIC}/rulesets",
        f"POST repos/{PUBLIC}/environments/workflow-control/deployment-branch-policies",
        "POST graphql",
        f"POST repos/{PUBLIC}/issues",
        f"POST repos/{PUBLIC}/actions/workflows/ci.yml/dispatches",
        f"POST repos/{GENERATOR}/actions/workflows/catalog.yml/dispatches",
    ],
)
def test_resumable_blockers(cloud, failure):
    cloud["fail"] = failure
    stopped = call("sample", success=False)
    assert "Ready" not in stopped.output and "403" in stopped.output
    assert cloud["catalog"]["resources"] == {}
    if "actions/permissions" in failure:
        assert not cloud["trees"]
    del cloud["fail"]
    call("sample")
    assert len(cloud["items"]) == len(cloud["issues"]) == len(cloud["projects"]) == 1
    assert len(cloud["rules"]) == 2 and len(cloud["runs"]) == 3


def test_existing_rules_and_environment_are_never_relaxed(cloud):
    cloud["fail"] = "POST graphql"
    call("sample", success=False)
    del cloud["fail"]
    gate = cloud["rules"][1]
    gate["rules"][0]["parameters"]["required_approving_review_count"] = 2
    assert "Left intact" in call("sample", success=False).output
    assert gate["rules"][0]["parameters"]["required_approving_review_count"] == 2
    gate["rules"][0]["parameters"]["required_approving_review_count"] = 0
    cloud["policies"].append({"name": "*", "type": "tag"})
    assert "only allowed branch" in call("sample", success=False).output
    assert len(cloud["policies"]) == 2
    assert len(cloud["runs"]) == 1


def test_unexpected_human_work_stays_intact(cloud):
    cloud["lose_patch"] = True
    call("sample", success=False)
    cloud["heads"][PRIVATE] = "9" * 40
    cloud["events"].clear()
    assert "Left intact" in call("sample", success=False).output
    assert cloud["heads"][PRIVATE] == "9" * 40
    assert not any("git/refs/" in path for _, path in cloud["events"])


@pytest.mark.parametrize(
    "field,value",
    [
        ("conclusion", "failure"),
        ("head_sha", "b" * 40),
        ("event", "pull_request"),
        ("head_branch", "branch"),
    ],
)
def test_registration_requires_exact_ci_run(cloud, field, value):
    cloud["fail"] = f"GET repos/{PUBLIC}/actions/runs/2"
    call("sample", success=False)
    del cloud["fail"]
    cloud["runs"]["2"][field] = value
    call("sample", success=False)
    assert not cloud["catalog"]["resources"]


def test_binding_rejects_unrelated_private_data(cloud):
    call("sample")
    cloud["trees"][PRIVATE][".makeghrepo/binding.json"] = '{"source_id":42}'
    assert "private mapping" in call("--binding", PUBLIC, success=False).output


def test_public_json_call_and_completion(cloud):
    call("sample")
    assert call("--complete", "Shorewood").output.strip() == PUBLIC + ":measure"
    result = call("--invoke", PUBLIC + ":measure", payload='{"text":"one 二"}')
    assert json.loads(result.stdout) == {"characters": 5, "words": 2}
    assert "actions/runs/4" in result.stderr
    call("--refresh", PUBLIC)
    call("--refresh", PUBLIC)
    assert len(cloud["runs"]) == 5


@pytest.mark.parametrize(
    "payload",
    [
        '{"text":"person@example.invalid"}',
        '{"text":"token=abc"}',
        "[]",
        "null",
        "not JSON",
        '{"text":"' + ("x" * 8222) + '"}',
    ],
)
def test_invalid_or_sensitive_input_never_dispatched(cloud, payload):
    call("sample")
    call("--invoke", PUBLIC + ":measure", success=False, payload=payload)
    assert len(cloud["runs"]) == 3


def test_explicit_agent_requires_existing_non_admin_write_access(cloud):
    args = ["sample", "--agent", "robot"]
    call("sample", "--agent", "tester", success=False)
    assert not cloud["repos"]
    cloud["permission"] = "admin"
    assert "non-admin write" in call(*args, success=False).output
    assert not cloud["trees"]
    cloud["permission"] = "write"
    call(*args)
    assert json.loads(cloud["trees"][PUBLIC][".makeghrepo/policy.json"])["agent_ids"] == [31]
    assert all(method == "GET" for method, path in cloud["events"] if "collaborators" in path)


def test_another_org_owner_cannot_self_designate_as_president(cloud):
    cloud["president_id"] = "17"
    assert (
        "MAKEGHREPO_PRESIDENT_ID" in call("sample", "--president", "tester", success=False).output
    )
    assert not cloud["repos"]


def test_private_project_must_be_verified_before_adding_an_issue(cloud):
    cloud["public_board"] = True
    result = call("sample", "--private", success=False)
    assert "private Project" in result.output
    assert "sample" not in cloud["projects"][0]["title"]
    assert not cloud["issues"] and not cloud["items"]


@pytest.mark.parametrize("arg", ["sample-123-45-6789", "name@example.test", "ghp_" + "a" * 20])
def test_repository_metadata_guard_does_not_echo_input(arg, forbid_effects):
    result = call(arg, success=False)
    assert arg not in result.output and "sensitive" in result.output


def test_completed_receipt_reports_private_policy_drift(cloud):
    call("sample")
    cloud["actions"][PRIVATE] = True
    cloud["events"].clear()
    result = call("sample", success=False)
    assert "Private Actions policy changed" in result.output
    assert all(method == "GET" for method, _ in cloud["events"])
