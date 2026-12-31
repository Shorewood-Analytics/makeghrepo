"""Exercise transport, recovery and artifact boundaries without authenticated traffic."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from cloud_github import zipped

from makeghrepo.cloud import api
from makeghrepo.cloud.state import receipt


def test_recording_github_cli_refuses_uncaptured_responses(tmp_path):
    sink = tmp_path / "log"
    with sink.open("wb") as stream:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("cloud_github.py"))],
            stdout=stream,
            stderr=subprocess.PIPE,
        )
    assert result.returncode != 0 and b"captured response pipe" in result.stderr
    assert sink.read_bytes() == b""


def test_transport_only_passes_request_on_stdin_and_never_echoes_gh_diagnostics(monkeypatch):
    marker = "request-must-not-appear-in-argv"
    monkeypatch.setenv("GH_DEBUG", "api")

    def fail(args, *, input, capture_output, timeout, env):
        assert args[:4] == ["gh", "api", "--hostname", "github.com"]
        assert "GH_DEBUG" not in env and env["GH_PROMPT_DISABLED"] == "1"
        assert capture_output and timeout > 0
        assert marker not in str(args)
        assert json.loads(input) == {"payload": marker}
        return subprocess.CompletedProcess(
            args, 1, b"untrusted output", b"sensitive diagnostic (HTTP 403)"
        )

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(api.APIError, match="HTTP 403") as caught:
        api.request("repos/example/fixture", "POST", {"payload": marker})
    assert "sensitive" not in str(caught.value) and marker not in str(caught.value)


@pytest.mark.parametrize(
    "case", ["expired", "traversal", "size", "multiple", "corrupt", "digest", "large"]
)
def test_untrusted_artifacts_are_not_extracted_or_accepted(monkeypatch, case):
    payload = "x" * api.MAX_SIZE if case == "large" else "fixture"
    data = zipped("../tree.json" if case == "traversal" else "tree.json", payload)
    if case == "corrupt":
        data = b"invalid"
    item = {
        "id": 1,
        "name": "template",
        "size_in_bytes": 0 if case == "size" else len(data),
        "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
        "expired": case == "expired",
    }
    if case == "digest":
        item["digest"] = "sha256:" + "0" * 64

    def request(path, *, binary=False):
        if binary:
            assert path.endswith("artifacts/1/zip")
            return data
        return {"total_count": 2 if case == "multiple" else 1, "artifacts": [item]}

    monkeypatch.setattr(api, "request", request)
    with pytest.raises(api.Blocked):
        api.artifact("example/fixture", 1, "template", "tree.json")


def test_receipt_is_single_writer_and_plan_bound(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    with receipt("example/fixture", {"actor_id": 10}) as state:
        state.save(provision=55)
        with (
            pytest.raises(api.Blocked, match="active"),
            receipt("Example/fixture", {"actor_id": 10}),
        ):
            pytest.fail("Concurrent writer obtained the lock")
    with (
        pytest.raises(api.Blocked, match="options changed"),
        receipt("example/fixture", {"actor_id": 20}),
    ):
        pytest.fail("Another actor resumed this receipt")
    with receipt("example/fixture", {"actor_id": 10}) as resumed:
        assert resumed["provision"] == 55 and resumed["nonce"] == state["nonce"]


@pytest.mark.parametrize("case", ["link", "directory", "corrupt", "readable", "shared"])
def test_unsafe_or_unreadable_state_stops_before_any_target_write(tmp_path, monkeypatch, case):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    root = tmp_path / "makeghrepo"
    root.mkdir(mode=0o700)
    path = root / "org+sample.json"
    if case == "link":
        path.symlink_to(tmp_path / "other")
    elif case == "directory":
        path.mkdir()
    elif case == "corrupt":
        path.write_text("{")
        path.chmod(0o600)
    elif case == "readable":
        path.write_text('{"plan":{}}')
        path.chmod(0o644)
    else:
        root.chmod(0o755)
    with pytest.raises(api.Blocked), receipt("org/sample", {}):
        pytest.fail("Unsafe state accepted")
    assert not (tmp_path / "other").exists()
