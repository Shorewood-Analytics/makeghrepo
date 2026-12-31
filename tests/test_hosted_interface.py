"""Proof that the generated subtree and the actual cloud-built executable interoperate."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest
from cloud_github import respond, setup
from typer.testing import CliRunner

from makeghrepo.cli import app
from makeghrepo.cloud import api
from makeghrepo.cloud.subtrees import git, integrate

pytestmark = pytest.mark.skipif(
    not os.environ.get("CLOUD_FIXTURE") or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted",
    reason="This test consumes a public cloud build",
)


def test_index_lookup_and_call_real_compiled_operation(monkeypatch, tmp_path):
    public = Path(os.environ["CLOUD_FIXTURE"]) / "public"
    slug = "example/quiet-otter"
    head = git(public, "rev-parse", "HEAD")
    root = tmp_path / "index"
    source = tmp_path / "objects"
    for directory in (root, source):
        directory.mkdir()
        git(directory, "init", "-b", "main")
    git(source, "fetch", "--no-tags", str(public), head)
    git(source, "update-ref", "HEAD", head)
    path = root / "catalog.json"
    path.write_text('{"schema_version":1,"resources":{}}')
    git(root, "add", ".")
    git(root, "commit", "-m", "Fixture collection")
    assert integrate(root, source, slug, 123, head)
    state = setup()
    state["catalog"] = json.loads(path.read_text())
    state["repos"][slug] = {"full_name": slug, "private": False, "id": 123}
    state["heads"][slug] = head
    cap = state["catalog"]["resources"]["123"]["capabilities"][0]
    assert cap["invocation"]["cli"] == ["quiet-otter", "measure"]
    assert cap["schedule"]["default"] == "off"
    asset = public / "dist/quiet-otter-Linux-x86_64"
    digest = (asset.parent / (asset.name + ".sha256")).read_text().split()
    assert digest == [hashlib.sha256(asset.read_bytes()).hexdigest(), asset.name]

    def github(path, method="GET", body=None, **kwargs):
        if path.endswith("/invoke.yml/dispatches") and method == "POST":
            inputs = body["inputs"]
            assert inputs["revision"] == head and inputs["operation"] == "measure"
            result = subprocess.run(
                [str(asset), "measure"],
                input=inputs["payload"],
                check=True,
                timeout=15,
                capture_output=True,
                text=True,
                env={},
            )
            state["result"] = json.loads(result.stdout)
        return respond(state, path, method, body, **kwargs)

    monkeypatch.setattr(api, "request", github)
    runner = CliRunner()
    selection = runner.invoke(app, ["--complete", slug + ":m"])
    assert selection.stdout.strip() == slug + ":measure"
    result = runner.invoke(app, ["--invoke", selection.stdout.strip()], input='{"text":"one 二"}')
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == state["result"] == {"characters": 5, "words": 2}
    assert "private" not in path.read_text()
    assert not list(root.rglob("ops"))
