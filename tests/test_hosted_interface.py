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


def test_release_inventory_and_draft_readback_with_no_github_access(tmp_path):
    """Run the publisher exactly as rendered, with only an inert gh on PATH."""
    import shutil
    import sys

    import yaml

    root = Path(os.environ["CLOUD_FIXTURE"]) / "public"
    workflow = yaml.safe_load((root / ".github/workflows/release.yml").read_text())
    _, inventory, publish = workflow["jobs"]["publish"]["steps"]
    dist = tmp_path / "dist"
    dist.mkdir()
    for path in (root / "dist").glob("*"):
        if path.is_file() and not path.name.startswith("."):
            shutil.copyfile(path, dist / path.name)
    # Other matrix runners verify their own real assets. Do not transfer binary
    # uploads across PR jobs. Use inert bytes for those seven files here.
    for name in (
        "quiet-otter-gui-Linux-x86_64",
        "quiet-otter-Linux-arm64",
        "quiet-otter-gui-Linux-arm64",
        "quiet-otter-Darwin-arm64",
        "quiet-otter-gui-Darwin-arm64",
        "quiet-otter-image-arm64.tar",
        "quiet-otter-image-x86_64.tar",
    ):
        content = b"fixture"
        (dist / name).write_bytes(content)
        (dist / (name + ".sha256")).write_text(
            hashlib.sha256(content).hexdigest() + "  " + name + "\n"
        )
    tools = tmp_path / "tools"
    tools.mkdir()
    for binary in ("jq", "grep"):
        (tools / binary).symlink_to(shutil.which(binary))
    (tools / "python3").symlink_to(sys.executable)
    state = tmp_path / "state.json"
    state.write_text('{"assets":[]}')
    gh = tools / "gh"
    gh.write_text(
        f"#!{sys.executable}\n"
        + """
import hashlib, json, os, sys
from pathlib import Path
file = Path("state.json")
state = json.loads(file.read_text())
sha = os.environ["GITHUB_SHA"]
args = sys.argv[1:]
if args[0]=="api":
    path = args[1].removeprefix("repos/example/quiet-otter/")
    if path=="git/ref/heads/main":
        print(sha)
    elif path=="git/matching-refs/tags/v0.1.0":
        if "tag" in state:
            print("refs/tags/v0.1.0")
    elif path=="commits/v0.1.0":
        print(state["tag"])
    elif path=="releases/5/assets?per_page=100":
        if "--jq" in args:
            print(chr(10).join(x["name"] for x in state["assets"]))
        else:
            print(json.dumps(state["assets"]))
    else:
        raise SystemExit(3)
else:
    assert args[0]=="release" and args[2]=="v0.1.0"
    if args[1]=="view":
        if "release" not in state:
            raise SystemExit(1)
        print(json.dumps(state["release"]))
    elif args[1]=="create":
        assert "--draft" in args and args[args.index("--target")+1]==sha
        assert "release" not in state and not state.get("tag")
        state["release"]={"databaseId":5,"isDraft":True,"targetCommitish":sha}
    elif args[1]=="upload":
        assert state["release"]["isDraft"] and len(args)==4
        asset=Path(args[3])
        digest = hashlib.sha256(asset.read_bytes()).hexdigest()
        state["assets"].append({"name":asset.name, "digest":"sha256:"+digest})
    elif args[1]=="edit":
        assert args[-1]=="--draft=false" and len(state["assets"])==26
        state["release"]["isDraft"]=False
        state["tag"]=sha
    else:
        raise SystemExit(4)
file.write_text(json.dumps(state))
"""
    )
    gh.chmod(0o700)
    env = {"PATH": str(tools), "GH_REPO": "example/quiet-otter", "GITHUB_SHA": "a" * 40}

    def run(step, cwd):
        return subprocess.run(
            ["/bin/bash", "-eo", "pipefail", "-c", step["run"]],
            env=env,
            cwd=cwd,
            timeout=90,
            capture_output=True,
            text=True,
        )

    check = run(inventory, dist)
    assert check.returncode == 0, check.stderr
    asset = dist / "core.wasm"
    original = asset.read_bytes()
    asset.unlink()
    assert run(inventory, dist).returncode != 0
    asset.write_bytes(b"damaged")
    assert run(inventory, dist).returncode != 0
    asset.write_bytes(original)
    for _ in range(2):
        result = run(publish, tmp_path)
        assert result.returncode == 0, result.stderr
    published = json.loads(state.read_text())
    assert not published["release"]["isDraft"] and len(published["assets"]) == 26
    published["tag"] = "b" * 40
    state.write_text(json.dumps(published))
    assert run(publish, tmp_path).returncode != 0
    assert json.loads(state.read_text()) == published
    published.pop("tag")
    published["release"]["isDraft"] = True
    published["assets"][0]["digest"] = "wrong"
    state.write_text(json.dumps(published))
    assert run(publish, tmp_path).returncode != 0
    assert json.loads(state.read_text()) == published
