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
