import pytest


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory, monkeypatch):
    """Keep tests away from the user's global git config (signing, hooks, identity)."""
    cfg = tmp_path_factory.mktemp("gitcfg") / "gitconfig"
    cfg.write_text("[init]\n\tdefaultBranch = main\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test User")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    """No GitHub traffic or local builds. Exercise real orchestration against GitHub responses."""
    import subprocess

    from cloud_github import ResponseError, respond, setup

    from makeghrepo import scaffold
    from makeghrepo.cloud import api

    state = setup()

    def request(path, method="GET", body=None, **kwargs):
        try:
            return respond(state, path, method, body, **kwargs)
        except ResponseError as exc:
            raise api.APIError(f"{method} {path}", exc.args[0]) from None

    def forbidden(*args, **kwargs):
        pytest.fail("Cloud bootstrap tried to run a local build, render or process")

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(api, "request", request)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(scaffold, "render", forbidden)
    monkeypatch.setattr(scaffold, "smoke_test", forbidden)
    return state
