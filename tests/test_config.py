import os
import stat

import pytest

from makeghrepo import config


def test_missing_file_means_nothing_is_configured():
    assert config.load() == config.Config()


def test_round_trip_is_private_to_the_user(tmp_path):
    path = tmp_path / "nested" / "config.toml"
    config.save(config.Config("Shorewood-Analytics", ("rebase", "squash")), path)
    assert config.load(path) == config.Config("Shorewood-Analytics", ("squash", "rebase"))
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert not list(path.parent.glob("*.tmp"))


def test_env_var_selects_the_path(monkeypatch, tmp_path):
    monkeypatch.setenv("MAKEGHREPO_CONFIG", str(tmp_path / "x.toml"))
    assert config.config_path() == tmp_path / "x.toml"
    monkeypatch.delenv("MAKEGHREPO_CONFIG")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.config_path() == tmp_path / "makeghrepo" / "config.toml"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("all", ("squash", "merge", "rebase")),
        ("rebase, squash,squash", ("squash", "rebase")),
        (["merge"], ("merge",)),
    ],
)
def test_merge_methods_are_canonical(raw, expected):
    assert config.parse_merge_methods(raw) == expected


@pytest.mark.parametrize("raw", ["", "fast-forward", "squash,octopus", ","])
def test_invalid_merge_methods_are_rejected(raw):
    with pytest.raises(config.ConfigError):
        config.parse_merge_methods(raw)


@pytest.mark.parametrize(
    "text",
    [
        'owner = "../evil"\n',
        "owner = 5\n",
        'merge_methods = "squash"\n',
        'merge_methods = ["squash", "bogus"]\n',
        'surprise = "x"\n',
        "owner = \n",
    ],
)
def test_invalid_files_are_errors_never_ignored(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text)
    with pytest.raises(config.ConfigError):
        config.load(path)


def test_save_refuses_an_invalid_owner(tmp_path):
    with pytest.raises(ValueError):
        config.save(config.Config('x"\nmerge_methods = []'), tmp_path / "c.toml")
    assert not (tmp_path / "c.toml").exists()


def test_layout_and_visibility_round_trip(tmp_path):
    path = tmp_path / "c.toml"
    cfg = config.Config("acme", None, "~/work/GitHub", "owner-visibility", "private")
    config.save(cfg, path)
    assert config.load(path) == cfg
    assert cfg.private is True
    assert config.Config().private is False  # public unless chosen otherwise


@pytest.mark.parametrize(
    "text",
    [
        'layout = "sideways"\n',
        'visibility = "internal"\n',
        'base_dir = "relative/path"\n',
        'base_dir = ""\n',
        "base_dir = 5\n",
    ],
)
def test_invalid_location_settings_are_errors(tmp_path, text):
    path = tmp_path / "c.toml"
    path.write_text(text)
    with pytest.raises(config.ConfigError):
        config.load(path)


def test_project_dir_layouts(tmp_path):
    base = tmp_path
    assert config.project_dir(base, None, "acme", "x", False) == base / "x"
    assert config.project_dir(base, "flat", "acme", "x", True) == base / "x"
    assert config.project_dir(base, "owner", "acme", "x", True) == base / "acme" / "x"
    assert config.project_dir(base, "owner-visibility", "acme", "x", True) == (
        base / "acme" / "private" / "x"
    )
    assert config.project_dir(base, "owner-visibility", "acme", "x", False) == (
        base / "acme" / "public" / "x"
    )


def test_base_dir_precedence(monkeypatch, tmp_path):
    monkeypatch.delenv("MAKEGHREPO_DIR", raising=False)
    assert config.base_dir(config.Config()) == (
        __import__("pathlib").Path("~/code/GitHub").expanduser().resolve()
    )
    assert config.base_dir(config.Config(base_dir=str(tmp_path / "saved"))) == tmp_path / "saved"
    monkeypatch.setenv("MAKEGHREPO_DIR", str(tmp_path / "env"))
    assert config.base_dir(config.Config(base_dir=str(tmp_path / "saved"))) == tmp_path / "env"
