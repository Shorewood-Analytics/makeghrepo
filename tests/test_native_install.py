"""Exercise the documented v0.51.0 installer against inert host/download fixtures."""

import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("system", "machine", "libc", "target"),
    [
        ("Darwin", "arm64", "", "aarch64-apple-darwin"),
        ("Linux", "aarch64", "glibc 2.39", "aarch64-unknown-linux-gnu"),
        ("Linux", "x86_64", "glibc 2.41", "x86_64-unknown-linux-gnu"),
        ("Linux", "aarch64", "glibc 2.38", None),
        ("Linux", "x86_64", "musl 1.2.5", None),
        ("Linux", "x86_64", "", None),
        ("Darwin", "x86_64", "", None),
    ],
)
def test_native_installer_selects_host_asset_and_rejects_mismatches(
    tmp_path, system, machine, libc, target
):
    docs = (Path(__file__).parents[1] / "docs/install.md").read_text()
    section = docs.split("## Native Rust binaries", 1)[1]
    command = section.split("```sh\n", 1)[1].split("\n```", 1)[0]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stubs = {
        "uname": 'case "$1" in -s) echo "$OS_FIXTURE";; -m) echo "$ARCH_FIXTURE";; esac',
        "getconf": 'echo "$LIBC_FIXTURE"',
        "gh": """
while [ "$#" -gt 0 ]; do
    case "$1" in
        --pattern) name=$2; shift 2 ;;
        --dir) dest=$2; shift 2 ;;
        *) shift ;;
    esac
done
echo "$name" > "$HOME/request"
printf '%s\\n' '#!/bin/sh' 'echo ran > "$HOME/executed"' > "$dest/$name"
""",
    }
    for name, stub in stubs.items():
        path = bin_dir / name
        path.write_text("#!/bin/sh\nset -eu\n" + stub + "\n")
        path.chmod(0o755)
    env = {
        "PATH": str(bin_dir) + os.pathsep + os.defpath,
        "HOME": str(tmp_path),
        "OS_FIXTURE": system,
        "ARCH_FIXTURE": machine,
        "LIBC_FIXTURE": libc,
    }
    run = subprocess.run(["sh", "-c", command], env=env, capture_output=True, text=True, timeout=10)
    assert run.returncode != 0
    assert not (tmp_path / "executed").exists()
    assert not (tmp_path / ".local").exists()
    if target:
        assert (tmp_path / "request").read_text().strip() == f"makeghrepo-{target}"
        assert "FAILED" in run.stdout + run.stderr
    else:
        assert not (tmp_path / "request").exists()
