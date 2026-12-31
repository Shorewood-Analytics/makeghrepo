"""Trusted public catalog workflow. Import only the library, never run any daughter code."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from . import api, contract
from .api import number, require, sha
from .catalog import BRANCH, validate_slug


def git(directory: Path, *args: str, push=False) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    if push:
        env["GH_TOKEN"] = os.environ["GH_TOKEN"]
    command = [
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "protocol.ext.allow=never",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "user.name=Workflow catalog",
        "-c",
        "user.email=41898282+github-actions[bot]@users.noreply.github.com",
    ]
    if push:
        command.extend(
            ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"]
        )
    result = subprocess.run(
        [*command, *args], cwd=directory, env=env, capture_output=True, text=True, timeout=180
    )
    require(
        result.returncode == 0, f"Git {args[0]} failed. Inspect branch protection or conflicts."
    )
    return result.stdout.strip()


def inspect_library(source: Path, revision: str, repo_id: int, name: str) -> dict:
    listing = git(source, "ls-tree", "-rlz", revision, "--", "library")
    files = listing.strip("\0").split("\0")
    require(0 < len(files) <= 256, "Unexpected library size")
    total = 0
    for row in files:
        header, _, path = row.partition("\t")
        mode, kind, _, size = header.split()
        require(
            mode == "100644"
            and kind == "blob"
            and re.fullmatch(
                r"library/(?:Cargo\.toml|resource\.json|README\.md|src/(?:[\w-]+/)*[\w-]+\.rs|"
                r"migrations/[\w-]+\.sql|include/[\w-]+\.h)",
                path,
                re.ASCII,
            ),
            "Only regular source and interface files belong in the library",
        )
        total += int(size)
        require(total <= 1_000_000, "Library exceeds catalog import limit")
        content = git(source, "show", f"{revision}:{path}")
        require(
            not contract.SENSITIVE.search(content) and "\x00" not in content,
            "Sensitive or binary data in the library",
        )
    descriptor = json.loads(git(source, "show", f"{revision}:library/resource.json"))
    contract.validate(descriptor, repo_id, name)
    return descriptor


def integrate(root: Path, source: Path, slug: str, repo_id: int, revision: str) -> bool:
    """Add or refresh a squash subtree. Its split commit and original SHA are distinct."""
    validate_slug(slug)
    sha(revision)
    key = str(number(repo_id))
    path = root / "catalog.json"
    data = json.loads(path.read_text())
    require(data["schema_version"] == 1, "Unsupported catalog schema")
    old = data["resources"].get(key)
    prefix = f"libraries/{key}"
    descriptor = inspect_library(source, revision, repo_id, slug.split("/")[1])
    if old:
        require(old["repository"] == slug and old["path"] == prefix, "Repository identity changed")
        require(
            git(root, "rev-parse", f"HEAD:{prefix}")
            == git(source, "rev-parse", f"{sha(old['revision'])}:library"),
            "Local subtree edits detected. Resolve them before refreshing.",
        )
        git(source, "merge-base", "--is-ancestor", old["revision"], revision)
        if old["revision"] == revision:
            return False
    else:
        require(not (root / prefix).exists(), "Unmanaged library at target path")
    # git-subtree checks that the prefix exists on disk, even with an explicit revision.
    # Give it an empty directory. The split itself reads the Git objects, never a checkout.
    placeholder = source / "library"
    placeholder.mkdir()
    try:
        split = sha(git(source, "subtree", "split", "--prefix=library", revision))
    finally:
        placeholder.rmdir()
    if not old or split != old["split"]:
        if old:
            # A squash *pull* copies commit subjects into its public provenance
            # message, even if a later commit removed sensitive source text.
            prior = sha(old["split"])
            git(source, "merge-base", "--is-ancestor", prior, split)
            subjects = git(source, "log", "--format=%s", f"{prior}..{split}")
            require(
                not contract.SENSITIVE.search(subjects),
                "Sensitive commit metadata in library history. Registration stopped.",
            )
        git(source, "update-ref", "refs/heads/export", split)
        git(
            root,
            "subtree",
            "pull" if old else "add",
            f"--prefix={prefix}",
            "--squash",
            str(source),
            "export",
        )
    require(
        git(root, "rev-parse", f"HEAD:{prefix}") == git(source, "rev-parse", f"{revision}:library"),
        "Imported tree differs from the verified source",
    )
    data["resources"][key] = {
        **descriptor,
        "path": prefix,
        "repository": slug,
        "revision": revision,
        "split": split,
    }
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    git(root, "add", "catalog.json")
    git(root, "commit", "-m", f"Index {slug} at {revision}")
    return True


def verified(repo_id: int, revision: str) -> str:
    info = api.request(f"repositories/{repo_id}")
    require(
        info["id"] == repo_id
        and info["visibility"] == "public"
        and not info["archived"]
        and not info["fork"],
        "Expected a public source repository",
    )
    slug = validate_slug(info["full_name"])
    base = f"repos/{slug}"
    require(
        api.request(f"{base}/git/ref/heads/main")["object"]["sha"] == revision,
        "Stale registration. Refresh the latest checked main revision.",
    )
    checks = api.request(f"{base}/commits/{revision}/check-runs?check_name=ci&per_page=100")
    trusted = [c for c in checks["check_runs"] if c["app"]["id"] == 15368 and c["name"] == "ci"]
    require(
        trusted and max(trusted, key=lambda c: c["id"])["conclusion"] == "success",
        "Missing successful GitHub Actions ci check for this exact revision",
    )
    return slug


def main():
    revision = sha(os.environ["REVISION"])
    repo_id = number(int(os.environ["REPOSITORY_ID"]))
    slug = verified(repo_id, revision)
    collection = validate_slug(os.environ["GITHUB_REPOSITORY"])
    require(api.request(f"repos/{collection}")["visibility"] == "public", "Public collection only")
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "source"
        root = Path(directory) / "collection"
        for path in (source, root):
            path.mkdir()
            git(path, "init", "-b", BRANCH)
        git(
            source,
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            f"https://github.com/{slug}.git",
            revision,
        )
        git(source, "update-ref", "HEAD", revision)
        git(root, "remote", "add", "origin", f"https://github.com/{collection}.git")
        if git(root, "ls-remote", "--heads", "origin", f"refs/heads/{BRANCH}"):
            git(root, "fetch", "--no-tags", "origin", BRANCH)
            git(root, "checkout", "-B", BRANCH, "FETCH_HEAD")
        else:
            (root / "catalog.json").write_text('{"schema_version":1,"resources":{}}\n')
            git(root, "add", "catalog.json")
            git(root, "commit", "-m", "Initialize the versioned workflow collection")
        if integrate(root, source, slug, repo_id, revision):
            require(verified(repo_id, revision) == slug, "Source changed before publication")
            git(root, "push", "origin", f"HEAD:refs/heads/{BRANCH}", push=True)
        print(f"Verified {slug} at {revision}")


if __name__ == "__main__":
    main()
