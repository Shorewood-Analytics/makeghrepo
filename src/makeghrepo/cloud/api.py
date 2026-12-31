"""Narrow gh API transport. No shell, auth changes, token inspection, or raw diagnostics."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import time
import zipfile
from collections.abc import Callable
from typing import Any

VERSION = "2026-03-10"
MAX_SIZE = 4 * 1024 * 1024


class Blocked(RuntimeError):
    """Safe to print to the terminal or a GUI."""


class APIError(Blocked):
    def __init__(self, operation: str, status: int | None = None):
        self.status = status
        detail = {
            401: "GitHub authentication unavailable",
            403: "check repository permissions, organization policy and rate limits",
            404: "missing or inaccessible",
            409: "state conflict, inspect the current revision",
            422: "GitHub rejected the request, check permissions, plan and existing settings",
            429: "rate limited, try again later",
        }.get(status, "response unavailable, the outcome may be uncertain")
        super().__init__(f"{operation} ({f'HTTP {status}' if status else 'gh'}): {detail}")


def require(condition: object, message: str) -> None:
    if not condition:
        raise Blocked(message)


def number(value: Any) -> int:
    require(type(value) is int and value > 0, "Invalid GitHub object ID")
    return value


def sha(value: Any) -> str:
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{40}", value), "Invalid Git revision")
    return value


def request(path: str, method: str = "GET", body: dict | None = None, *, binary=False) -> Any:
    args = [
        "gh",
        "api",
        "--hostname",
        "github.com",
        "-H",
        f"X-GitHub-Api-Version: {VERSION}",
        "-X",
        method,
        path,
    ]
    if body is not None:
        args.extend(["--input", "-"])
    operation = f"{method} {path.split('?')[0]}"
    # gh's debug mode can echo authenticated HTTP exchanges. Never forward those logs.
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_PAGER": "cat"}
    env.pop("GH_DEBUG", None)
    try:
        result = subprocess.run(
            args,
            input=b"" if body is None else json.dumps(body).encode(),
            capture_output=True,
            timeout=90,
            env=env,
        )
    except FileNotFoundError:
        raise Blocked("GitHub CLI (gh) is required on PATH") from None
    except (OSError, subprocess.TimeoutExpired) as _:
        raise APIError(operation) from None
    if result.returncode:
        match = re.search(rb"\(HTTP (\d{3})\)", result.stderr)
        raise APIError(operation, int(match[1]) if match else None)
    if binary:
        return result.stdout
    try:
        return json.loads(result.stdout) if result.stdout.strip() else None
    except ValueError:
        raise APIError(operation) from None


def optional(path: str) -> Any:
    try:
        return request(path)
    except APIError as exc:
        if exc.status != 404:
            raise
        return None


def graphql(query: str, **variables) -> dict:
    result = request("graphql", "POST", {"query": query, "variables": variables})
    require(
        result and not result.get("errors") and result.get("data"),
        "GitHub GraphQL failed. Check Projects and repository permissions.",
    )
    return result["data"]


def content(repo: str, path: str, ref: str) -> dict:
    response = request(f"repos/{repo}/contents/{path}?ref={ref}")
    require(
        response["type"] == "file" and response["encoding"] == "base64",
        f"Expected a regular file at {repo}/{path}",
    )
    return json.loads(base64.b64decode(response["content"]))


def _recover(root: str, workflow: str, revision: str, request_id: str) -> int | None:
    """A dispatch response can be lost after GitHub accepted it. Reuse its exact run."""
    require(re.fullmatch("[0-9a-f]{32}", request_id), "Invalid request ID")
    label = {"provision.yml": "Provision", "catalog.yml": "Register", "ci.yml": "Verify"}[workflow]
    title = f"{label} {request_id}"
    base = f"{root}/workflows/{workflow}/runs?event=workflow_dispatch&head_sha={revision}"
    for page in range(1, 11):
        result = request(f"{base}&per_page=100&page={page}")
        candidates = [
            run
            for run in result["workflow_runs"]
            if run["display_title"] == title and run["head_branch"] == "main"
        ]
        require(len(candidates) <= 1, "Ambiguous dispatch. Inspect the workflow history.")
        if candidates:
            return number(candidates[0]["id"])
        if result["total_count"] <= page * 100:
            return None
    raise Blocked("Run history is too large to reconcile. Inspect the workflow history.")


def dispatch(
    repo: str,
    workflow: str,
    revision: str,
    inputs: dict,
    log: Callable[[str], None],
    *,
    previous: int | None = None,
    remember: Callable[[int], None] | None = None,
    wait: bool = True,
    timeout: int = 3600,
) -> int:
    """Start or follow an exact workflow dispatch, never the repository's latest run."""
    root = f"repos/{repo}/actions"
    sha(revision)
    if previous is None:
        for attempt in range(12):  # The Actions index lags the initial commit.
            meta = optional(f"{root}/workflows/{workflow}")
            if meta is not None:
                require(meta.get("state") == "active", f"{workflow} is disabled")
                break
            if attempt == 11:
                raise Blocked(f"{workflow} is not indexed. Check https://github.com/{repo}/actions")
            time.sleep(5)
        run_id = (
            _recover(root, workflow, revision, inputs["request"]) if "request" in inputs else None
        )
        if run_id is None:
            require(
                request(f"repos/{repo}/git/ref/heads/main")["object"]["sha"] == revision,
                f"{repo}/main changed before dispatch. Inspect the current revision.",
            )
            result = request(
                f"{root}/workflows/{workflow}/dispatches", "POST", {"ref": "main", "inputs": inputs}
            )
            run_id = number(result["workflow_run_id"])
        else:
            log("Recovered the previous dispatch by its request ID")
        if remember:
            remember(run_id)
    else:
        run_id = number(previous)
    url = f"https://github.com/{repo}/actions/runs/{run_id}"
    log(f"{workflow}  {url}")
    if not wait:
        return run_id
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        run = request(f"{root}/runs/{run_id}")
        require(
            run["id"] == run_id
            and run["event"] == "workflow_dispatch"
            and run["path"] == f".github/workflows/{workflow}"
            and run["head_branch"] == "main"
            and run["head_sha"] == revision
            and run["repository"]["full_name"].lower() == repo.lower(),
            f"Run identity or revision changed. Inspect {url}",
        )
        if run["status"] == "completed":
            require(
                run["conclusion"] == "success",
                f"{workflow} did not pass. Inspect and rerun the failed jobs at {url}",
            )
            log(f"{workflow} passed on {revision[:12]}")
            return run_id
        if run["status"] != last:
            last = run["status"]
            log(f"{workflow} {'running' if last == 'in_progress' else 'queued'}")
        time.sleep(10)
    raise Blocked(f"Still waiting for {url}. Check runner capacity and minutes, then resume.")


def artifact(repo: str, run_id: int, name: str, filename: str) -> dict:
    root = f"repos/{repo}/actions"
    index = request(f"{root}/runs/{run_id}/artifacts?name={name}")
    require(
        index["total_count"] == len(index["artifacts"]) == 1,
        f"Missing or ambiguous artifact. Inspect https://github.com/{repo}/actions/runs/{run_id}",
    )
    item = index["artifacts"][0]
    require(
        item["name"] == name and not item["expired"] and 0 < item["size_in_bytes"] <= MAX_SIZE,
        f"Expired or invalid artifact. Inspect https://github.com/{repo}/actions/runs/{run_id}",
    )
    blob = request(f"{root}/artifacts/{number(item['id'])}/zip", binary=True)
    require(
        len(blob) <= MAX_SIZE and item["digest"] == "sha256:" + hashlib.sha256(blob).hexdigest(),
        "GitHub artifact digest mismatch",
    )
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            require(
                archive.namelist() == [filename]
                and not archive.getinfo(filename).flag_bits & 1
                and archive.getinfo(filename).file_size <= MAX_SIZE,
                "Unexpected artifact inventory",
            )
            return json.loads(archive.read(filename))
    except (zipfile.BadZipFile, ValueError, NotImplementedError) as _:
        raise Blocked("Invalid GitHub artifact") from None
