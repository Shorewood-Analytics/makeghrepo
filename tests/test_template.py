import json
import os
import stat
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest
import yaml

from makeghrepo import github, scaffold

ALL = list(scaffold.LANGUAGES)
COMBOS = [[], ["python"], ["rust", "docker"], ["swift", "python"], ["js", "css", "api"],
          ["c", "cpp", "objc", "objcpp"], ["postgres", "sql", "shell"], ALL]  # fmt: skip


def render(tmp_path: Path, languages, private=False, **extra) -> Path:
    dest = tmp_path / "quiet-otter"
    data = {
        "project_name": "quiet-otter",
        "package_name": "quiet_otter",
        "description": "a test project",
        "author_name": "Test User",
        "github_owner": "someone",
        "private": private,
        "languages": languages,
    }
    scaffold.render(dest, {**data, **extra})
    return dest


def files_of(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}


BASE = {
    ".copier-answers.yml", "mise.toml", ".makeghrepo/bump_version.py",
    ".gitignore", ".editorconfig", "README.md", "AGENTS.md", "CLAUDE.md", "SECURITY.md",
    ".github/dependabot.yml", ".github/pull_request_template.md", ".github/workflows/ci.yml",
    ".github/workflows/release.yml", ".github/workflows/codeql.yml",
    ".github/ISSUE_TEMPLATE/bug.yml", ".github/ISSUE_TEMPLATE/feature.yml",
    ".github/ISSUE_TEMPLATE/epic.yml", ".github/ISSUE_TEMPLATE/config.yml",
}  # fmt: skip


def test_no_language_is_just_the_base(tmp_path):
    assert files_of(render(tmp_path, [])) == BASE


@pytest.mark.parametrize("private", [False, True])
@pytest.mark.parametrize("project_license", [None, "none", "MIT"])
def test_license_grant_requires_an_explicit_choice(tmp_path, private, project_license):
    import json

    options = {} if project_license is None else {"project_license": project_license}
    dest = render(tmp_path, ["python", "rust", "js", "api"], private=private, **options)
    metadata = [
        tomllib.loads((dest / "pyproject.toml").read_text())["project"],
        tomllib.loads((dest / "Cargo.toml").read_text())["package"],
        json.loads((dest / "package.json").read_text()),
        yaml.safe_load((dest / "openapi.yaml").read_text())["info"],
    ]
    if project_license == "MIT":
        assert all(item["license"] == "MIT" for item in metadata[:3])
        assert metadata[3]["license"] == {"name": "MIT", "identifier": "MIT"}
        assert (dest / "LICENSE").read_text().startswith("MIT License\n")
        assert "Test User" in (dest / "LICENSE").read_text()
    else:
        assert all("license" not in item for item in metadata)
        assert not (dest / "LICENSE").exists()
    assert metadata[2]["private"] is True


@pytest.mark.parametrize("private", [False, True])
def test_owner_push_docs_keep_agents_on_prs(tmp_path, private):
    dest = render(tmp_path, [], private=private)
    agents = (dest / "AGENTS.md").read_text()
    readme = (dest / "README.md").read_text()
    assert "never push directly to `main` or use the owner's bypass" in agents
    assert "even when authenticated as the owner" in agents
    assert (dest / ".github/workflows/ci.yml").is_file() is not private
    if private:
        assert "GitHub Actions is disabled" in agents
        assert "no ruleset is installed" in readme
    else:
        assert "`ci` check must pass for agent-authored work" in agents
        assert "owner (`someone`)" in readme
        assert "without a PR or passing CI" in readme
        assert "Force-push and deletion remain blocked for everyone." in readme
        assert "merged by merge, squash, rebase" in readme


def test_readme_states_the_merge_methods_actually_enabled(tmp_path):
    readme = (render(tmp_path, [], merge_methods=["squash"]) / "README.md").read_text()
    assert "merged by squash" in readme
    assert "Force-push, deletion, and merge commits remain blocked for everyone." in readme


@pytest.mark.parametrize(
    ("lang", "marker"), [(lang.id, lang.marker) for lang in scaffold.LANGS.values()]
)
def test_each_language_adds_only_its_files(tmp_path, lang, marker):
    got = files_of(render(tmp_path, [lang]))
    assert marker in got
    assert got >= BASE
    others = {m for lang_, m in [("rust", "Cargo.toml"), ("python", "pyproject.toml")]
              if lang_ != lang}  # fmt: skip
    assert not (others & got)


def test_python_default_is_a_runnable_console_script(tmp_path):
    dest = render(tmp_path, ["python"])
    assert "def main() -> None:" in (dest / "src/quiet_otter/__init__.py").read_text()
    assert "[project.scripts]" in (dest / "pyproject.toml").read_text()
    assert not (dest / "src/quiet_otter/py.typed").exists()


def test_python_lib_flavor_has_no_console_script(tmp_path):
    dest = render(tmp_path, ["python"], py_lib=True)
    init = (dest / "src/quiet_otter/__init__.py").read_text()
    assert "def hello() -> str:" in init and "def main" not in init
    assert "[project.scripts]" not in (dest / "pyproject.toml").read_text()
    assert (dest / "src/quiet_otter/py.typed").exists()
    assert "hello()" in (dest / "tests/test_smoke.py").read_text()


@pytest.mark.parametrize("package", ["quiet_otter", "class"])
def test_python_library_docker_command_runs_without_a_console_script(tmp_path, package):
    dest = render(tmp_path, ["python", "docker"], py_lib=True, package_name=package)
    command = next(
        line[4:]
        for line in (dest / "Dockerfile").read_text().splitlines()
        if line.startswith("CMD ")
    )
    executable, *args = json.loads(command)
    assert executable == "/app/.venv/bin/python"
    run = subprocess.run(
        [sys.executable, *args],
        env={**os.environ, "PYTHONPATH": str(dest / "src")},
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert run.stdout.strip() == "Hello from quiet-otter!"


@pytest.mark.parametrize("langs", COMBOS, ids=lambda c: "+".join(c) or "none")
def test_rendered_output_is_clean(tmp_path, langs):
    dest = render(tmp_path, langs)
    for path in dest.rglob("*"):
        assert "[[" not in path.name and "[%" not in path.name and not path.name.endswith(".jinja")
        if path.is_file():
            text = path.read_text()
            assert "[[ " not in text and "[% " not in text, path
    for path in (dest / ".github").rglob("*.yml"):
        assert yaml.safe_load(path.read_text()), path


@pytest.mark.parametrize("langs", COMBOS, ids=lambda c: "+".join(c) or "none")
def test_ci_rollup_needs_every_job(tmp_path, langs):
    ci = yaml.safe_load((render(tmp_path, langs) / ".github/workflows/ci.yml").read_text())
    jobs = ci["jobs"]
    assert github.REQUIRED_CHECK in jobs
    assert set(jobs[github.REQUIRED_CHECK]["needs"]) == set(jobs) - {github.REQUIRED_CHECK}
    assert ci["permissions"] == {"contents": "read"}


def test_dependabot_follows_languages(tmp_path):
    dep = yaml.safe_load((render(tmp_path, ALL) / ".github/dependabot.yml").read_text())
    ecosystems = {u["package-ecosystem"] for u in dep["updates"]}
    declared = {lang.dependabot["ecosystem"] for lang in scaffold.LANGS.values() if lang.dependabot}
    assert ecosystems == {"github-actions"} | declared


def test_private_repo_has_no_github_actions_files_at_all(tmp_path):
    """Actions is disabled on private repos, so nothing may ship that implies it runs."""
    dest = render(tmp_path, ["python", "rust", "docker"], private=True)
    workflow_files = [
        p
        for p in (dest / ".github/workflows").rglob("*")
        if p.is_file() and ".claude" not in p.parts  # a tool-local scratch marker is not ours
    ]
    assert not workflow_files
    assert not (dest / ".github/dependabot.yml").exists()  # Dependabot runs on Actions minutes
    assert not [
        p for p in files_of(dest) if ("workflows" in p and ".claude" not in p) or "dependabot" in p
    ]
    assert (dest / ".github/pull_request_template.md").is_file()  # not Actions
    local_checks = (dest / "AGENTS.md").read_text()
    assert "GitHub Actions is disabled" in local_checks
    assert "cargo" in local_checks  # the local checks are the only gate left


def test_codeql_languages(tmp_path):
    wf = yaml.safe_load((render(tmp_path, ALL) / ".github/workflows/codeql.yml").read_text())
    langs = {m["language"] for m in wf["jobs"]["analyze"]["strategy"]["matrix"]["include"]}
    declared = {lang.codeql["language"] for lang in scaffold.LANGS.values() if lang.codeql}
    assert langs == {"actions"} | declared


def test_python_and_swift_tests_dont_collide(tmp_path):
    got = files_of(render(tmp_path, ["python", "swift"]))
    assert "tests/test_smoke.py" in got
    assert any(p.startswith("SwiftTests/") for p in got)
    assert not any(p.startswith("Tests/") for p in got)


@pytest.mark.parametrize(
    "pattern", [".DS_Store", "*.sqlite", "*.sqlite3", "*.db", "*.duckdb", ".env", "target/",
                "node_modules/", ".build/", "pgdata/"],
)  # fmt: skip
def test_gitignore_covers(tmp_path, pattern):
    assert pattern in (render(tmp_path, []) / ".gitignore").read_text().splitlines()


def test_shell_script_is_executable(tmp_path):
    mode = (render(tmp_path, ["shell"]) / "scripts/hello.sh").stat().st_mode
    assert mode & stat.S_IXUSR


def test_hostile_description_stays_a_string(tmp_path):
    """Quotes/backslashes must not break out of TOML/JSON strings (e.g. to add [tool.uv])."""
    evil = 'x" \\ """; [tool.uv] index-url = "https://evil.example" é'
    dest = render(tmp_path, ["python", "rust", "js"], description=evil, author_name='A "B"')
    py = tomllib.loads((dest / "pyproject.toml").read_text())
    assert py["project"]["description"] == evil
    assert py["project"]["authors"][0]["name"] == 'A "B"'
    assert "uv" not in py["tool"]
    assert tomllib.loads((dest / "Cargo.toml").read_text())["package"]["description"] == evil
    import json

    assert json.loads((dest / "package.json").read_text())["description"] == evil


def test_refuses_non_empty_dest(tmp_path):
    (tmp_path / "quiet-otter").mkdir()
    (tmp_path / "quiet-otter" / "keep").write_text("keep me")
    with pytest.raises(FileExistsError):
        render(tmp_path, [])
    assert (tmp_path / "quiet-otter" / "keep").read_text() == "keep me"


def test_language_aliases():
    assert scaffold.language("C++") == "cpp"
    assert scaffold.language("objc++") == "objcpp"
    assert scaffold.language("pg") == "postgres"
    assert scaffold.language("quiet-otter") is None


def test_smoke_skips_missing_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(scaffold.shutil, "which", lambda _: None)
    lines = []
    scaffold.smoke_test(tmp_path, ["rust", "swift"], lines.append)
    assert all("skip" in line for line in lines) and len(lines) == 5


def test_skip_local_checks_still_makes_lockfiles(tmp_path, monkeypatch):
    """A constrained host can skip compiling/testing, but not the lockfile CI/Docker need."""
    monkeypatch.setenv("MAKEGHREPO_SKIP_LOCAL_CHECKS", "1")
    monkeypatch.setattr(scaffold.shutil, "which", lambda _: "/bin/x")  # every tool "installed"
    ran = []

    def fake_run(cmd, **kwargs):
        ran.append(cmd)
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(scaffold.subprocess, "run", fake_run)
    lines = []
    scaffold.smoke_test(tmp_path, ["python", "rust"], lines.append)
    assert ran == [("uv", "lock")]  # rust has no required lockfile step, so it's fully skipped
    assert any("MAKEGHREPO_SKIP_LOCAL_CHECKS" in line for line in lines)


def test_skip_local_checks_does_not_probe_docker(tmp_path, monkeypatch):
    monkeypatch.setenv("MAKEGHREPO_SKIP_LOCAL_CHECKS", "1")
    monkeypatch.setattr(scaffold, "_probe_ok", lambda *args: pytest.fail("daemon was probed"))
    calls = _fake_run(monkeypatch)
    lines = []
    scaffold.smoke_test(tmp_path, ["docker"], lines.append)
    assert calls == []
    assert any("MAKEGHREPO_SKIP_LOCAL_CHECKS" in line for line in lines)


@pytest.mark.slow
def test_python_project_passes_its_own_checks(tmp_path):
    """End-to-end: uv lock/sync, ruff, pytest, uv audit and uv build inside a new project."""
    dest = render(tmp_path, ["python"])
    scaffold.smoke_test(dest, ["python"], lambda _: None)
    assert list((dest / "dist").glob("*.whl"))


@pytest.mark.slow
@pytest.mark.skipif(os.environ.get("CI") is None and not scaffold.shutil.which("cargo"),
                    reason="needs cargo")  # fmt: skip
def test_rust_project_passes_clippy(tmp_path):
    dest = render(tmp_path, ["rust"])
    scaffold.smoke_test(dest, ["rust"], lambda _: None)


@pytest.mark.parametrize(("lang", "tool"), [("python", "uv"), ("js", "npm"), ("css", "npm")])
def test_lockfile_tools_are_required(tmp_path, monkeypatch, lang, tool):
    monkeypatch.setattr(scaffold.shutil, "which", lambda t: None if t == tool else "/bin/x")
    with pytest.raises(RuntimeError, match=tool):
        scaffold.smoke_test(tmp_path, [lang], lambda _: None)


def test_cargo_plugin_subcommands_skip_when_only_cargo_itself_is_installed(tmp_path, monkeypatch):
    """cargo on PATH doesn't mean cargo-fmt/cargo-clippy are (e.g. an apt-installed
    rustc/cargo with no rustup components) — those must skip gracefully instead of
    hitting cargo's own "no such command" failure."""
    calls = _fake_run(monkeypatch)
    monkeypatch.setattr(
        scaffold.shutil, "which", lambda t: None if t in ("cargo-fmt", "cargo-clippy") else "/bin/x"
    )
    scaffold.smoke_test(tmp_path, ["rust"], lambda _: None)
    assert ("cargo", "fmt", "--check") not in calls
    assert ("cargo", "clippy", "--all-targets", "--", "-D", "warnings") not in calls
    assert ("cargo", "test", "-q") in calls


def test_cargo_itself_missing_skips_everything_not_just_the_plugins(tmp_path, monkeypatch):
    """The plugin-binary check must not shadow the base "is cargo even here" check —
    a stray cargo-fmt/cargo-clippy on PATH with no cargo itself must still skip."""
    calls = _fake_run(monkeypatch)
    monkeypatch.setattr(scaffold.shutil, "which", lambda t: None if t == "cargo" else "/bin/x")
    scaffold.smoke_test(tmp_path, ["rust"], lambda _: None)
    assert calls == []


def _fake_run(monkeypatch, handler=None):
    """Replace subprocess.run; `handler(cmd) -> int | None` picks the exit code (default 0)."""
    calls: list[tuple[str, ...]] = []

    def fake(cmd, **kwargs):
        calls.append(cmd)
        code = handler(cmd) if handler else 0
        return type("R", (), {"returncode": code or 0, "stdout": "", "stderr": "failed"})()

    monkeypatch.setattr(scaffold.subprocess, "run", fake)
    monkeypatch.setattr(scaffold.shutil, "which", lambda _: "/bin/x")
    return calls


def test_chain_language_keeps_its_own_command_order(tmp_path, monkeypatch):
    """rust's fmt/clippy/test share a target dir; pooling with python must not reorder them."""
    calls = _fake_run(monkeypatch)
    scaffold.smoke_test(tmp_path, ["rust", "python"], lambda _: None)
    rust_calls = [c for c in calls if c[0] == "cargo"]
    assert rust_calls == list(scaffold.CHECKS["rust"])


def test_setup_completes_before_any_pooled_command(tmp_path, monkeypatch):
    """uv sync must finish before any `uv run` starts, or ruff/pytest can race the sync."""
    done = {"lock": False, "sync": False}
    violations = []

    def handler(cmd):
        if cmd == ("uv", "lock"):
            done["lock"] = True
        elif cmd == ("uv", "sync", "--locked"):
            done["sync"] = True
        elif not (done["lock"] and done["sync"]):
            violations.append(cmd)
        return 0

    _fake_run(monkeypatch, handler)
    scaffold.smoke_test(tmp_path, ["python"], lambda _: None)
    assert violations == []


def test_pooled_uv_run_commands_get_no_sync(tmp_path, monkeypatch):
    """Once uv sync has run, concurrent `uv run` checks shouldn't each re-check/re-sync."""
    calls = _fake_run(monkeypatch)
    scaffold.smoke_test(tmp_path, ["python"], lambda _: None)
    assert ("uv", "lock") in calls
    assert ("uv", "sync", "--locked") in calls
    run_calls = [c for c in calls if c[:2] == ("uv", "run")]
    assert run_calls and all(c[2] == "--no-sync" for c in run_calls)


def test_first_failure_reported_in_declared_order(tmp_path, monkeypatch):
    """A later pooled command failing faster than an earlier one must not win the race."""

    def handler(cmd):
        if cmd == ("uv", "run", "--no-sync", "ruff", "format", "--check"):
            time.sleep(0.2)  # declared first, but slower than the failure below
            return 1
        if cmd == ("uv", "build", "-q"):
            return 1  # declared last, fails immediately
        return 0

    _fake_run(monkeypatch, handler)
    with pytest.raises(RuntimeError, match="ruff format"):
        scaffold.smoke_test(tmp_path, ["python"], lambda _: None)


def test_a_failure_stops_other_units_before_their_next_command(tmp_path, monkeypatch):
    """A fast failure elsewhere must stop a slow chain before its next (not current) step —
    a real cargo/cmake build shouldn't keep running to completion on a fanless host once
    the whole smoke_test is already going to fail."""

    def handler(cmd):
        if cmd == ("cargo", "fmt", "--check"):
            time.sleep(0.2)  # gives the fast failure below time to set the stop event
            return 0
        if cmd == ("uv", "run", "--no-sync", "ruff", "format", "--check"):
            return 1  # fails immediately
        return 0

    calls = _fake_run(monkeypatch, handler)
    with pytest.raises(RuntimeError, match="ruff format"):
        scaffold.smoke_test(tmp_path, ["rust", "python"], lambda _: None)
    assert ("cargo", "fmt", "--check") in calls  # already running: allowed to finish
    assert ("cargo", "clippy", "--all-targets", "--", "-D", "warnings") not in calls
    assert ("cargo", "test", "-q") not in calls


def test_swift_manifest_has_no_trailing_commas(tmp_path):
    for langs in (["swift"], ["swift", "python"]):
        text = (render(tmp_path / "+".join(langs), langs) / "Package.swift").read_text()
        assert ",\n        )" not in text and ",\n    ]" not in text


def test_python_support_floor_is_313_and_default_interpreter_is_315(tmp_path):
    dest = render(tmp_path, ["python", "docker"])
    py = tomllib.loads((dest / "pyproject.toml").read_text())
    assert py["project"]["requires-python"] == ">=3.13"
    assert (dest / ".python-version").read_text().strip() == "3.15"
    assert "FROM python:3.15-" in (dest / "Dockerfile").read_text()
    ci = yaml.safe_load((dest / ".github/workflows/ci.yml").read_text())
    assert ci["jobs"]["python"]["strategy"]["matrix"]["python-version"] == ["3.13", "3.14", "3.15"]


def test_every_dockerfile_branch_owns_data_before_declaring_the_volume(tmp_path):
    """A fresh named volume copies /data's owner from the image: it must exist and be owned
    by the runtime user before VOLUME, or the non-root app cannot write to it."""
    for lang in (None, "python", "rust", "go", "js", "ts", "ruby", "c"):
        langs = ["docker"] + ([lang] if lang else [])
        text = (render(tmp_path / "+".join(langs), langs) / "Dockerfile").read_text()
        volume = text.index('VOLUME ["/data"]')
        owned = [text.rfind(marker, 0, volume) for marker in ("chown ", "--chown=")]
        assert max(owned) != -1, f"{langs}: /data is never given to the runtime user"


def test_compose_is_one_named_project_with_a_healthy_database(tmp_path):
    compose = yaml.safe_load(
        (render(tmp_path, ["docker", "postgres"]) / "compose.yaml").read_text()
    )
    assert compose["name"] == "quiet-otter"
    assert compose["services"]["app"]["depends_on"]["db"]["condition"] == "service_healthy"
    assert "healthcheck" in compose["services"]["db"]
    assert set(compose["volumes"]) == {"appdata", "pgdata"}
    assert compose["services"]["db"]["ports"] == ["127.0.0.1::5432"]  # loopback, free host port


def test_swift_scaffold_ships_a_tested_command_line(tmp_path):
    text = (render(tmp_path, ["swift"]) / "Package.swift").read_text()
    assert ".executableTarget" in text and ".executable(" in text
    assert ".macOS(.v13)" in text  # the tests use String.contains, unavailable on SwiftPM's default


CREDENTIAL_VARS = {"GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK", "DBUS_SESSION_BUS_ADDRESS"}


def test_checks_run_without_credential_channels(tmp_path, monkeypatch):
    for key in CREDENTIAL_VARS:
        monkeypatch.setenv(key, "secret")
    monkeypatch.setenv("KEEP_ME", "1")
    envs = []

    def fake(cmd, **kwargs):
        envs.append(kwargs["env"])
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(scaffold.subprocess, "run", fake)
    monkeypatch.setattr(scaffold.shutil, "which", lambda _: "/bin/x")
    scaffold.smoke_test(tmp_path, ["shell"], lambda _: None)
    assert envs
    for env in envs:
        assert env["KEEP_ME"] == "1"
        assert not CREDENTIAL_VARS & set(env)


@pytest.mark.parametrize(("system", "runs"), [("Linux", False), ("Darwin", True)])
def test_objc_blocks_the_shared_cmake_checks_off_macos(tmp_path, monkeypatch, system, runs):
    monkeypatch.setattr(scaffold.platform, "system", lambda: system)
    calls = _fake_run(monkeypatch)
    lines = []
    scaffold.smoke_test(tmp_path, ["c", "objc"], lines.append)
    assert any(c[0] in ("cmake", "ctest") for c in calls) is runs
    assert any("objc needs Darwin" in line for line in lines) is not runs


def test_docker_smoke_lints_without_a_daemon(tmp_path, monkeypatch):
    calls = _fake_run(monkeypatch, lambda cmd: int(cmd == ("docker", "info")))
    scaffold.smoke_test(tmp_path, ["docker"], lambda _: None)
    assert calls == [("hadolint", "Dockerfile")]


def test_npm_installs_skip_lifecycle_scripts():
    installs = [c for cmds in scaffold.CHECKS.values() for c in cmds if c[:2] == ("npm", "install")]
    assert installs and all("--ignore-scripts" in c for c in installs)


def test_npx_and_uvx_tools_are_pinned():
    tools = [c for cmds in scaffold.CHECKS.values() for c in cmds if c[0] in ("npx", "uvx")]
    assert tools
    for cmd in tools:
        spec = next(arg for arg in cmd[1:] if not arg.startswith("-"))
        assert "==" in spec or spec.rpartition("@")[0], cmd


def test_sql_with_postgres_still_lints_the_db_dir(tmp_path, monkeypatch):
    calls = _fake_run(monkeypatch)
    scaffold.smoke_test(tmp_path, ["postgres", "sql"], lambda _: None)
    assert any(c[:2] == ("uvx", "sqlfluff==4.3.0") and c[-1] == "db" for c in calls)
