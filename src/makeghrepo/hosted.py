"""Produce one neutral, versioned Git tree bundle on a read-only Actions runner."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

import copier

from makeghrepo import registry
from makeghrepo.cloud.api import sha
from makeghrepo.cloud.bundle import LANGUAGES, NAME, OWNER, REPOSITORY, SOURCE

TEMPLATES = Path(__file__).parent / "templates"


def package_runtime(target: Path) -> None:
    """Compile the shared WASM runtime only inside the public provisioning workflow."""
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("The runtime must be prepared in public GitHub Actions")
    for command in (
        ["rustup", "target", "add", "wasm32-unknown-unknown"],
        [
            "cargo",
            "build",
            "--locked",
            "--release",
            "--target",
            "wasm32-unknown-unknown",
            "-p",
            "workflow-core",
        ],
        ["python3", "scripts/package-web.py"],
    ):
        subprocess.run(command, cwd=target, check=True, timeout=420)


def render(root: Path, request: str, revision: str, *, prebuild=False) -> dict:
    if not re.fullmatch("[a-f0-9]{32}", request):
        raise ValueError("Invalid request ID")
    result = {"schema_version": 1, "generator": sha(revision), "request": request}
    data = {
        "project_name": NAME,
        "github_owner": OWNER,
        "repository_id": REPOSITORY,
        "project_license": "MIT",
        "source_id": SOURCE,
        "languages": [lang.id for lang in registry.load().values() if lang.id in LANGUAGES],
    }
    root.mkdir(exist_ok=False)
    for template in ("cloud", "deployment"):
        target = root / template
        copier.run_copy(str(TEMPLATES / template), target, data=data, defaults=True, quiet=True)
        paths = sorted(target.rglob("*"))
        if template == "cloud" and prebuild:
            package_runtime(target)
            asset = target / "web/runtime-v0.1.0.js"
            paths.append(asset)
            result["runtime_sha256"] = hashlib.sha256(asset.read_bytes()).hexdigest()
        files = []
        for path in paths:
            if path.is_symlink():
                raise ValueError("Unexpected link in template")
            if path.is_file():
                files.append(
                    {
                        "path": path.relative_to(target).as_posix(),
                        "type": "blob",
                        "mode": "100755" if path.stat().st_mode & 0o111 else "100644",
                        "content": path.read_text(encoding="utf-8"),
                    }
                )
        result[template] = files
    (root / "tree.json").write_text(json.dumps(result, sort_keys=True))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("request")
    parser.add_argument("revision")
    args = parser.parse_args()
    render(args.output, args.request, args.revision, prebuild=True)
