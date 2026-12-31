"""Adversarial checks of the bound control scripts. Only public hosted fixtures execute them."""

import base64
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    not os.getenv("CLOUD_FIXTURE") or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted",
    reason="Only execute generated scripts in the hosted cloud-library fixture",
)
PUBLIC = "example/quiet-otter"
PRIVATE = PUBLIC + "-private"
SHA = "b" * 40
DIGEST = "c" * 64
MARKER = "never-log-this-synthetic-value"


def module(script):
    path = Path(os.environ["CLOUD_FIXTURE"]) / script
    spec = importlib.util.spec_from_file_location("control", path)
    control = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(control)
    return control


@pytest.fixture
def job(monkeypatch):
    control = module("public/scripts/orchestrate.py")
    env = {
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_REF_PROTECTED": "true",
        "GITHUB_SHA": SHA,
        "GITHUB_REPOSITORY": PUBLIC,
        "GITHUB_REPOSITORY_ID": "123",
        "RUNNER_ENVIRONMENT": "github-hosted",
        "MGH_APP_ID": "12",
        "MGH_APP_INSTALLATION": "34",
        "MGH_APP_KEY": MARKER,
        "MGH_COMPANION_ID": "124",
        "REQUEST_DEPLOYMENT": "false",
        "ACTIONS_ID_TOKEN_REQUEST_URL": "https://auth.actions.githubusercontent.com/test?v=1",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": MARKER,
    }
    base = control.API + "/repos/"
    private, public = base + PRIVATE, base + PUBLIC
    files = Path(os.environ["CLOUD_FIXTURE"]) / "companion"
    link = json.loads((files / ".makeghrepo/binding.json").read_text())
    config = json.loads((files / "ops/policy.json").read_text())
    assert config["enabled"] is config["existing_free_infrastructure"] is False
    asset = "quiet-otter-image-arm64.tar"
    config.update(
        enabled=True,
        existing_free_infrastructure=True,
        release={"tag": "v0.1.0", "revision": SHA, "asset": asset, "sha256": DIGEST},
        tailscale={"service": "svc:synthetic", "audience": MARKER, "client_id": MARKER},
    )
    calls = []
    issues = []
    flags = {}

    def fake(url, token=None, *, data=None, form=False, method=None):
        calls.append((url, token, data, method))
        if url == control.API + "/app/installations/34/access_tokens":
            return {
                "token": MARKER,
                "repositories": [{"id": 124}],
                "permissions": (
                    {"contents": "write"} if flags.get("extra") else data["permissions"]
                ),
            }
        if url == control.API + "/installation/token":
            return {}
        if flags.get("leak"):
            raise RuntimeError(MARKER + PRIVATE + json.dumps(config))
        if url == control.API + "/repositories/124":
            return {
                "id": 124,
                "full_name": PRIVATE,
                "visibility": "private",
                "fork": False,
                "owner": {"login": "example"},
            }
        if url in (private + "/git/ref/heads/main", public + "/git/ref/heads/main"):
            return {"object": {"sha": SHA}}
        if url.startswith(private + "/contents/"):
            assert url.endswith("?ref=" + SHA)
            path = url[len(private + "/contents/") :].split("?")[0]
            obj = {"ops/policy.json": config, ".makeghrepo/binding.json": link}[path]
            data = json.dumps(obj).encode()
            return {
                "type": "file",
                "encoding": "base64",
                "size": len(data),
                "content": base64.b64encode(data).decode(),
            }
        if url == public:
            return {"id": 123, "visibility": "public"}
        if url == public + "/commits/v0.1.0":
            return {"sha": SHA}
        if url == public + "/releases/tags/v0.1.0":
            return {
                "draft": False,
                "prerelease": False,
                "target_commitish": SHA,
                "assets": [{"name": asset, "state": "uploaded", "digest": "sha256:" + DIGEST}],
            }
        if url.startswith(env["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience="):
            return {"value": MARKER}
        if url == control.TS + "/oauth/token-exchange" and form:
            return {"access_token": MARKER}
        if url == control.TS + "/tailnet/-/vip-services/svc:synthetic":
            return {"name": "svc:synthetic", "ports": ["tcp:443"]}
        if url == private + "/issues?state=all&per_page=100":
            return issues
        if url == private + "/issues" and data:
            issues.append(data)
            return {}
        raise AssertionError("Unexpected API route")

    monkeypatch.setattr(control, "app_jwt", lambda *args: MARKER)
    monkeypatch.setattr(control, "send", fake)
    return SimpleNamespace(**locals())


@pytest.mark.parametrize(
    "key,value",
    [
        ("GITHUB_EVENT_NAME", "pull_request"),
        ("GITHUB_REF", "refs/heads/topic"),
        ("GITHUB_REF_PROTECTED", "false"),
        ("RUNNER_DEBUG", "1"),
        ("RUNNER_ENVIRONMENT", "unsupported"),
        ("MGH_APP_KEY", ""),
    ],
)
def test_untrusted_control_requests_cannot_read_credentials(job, key, value):
    job.env[key] = value
    with pytest.raises(SystemExit) as caught:
        job.control.main(job.env)
    assert not job.calls and MARKER not in str(caught.value)
    if key == "MGH_APP_KEY":
        assert key in str(caught.value)


@pytest.mark.parametrize(
    "problem", ["leak", "extra", "binding", "digest", "disabled", "cost", "oidc"]
)
def test_private_errors_never_reach_public_logs_or_artifacts(job, problem, capsys):
    job.env["REQUEST_DEPLOYMENT"] = "true"
    if problem == "binding":
        job.link["source_id"] = 99
    elif problem == "digest":
        job.config["release"]["sha256"] = "a" * 64
    elif problem == "cost":
        job.config["existing_free_infrastructure"] = False
    elif problem == "disabled":
        job.config["enabled"] = False
    elif problem == "oidc":
        job.env["ACTIONS_ID_TOKEN_REQUEST_URL"] = "https://example.invalid"  # noqa: S105
    else:
        job.flags[problem] = True
    assert job.control.main(job.env) == 1
    assert job.calls[-1][3] == "DELETE"
    assert not job.issues
    out, err = capsys.readouterr()
    assert "blocked" in err
    assert all(
        word not in out + err for word in (MARKER, PRIVATE, "synthetic", DIGEST, SHA, "Traceback")
    )


def test_scoped_verification_and_idempotent_request(job, capsys):
    assert job.control.main(job.env) == 0
    assert job.calls[0][2] == {"repository_ids": [124], "permissions": {"contents": "read"}}
    assert not job.issues
    job.env["REQUEST_DEPLOYMENT"] = "true"
    for _ in range(2):
        job.calls.clear()
        assert job.control.main(job.env) == 0
        assert job.calls[0][2] == {
            "repository_ids": [124],
            "permissions": {"contents": "read", "issues": "write"},
        }
        assert job.calls[-1][3] == "DELETE"
        assert all(
            token is None
            for url, token, _, _ in job.calls
            if url.startswith(job.public + "/") or url == job.public
        )
    assert len(job.issues) == 1
    out, err = capsys.readouterr()
    assert not err
    assert all(word not in out for word in (MARKER, PRIVATE, "synthetic", DIGEST, SHA))


def test_disabled_service_cannot_touch_the_network(monkeypatch):
    service = module("companion/ops/serve.py")
    monkeypatch.setattr(service, "run", lambda *_: pytest.fail("Unexpected host access"))
    monkeypatch.setattr(sys, "argv", ["serve.py", "--apply"])
    with pytest.raises(SystemExit, match="zero-cost"):
        service.main()


def test_companion_ignores_unreviewed_local_files(tmp_path):
    companion = Path(os.environ["CLOUD_FIXTURE"]) / "companion"
    tracked = {
        str(p.relative_to(companion))
        for p in companion.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    }
    untracked = {".DS_Store", ".env", "ops/local", "ops/app.pem", ".github/workflows/ci.yml"}
    (tmp_path / ".gitignore").write_bytes((companion / ".gitignore").read_bytes())
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "--stdin"],
        cwd=tmp_path,
        input="\n".join(sorted(tracked | untracked)) + "\n",
        check=True,
        capture_output=True,
        text=True,
    )
    assert set(result.stdout.splitlines()) == untracked


@pytest.mark.parametrize(
    "problem", ["", "version", "tags", "https", "funnel", "existing", "mode", "consent"]
)
def test_only_an_explicit_safe_service_can_target_the_unix_socket(monkeypatch, problem):
    service = module("companion/ops/serve.py")
    name = "svc:example"
    calls = []

    def fake(*args):
        calls.append(args)
        if args == ("version",):
            return "1.104.3" if problem == "version" else "1.104.4"
        if args == ("status", "--json"):
            return json.dumps(
                {
                    "BackendState": "Running",
                    "Self": {"Tags": [] if problem == "tags" else ["tag:example"]},
                    "CertDomains": [] if problem == "https" else ["example.invalid"],
                }
            )
        if args == ("serve", "status", "--json"):
            return json.dumps(
                {
                    "AllowFunnel": {"example": problem == "funnel"},
                    "Services": {name: {}} if problem == "existing" else {},
                }
            )
        return ""

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        (root / "policy.json").write_text(
            json.dumps(
                {
                    "enabled": True,
                    "existing_free_infrastructure": True,
                    "tailscale": {"service": name},
                }
            )
        )
        path = root / "service.sock"
        with socket.socket(socket.AF_UNIX) as backend:
            backend.bind(str(path))
            path.chmod(0o660 if problem == "mode" else 0o600)
            monkeypatch.setattr(service, "__file__", str(root / "serve.py"))
            monkeypatch.setattr(
                service,
                "os",
                SimpleNamespace(
                    environ={"WORKFLOW_SOCKET": str(path)},
                    geteuid=lambda: 0,
                ),
            )
            monkeypatch.setattr(service, "run", fake)
            monkeypatch.setattr(
                sys, "argv", ["serve.py"] if problem == "consent" else ["serve.py", "--apply"]
            )
            if problem:
                with pytest.raises(SystemExit):
                    service.main()
            else:
                service.main()
            changes = [args for args in calls if args[:1] == ("serve",) and args[1] != "status"]
            assert changes == (
                []
                if problem
                else [("serve", "--service=" + name, "--https=443", "unix:" + str(path))]
            )


def test_secret_registration_requires_only_the_verified_admin():
    script = (Path(os.environ["CLOUD_FIXTURE"]) / "companion/ops/register.sh").read_text()
    query = re.search(r"/environments/workflow-control\" --jq '([^']+)'", script)[1]
    admin = {"type": "User", "reviewer": {"id": 9}}
    team = {"type": "Team", "reviewer": {"id": 88}}

    def reviewer(reviewers, restricted=True):
        environment = {
            "deployment_branch_policy": {
                "protected_branches": False,
                "custom_branch_policies": restricted,
            },
            "protection_rules": [{"type": "required_reviewers", "reviewers": reviewers}],
        }
        return subprocess.run(
            ["jq", "-r", query],
            input=json.dumps(environment),
            capture_output=True,
            check=True,
            text=True,
        ).stdout.strip()

    assert reviewer([admin]) == "9"
    assert reviewer([admin, team]) == reviewer([team]) == reviewer([]) == "0"
    assert not reviewer([admin], restricted=False)
    assert script.index("/branches/main") < script.index("gh secret set")


@pytest.mark.parametrize("context", ["source", "module", "metadata", "reference"])
def test_real_scanner_rejects_hidden_content(job, context, monkeypatch, capsys):
    root = Path(os.environ["CLOUD_FIXTURE"]) / "public"
    monkeypatch.chdir(root)
    control = module("public/scripts/policy.py")
    sensitive = b"fixture-" + b"person" + b"@example.test"
    adapter = Path("clients/runtime.js").read_bytes()
    module_bytes = b"\x00asm\x01\x00\x00\x00" + sensitive
    wrapped = adapter.replace(b"__WASM_BYTES__", base64.b64encode(module_bytes))

    def index(*args):
        if args[0] == "diff":
            return b"web/runtime-v0.1.0.js\0" if context == "module" else b"src/work.rs\0"
        if args[0] == "ls-files":
            return b"100644 abc 0\tname\0"
        if args[-1] == ":clients/runtime.js":
            return adapter
        return wrapped if context == "module" else sensitive

    monkeypatch.setattr(control, "git", index)
    with pytest.raises(SystemExit) as caught:
        if context == "metadata":
            control.check(sensitive.decode(), "metadata")
        elif context == "reference":
            control.check("x" * 101, "ref")
        else:
            control.scan(True)
    assert sensitive.decode() not in str(caught.value) + str(capsys.readouterr())


def test_reference_validation_never_reads_values(tmp_path, monkeypatch, capsys):
    references = module("companion/ops/reference.py")
    key = tmp_path / "fixture"
    key.write_text(MARKER)
    key.chmod(0o600)

    def forbidden(*args, **kwargs):
        pytest.fail("Read a credential value")

    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    references.validate("file", str(key))
    references.validate("op", "op://vault/item/field")
    key.chmod(0o644)
    for provider, ref in (("op", MARKER), ("file", str(key)), ("file", ""), ("file", MARKER)):
        with pytest.raises(SystemExit) as caught:
            references.validate(provider, ref)
        assert MARKER not in str(caught.value)
    assert MARKER not in str(capsys.readouterr())
