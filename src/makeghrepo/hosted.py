"""Render the shared starter on a GitHub-hosted runner; never provision repositories."""

from __future__ import annotations

import argparse
import re
import keyword
import subprocess
from pathlib import Path

from makeghrepo.scaffold import render


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    # All generated identifiers must work in Cargo and Python.
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", args.name):
        parser.error("name must start with a letter and contain lowercase letters, digits or dashes")
    if keyword.iskeyword(args.name.replace("-", "_")):
        parser.error("name cannot be a Python keyword")
    render(
        args.destination,
        {
            "project_name": args.name,
            "languages": ["rust", "python", "shell"],
            "py_lib": True,
            "shared_starter": True,
        },
    )
    # Hosted setup generates both lockfiles without compiling a project.
    subprocess.run(
        ["uv", "lock"], cwd=args.destination, check=True, timeout=120
    )
    subprocess.run(
        ["cargo", "generate-lockfile"], cwd=args.destination, check=True, timeout=120
    )


if __name__ == "__main__":
    main()
