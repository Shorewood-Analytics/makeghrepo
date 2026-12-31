"""Inspect the prepared tree as data. All daughter code execution stays on public Actions."""

import copy
import hashlib
import json
import re
import tomllib
from pathlib import Path

import pytest
import yaml

from makeghrepo import hosted
from makeghrepo.cloud import api, bundle, contract

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"ubuntu-24.04", "ubuntu-24.04-arm", "macos-15"}


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    raw = hosted.render(tmp_path_factory.mktemp("preview") / "bundle", "a" * 32, "1" * 40)
    # The real module is produced only inside the hosted cloud-fixture job.
    body = "synthetic prebuilt module"
    raw["runtime_sha256"] = hashlib.sha256(body.encode()).hexdigest()
    raw["cloud"].append(
        {"path": "web/runtime-v0.1.0.js", "mode": "100644", "type": "blob", "content": body}
    )
    return raw


def files(tree, private=False, companion=False):
    repo = {"id": 742 if companion else 741, "full_name": "org/sample", "private": private}
    return {f["path"]: f["content"] for f in bundle.tree(tree, repo, 741)}


def test_hosted_prebuild_never_falls_back_to_caller(monkeypatch, tmp_path):
    monkeypatch.delenv("RUNNER_ENVIRONMENT", raising=False)
    with pytest.raises(RuntimeError, match="public GitHub Actions"):
        hosted.package_runtime(tmp_path)


def test_bound_tree_identity_and_private_containment(tree):
    public = files(tree)
    companion = files(tree, private=True, companion=True)
    assert all(
        p.startswith("ops/") or p in {".gitignore", ".makeghrepo/binding.json"} for p in companion
    )
    assert set(public) & set(companion) == {".gitignore"}
    assert public[".gitignore"] != companion[".gitignore"]
    assert public[".gitignore"] == files(tree, private=True)[".gitignore"]
    assert json.loads(companion[".makeghrepo/binding.json"]) == {
        "schema_version": 1,
        "repository_id": 742,
        "source_id": 741,
    }
    policy = json.loads(companion["ops/policy.json"])
    assert policy["enabled"] is False and policy["existing_free_infrastructure"] is False
    assert not policy["release"]["sha256"]
    assert json.loads(companion["ops/references.json"])["api_key_ref"] == ""
    assert "op://" not in json.dumps(public)
    assert ".DS_Store" in public[".gitignore"] and "LICENSE" not in public
    assert {f["path"] for f in tree["cloud"] if f["mode"] == "100755"} >= {
        ".githooks/commit-msg",
        ".githooks/pre-commit",
        "install.sh",
        "scripts/verify.sh",
    }
    for private in (companion, files(tree, private=True)):
        assert not any(p.lower().startswith(".github/workflows/") for p in private)
        assert not any("runs-on:" in v for v in private.values())
    with pytest.raises(api.Blocked):
        files(tree, companion=True)


@pytest.mark.parametrize(
    "section,attack",
    [
        ("cloud", "../path"),
        ("cloud", "ops/config.json"),
        ("cloud", ".git/config"),
        ("cloud", ".makeghrepo/binding.json"),
        ("cloud", "README.md"),
        ("cloud", "/absolute"),
        ("deployment", ".github/workflows/leak.yml"),
        ("deployment", "ops/../../public"),
    ],
)
def test_artifact_cannot_cross_boundaries(tree, section, attack):
    bad = copy.deepcopy(tree)
    bad[section].append({"path": attack, "type": "blob", "mode": "100644", "content": "untrusted"})
    with pytest.raises(api.Blocked):
        files(bad, private=section == "deployment", companion=section == "deployment")


def test_prebuilt_digest_is_enforced(tree):
    with pytest.raises(api.Blocked, match="digest"):
        files({**tree, "runtime_sha256": "0" * 64})


def workflows(data):
    return {
        p.split("/")[-1]: yaml.safe_load(body)
        for p, body in data.items()
        if p.startswith(".github/workflows/")
    }


def test_runner_and_secret_boundaries(tree):
    data = files(tree)
    jobs = workflows(data)
    assert set(jobs) == {"ci.yml", "release.yml", "orchestrate.yml", "invoke.yml"}
    for name in ("ci.yml", "invoke.yml", "release.yml"):
        workflow = json.dumps(jobs[name])
        assert "secrets." not in workflow and "id-token" not in workflow
        assert "pull_request_target" not in workflow
    control = jobs["orchestrate.yml"]
    # PyYAML interprets the YAML 1.1 'on' key as True.
    assert set(control[True]) == {"workflow_dispatch"}
    job = control["jobs"]["verify"]
    for guard in (
        "github.repository_id == '741'",
        "github.ref_protected",
        "refs/heads/main",
        "!github.event.repository.private",
    ):
        assert guard in job["if"]
    assert job["environment"] == "workflow-control"
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert len(job["steps"]) == 2
    assert job["steps"][0]["with"]["sparse-checkout"] == "scripts/orchestrate.py"
    assert "upload-artifact" not in json.dumps(job) and "cache@" not in json.dumps(job)
    for name in ("catalog.yml", "provision.yml", "cloud-library.yml"):
        jobs[name] = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
    for workflow in jobs.values():
        for job in workflow["jobs"].values():
            if "uses" in job:
                assert job["uses"].startswith("./.github/workflows/")
                continue
            label = job["runs-on"]
            if label == "${{ matrix.os }}":
                matrix = job["strategy"]["matrix"]
                labels = set(matrix["os"]) | {i["os"] for i in matrix.get("include", [])}
                assert labels and labels <= ALLOWED
            else:
                assert label in ALLOWED
            for step in job["steps"]:
                action = step.get("uses", "")
                if action and not action.startswith("./"):
                    assert re.fullmatch("actions/[a-z-]+@[a-f0-9]{40}", action)
    text = json.dumps([data, files(tree, private=True, companion=True), jobs]).lower()
    for phrase in (
        "self-hosted",
        "actions/runner/",
        "config.sh --url",
        "actions-runner",
        "localhost",
        "127.0.0.1",
        "0.0.0.0:",
        "[::1]",
        "tailscale funnel",
    ):
        assert phrase not in text


def test_release_and_user_invocation_are_versioned_consistently(tree):
    public = files(tree)
    descriptor = json.loads(public["library/resource.json"])
    contract.validate(descriptor, 741, "sample")
    version = descriptor["version"]
    for path in ("Cargo.toml", "library/Cargo.toml", "desktop/Cargo.toml"):
        manifest = tomllib.loads(public[path])
        assert manifest["package"]["version"] == version
        for dep in manifest["dependencies"].values():
            if isinstance(dep, str):
                assert dep.startswith("=")
            elif "path" not in dep:
                assert dep["version"].startswith("=")
    assert 'name = "workflow-core"' in public["Cargo.lock"]
    assert 'channel = "1.101.0"' in public["rust-toolchain.toml"]
    command = tomllib.loads(public["pyproject.toml"])["project"]
    assert command["version"] == version and command["dependencies"] == []
    assert command["scripts"] == {"sample": "workflow_entry:main"}
    assert "git+https://github.com/org/sample.git@v" + version in public["README.md"]
    for phrase in ("uvx --from", "uv tool install", "sh install.sh", "export PATH"):
        assert phrase in public["README.md"] or phrase in public["justfile"]
    for path in ("install.sh", ".github/workflows/release.yml", "scripts/verify-install.sh"):
        assert "v" + version in public[path]
    installer = public["install.sh"]
    assert "sha256" in installer and "https://github.com/org/" in installer
    for phrase in ("sudo ", "cargo ", "rustup ", ".profile", ".bashrc", "curl -k", "latest"):
        assert phrase not in installer
    assert "os.execv" in public["src/workflow_entry/__init__.py"]
    assert "swift test" in public["scripts/verify.sh"] and "swift/Package.swift" in public
    assert "merge_group" in public[".github/workflows/ci.yml"]


def test_storage_network_and_governance(tree):
    public = files(tree)
    compose = yaml.safe_load(public["compose.yaml"])
    service = compose["services"]["library"]
    assert compose["volumes"]["results"]["name"] == "sample_results"
    assert service["network_mode"] == "none" and service["read_only"] is True
    assert service["cap_drop"] == ["ALL"] and "ports" not in service
    assert service["volumes"][0] == "results:/data"
    assert service["volumes"][1]["bind"]["create_host_path"] is False
    assert "CREATE TABLE" in public["library/migrations/001_results.sql"]
    assert "UnixListener::bind" in public["src/http.rs"]
    assert "TcpListener" not in public["src/http.rs"]
    assert "unix:" in files(tree, private=True, companion=True)["ops/serve.py"]
    policy = json.loads(public[".makeghrepo/policy.json"])
    assert policy["checkpoint"]["enabled"] is False
    assert set(policy["limits"]) == {"ref", "metadata", "title", "commit"}
    assert "--match-head-commit" in public["scripts/finish.py"]
    assert "--admin" not in public["scripts/finish.py"]
    assert "git add" not in public["scripts/policy.py"]


def test_web_and_native_are_distinct_adapters(tree):
    data = files(tree)
    for component in (
        "<label",
        "<button",
        "<textarea",
        "<output",
        'aria-hidden="true"',
        "./style.css",
        "runtime-v0.1.0.js",
        "width=device-width",
    ):
        assert component in data["web/index.html"]
    for term in ("Workflow.measure", "navigator.gpu", "webgl2", '"2d"'):
        assert term in data["web/app.js"]
    assert "WebAssembly.instantiate" in data["clients/runtime.js"]
    assert "fetch(" not in data["clients/runtime.js"] + data["web/app.js"]
    assert "gpui" in data["desktop/Cargo.toml"]
    assert "gpui" not in data["library/Cargo.toml"]
    assert "workflow-core" in data["desktop/Cargo.toml"]
    assert 'case == "file"' in data["scripts/webkit.py"]
