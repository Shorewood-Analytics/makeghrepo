"""Bind literal GitHub metadata to the hosted tree, in memory. Never extract or run it."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import PurePosixPath

from .api import number, require

LANGUAGES = ("rust", "swift", "python", "shell", "c", "cpp", "objc", "sqlite", "docker", "api")
NAME = "mgh-template-6da2"
OWNER = "MghOwner6da2"
REPOSITORY = 912345678912301
SOURCE = 912345678912302
PRIVATE = ("ops/", ".makeghrepo/binding.json")
WORKFLOWS = ".github/workflows/"


def tree(
    bundle: dict, repo: dict, source_id: int, *, mit: bool = False, agent: int | None = None
) -> list[dict]:
    repo_id = number(repo["id"])
    owner, name = repo["full_name"].split("/")
    private = repo["private"]
    companion = repo_id != number(source_id)
    require(private or not companion, "Deployment resources require a private target")
    substitutions = {
        NAME: name,
        OWNER: owner,
        str(REPOSITORY): str(repo_id),
        str(SOURCE): str(source_id),
    }
    pattern = re.compile("|".join(substitutions))
    files = []
    seen = set()
    for section in (
        ["deployment"] if companion else ["cloud", "deployment"] if private else ["cloud"]
    ):
        for item in bundle[section]:
            path = item["path"]
            # A standalone private library keeps its own source-oriented ignore rules.
            if section == "deployment" and path == ".gitignore" and not companion:
                continue
            parts = PurePosixPath(path).parts
            require(
                set(item) == {"path", "type", "mode", "content"}
                and item["mode"] in {"100644", "100755"}
                and item["type"] == "blob"
                and re.fullmatch(r"[a-zA-Z0-9._/-]+", path)
                and not path.startswith("/")
                and not {".", "..", ".git"} & {part.lower() for part in parts}
                and str(PurePosixPath(path)) == path
                and path.lower() not in seen,
                "Unsafe or duplicate template entry",
            )
            seen.add(path.lower())
            if section == "deployment":
                require(
                    path == ".gitignore" or path.startswith(PRIVATE), "Unexpected deployment file"
                )
            else:
                require(not path.startswith(PRIVATE), "Private deployment data in source tree")
            if path == "LICENSE" and not mit:
                continue
            if private and path.lower().startswith(WORKFLOWS):
                continue
            if path == "web/runtime-v0.1.0.js":
                text = item["content"]
                require(
                    hashlib.sha256(text.encode()).hexdigest() == bundle.get("runtime_sha256"),
                    "Prebuilt runtime digest mismatch",
                )
            else:
                text = pattern.sub(lambda m: substitutions[m[0]], item["content"])
            if path == ".makeghrepo/policy.json" and agent is not None:
                policy = json.loads(text)
                require(not policy["agent_ids"], "Unexpected default agent")
                policy["agent_ids"] = [number(agent)]
                text = json.dumps(policy, indent=2) + "\n"
            files.append({**item, "content": text})
    paths = {item["path"] for item in files}
    if not companion:
        require(
            {
                "library/resource.json",
                "library/src/lib.rs",
                "Cargo.lock",
                "README.md",
                "justfile",
                "install.sh",
                "web/runtime-v0.1.0.js",
            }
            <= paths,
            "Incomplete library template",
        )
    if private:
        require(".makeghrepo/binding.json" in paths, "Missing private binding")
        require(not companion or ".gitignore" in paths, "Missing companion ignore policy")
    else:
        require(WORKFLOWS + "ci.yml" in paths, "Missing CI workflow")
    return files
