"""Bundle the shared implementation without depending on the stable distribution.

A checkout build reads ../src. An sdist carries the same sources in _shared;
building its wheel must work without the parent checkout or network access.
Neither artifact installs the stable makeghrepo console script.
"""

import json
import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root)
        shared = root / "_shared" / "makeghrepo"
        if not shared.is_dir():
            shared = root.parent / "src" / "makeghrepo"
        if not (shared / "registry.py").is_file():
            raise RuntimeError("beta build needs the bundled makeghrepo sources")
        target = "makeghrepo" if self.target_name == "wheel" else "_shared/makeghrepo"
        manifest = json.loads((root / "shared-files.json").read_text())
        files = manifest.get("files") if isinstance(manifest, dict) else None
        if (
            not isinstance(manifest, dict)
            or manifest.get("schema") != 1
            or not isinstance(files, list)
            or not all(isinstance(name, str) for name in files)
            or "registry.py" not in files
            or len(set(files)) != len(files)
        ):
            raise RuntimeError("invalid beta shared-source manifest")
        # force_include bypasses normal build exclusions. Enumerating the local
        # directory would bundle untracked .env files, credentials or scratch
        # code. Include only this reviewed manifest, also shipped in the sdist.
        payload = {}
        for name in files:
            relative = PurePosixPath(name)
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or str(relative) != name
                or "\\" in name
                or "__pycache__" in relative.parts
                or relative.suffix in {".pyc", ".pyo"}
            ):
                raise RuntimeError("unsafe path in beta shared-source manifest")
            source = shared.joinpath(*relative.parts)
            path = shared
            for part in ("", *relative.parts):
                path = path / part
                if path.is_symlink():
                    raise RuntimeError(f"unexpected symlink in shared package: {relative}")
            if not source.is_file():
                raise RuntimeError(f"missing shared source: {relative}")
            payload[str(source)] = f"{target}/{relative}"
        # A beta-only installation has no stable distribution metadata. Record
        # the same template tag or abbreviated Git ID as the stable wheel, and
        # carry that exact value through a later isolated build from the sdist.
        stamp = shared / "_template-revision"
        if not (root / "_shared").is_dir():
            tag = subprocess.run(
                ["git", "describe", "--tags", "--exact-match", "--match", "v[0-9]*", "HEAD"],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip()
            revision = (
                tag
                if re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)
                else subprocess.check_output(
                    ["git", "rev-parse", "--short=7", "HEAD"], cwd=root, text=True
                ).strip()
            )
            self._temporary = tempfile.TemporaryDirectory()
            stamp = Path(self._temporary.name) / "_template-revision"
            stamp.write_text(revision + "\n")
        if (
            stamp.is_symlink()
            or not stamp.is_file()
            or not re.fullmatch(
                r"(?:[0-9a-f]{7,40}|v[0-9]+\.[0-9]+\.[0-9]+)", stamp.read_text().strip()
            )
        ):
            raise RuntimeError("invalid packaged template revision")
        payload[str(stamp)] = f"{target}/_template-revision"
        build_data.setdefault("force_include", {}).update(payload)

    def finalize(self, version, build_data, artifact_path):
        if hasattr(self, "_temporary"):
            self._temporary.cleanup()
