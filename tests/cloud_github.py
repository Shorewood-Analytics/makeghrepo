"""Stateful GitHub API fixture shared by unit and installed-command acceptance tests."""

import base64
import hashlib
import io
import json
import re
import zipfile

GENERATOR = "Shorewood-Analytics/makeghrepo"
SOURCE = "1" * 40
OWNER = {"type": "Organization", "login": "Shorewood-Analytics", "node_id": "O_1", "id": 42}
USER = {"type": "User", "login": "tester", "node_id": "U_9", "id": 9}


def descriptor(repo_id, name):
    return {
        "schema_version": 1,
        "version": "0.1.0",
        "repository_id": repo_id,
        "capabilities": [
            {
                "name": "measure",
                "description": "Count words",
                "inputSchema": {
                    "type": "object",
                    "required": ["text"],
                    "properties": {"text": {"type": "string", "maxLength": 1024}},
                    "additionalProperties": False,
                },
                "outputSchema": {
                    "type": "object",
                    "required": ["characters", "words"],
                    "properties": {
                        "characters": {"type": "integer", "minimum": 0},
                        "words": {"type": "integer", "minimum": 0},
                    },
                    "additionalProperties": False,
                },
                "invocation": {
                    "workflow": "invoke.yml",
                    "inputs": ["operation", "payload", "revision"],
                    "result": "result/result.json",
                    "cli": [name, "measure"],
                    "mcp": {"transport": "stdio", "tool": "measure"},
                    "wasm": "measure",
                    "http": {
                        "method": "POST",
                        "path": "/v1/measure",
                        "contentType": "application/json",
                    },
                },
                "schedule": {
                    "supported": True,
                    "default": "off",
                    "trigger": "caller or public workflow",
                    "utc": "17 6 * * *",
                    "variable": "PUBLIC_DAILY_MEASURE",
                },
            }
        ],
    }


def starter():
    def file(path, content="fixture"):
        return {"path": path, "type": "blob", "mode": "100644", "content": content}

    return {
        "schema_version": 1,
        "generator": SOURCE,
        "runtime_sha256": hashlib.sha256(b"fixture").hexdigest(),
        "cloud": [
            file(".makeghrepo/policy.json", '{"agent_ids":[]}'),
            file("library/resource.json", '{"repository_id":912345678912301}'),
            *[
                file(path)
                for path in [
                    "library/src/lib.rs",
                    "Cargo.lock",
                    "web/runtime-v0.1.0.js",
                    "README.md",
                    "justfile",
                    "install.sh",
                    "LICENSE",
                    ".github/workflows/ci.yml",
                    ".github/workflows/invoke.yml",
                ]
            ],
        ],
        "deployment": [
            file(".gitignore", "*"),
            file(
                ".makeghrepo/binding.json",
                '{"schema_version":1,"repository_id":912345678912301,"source_id":912345678912302}',
            ),
            file("ops/config.json", "SYNTHETIC_PRIVATE_CONFIGURATION"),
        ],
    }


def setup():
    return {
        "events": [],
        "repos": {},
        "runs": {},
        "rules": [],
        "projects": [],
        "issues": [],
        "catalog": {"schema_version": 1, "resources": {}},
        "template": starter(),
        "actions": {},
        "security": [],
        "policies": [],
        "commits": {},
        "heads": {},
        "trees": {},
        "items": [],
    }


def zipped(name, result):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(zipfile.ZipInfo(name), json.dumps(result))
    return stream.getvalue()


class ResponseError(Exception):
    pass


def respond(state, path, method="GET", body=None, *, binary=False):
    state["events"].append([method, path])
    if state.get("fail") == f"{method} {path}":
        raise ResponseError(403)
    generator = {
        "id": 1386536822,
        "full_name": GENERATOR,
        "permissions": {"push": True},
        "visibility": "public",
        "default_branch": "main",
    }
    if path == "user":
        return USER
    if path.startswith("users/") and "/" not in path[6:]:
        login = path[6:]
        return USER if login == "tester" else {**OWNER, "login": login}
    if path.endswith("/actions/variables/MAKEGHREPO_PRESIDENT_ID"):
        return {"value": state.get("president_id", "9")}
    if path.startswith("user/memberships/orgs/"):
        return {"role": state.get("role", "admin"), "state": "active"}
    if path in ("repositories/1386536822", f"repos/{GENERATOR}"):
        return generator
    if path == "graphql":
        variables = body["variables"]
        query = body["query"]
        if "query Linked" in query:
            return {
                "data": {
                    "repository": {
                        "projectsV2": {
                            "nodes": state["projects"],
                            "pageInfo": {"hasNextPage": False},
                        }
                    }
                }
            }
        if "mutation Create" in query:
            project = {
                "number": 7,
                "title": variables["title"],
                "id": "P7",
                "closed": False,
                "public": state.get("public_board", False),
                "views": {"nodes": []},
            }
            state["projects"].append(project)
            return {"data": {"createProjectV2": {"projectV2": project}}}
        if "mutation Add" in query:
            if variables not in state["items"]:
                state["items"].append(variables)
            return {"data": {"addProjectV2ItemById": {"item": {"id": "I1"}}}}
    if path.endswith("/projectsV2/7/views") and method == "POST":
        assert body["layout"] == "board"
        state["projects"][0]["views"]["nodes"].append({"number": 1, "layout": "BOARD_LAYOUT"})
        return {}
    if method == "POST" and (
        path == "user/repos" or (path.startswith("orgs/") and path.endswith("/repos"))
    ):
        owner = USER if path == "user/repos" else {**OWNER, "login": path.split("/")[1]}
        slug = owner["login"] + "/" + body["name"]
        assert slug not in state["repos"]
        rid = 100 + len(state["repos"])
        state["repos"][slug] = {
            **body,
            "id": rid,
            "node_id": "R" + str(rid),
            "full_name": slug,
            "owner": owner,
            "permissions": {"admin": True},
            "default_branch": "main",
            "archived": False,
            "fork": False,
        }
        state["actions"][slug] = True
        state["heads"][slug] = "2" * 40
        if state.get("lose_create"):
            state["lose_create"] = False
            raise ResponseError(502)
        return state["repos"][slug]
    if not path.startswith("repos/"):
        raise AssertionError((method, path))
    _, owner, name, *remaining = path.split("/")
    slug = f"{owner}/{name}"
    rest = "/".join(remaining)
    if not rest:
        if slug not in state["repos"]:
            raise ResponseError(404)
        if method == "PATCH":
            assert body.keys() <= {"description", "security_and_analysis"}
            state["repos"][slug].update(body)
        return state["repos"][slug]
    if rest.startswith("collaborators/"):
        return {
            "user": {"id": 31, "login": rest.split("/")[1]},
            "permission": state.get("permission", "write"),
        }
    if rest in {
        "vulnerability-alerts",
        "automated-security-fixes",
        "private-vulnerability-reporting",
    }:
        assert not state["repos"][slug]["private"]
        if method == "PUT":
            assert rest not in state["security"]
            state["security"].append(rest)
            return None
        if rest not in state["security"]:
            raise ResponseError(404)
        return None if rest == "vulnerability-alerts" else {"enabled": True}
    if rest == "actions/permissions":
        if method == "PUT":
            assert body == {"enabled": False} and state["repos"][slug]["private"]
            state["actions"][slug] = False
        return {"enabled": state["actions"][slug]}
    if rest == "git/ref/heads/main":
        return {"object": {"sha": SOURCE if slug == GENERATOR else state["heads"][slug]}}
    if rest.startswith("commits/"):
        return {
            "parents": [],
            "files": [{"filename": "README.md", "patch": state["repos"][slug]["description"]}],
        }
    if rest == "git/trees":
        assert method == "POST"
        if state["repos"][slug]["private"]:
            assert state["actions"][slug] is False
        state["trees"][slug] = {f["path"]: f["content"] for f in body["tree"]}
        return {"sha": "3" * 40}
    if rest == "git/commits":
        assert body["parents"] == [state["heads"][slug]]
        state["commits"][slug] = "4" * 40
        return {"sha": state["commits"][slug]}
    if rest == "git/refs/heads/main":
        assert body == {"sha": state["commits"][slug], "force": False}
        state["heads"][slug] = body["sha"]
        if state.get("lose_patch"):
            state["lose_patch"] = False
            raise ResponseError(502)
        return {}
    if rest == "environments/workflow-control":
        assert not state["repos"][slug]["private"]
        if method == "PUT":
            assert "environment" not in state
            assert body["reviewers"] == [{"type": "User", "id": USER["id"]}]
            state["environment"] = {
                "id": 23,
                **body,
                "protection_rules": [
                    {
                        "type": "required_reviewers",
                        "reviewers": [{"type": "User", "reviewer": USER}],
                    }
                ],
            }
        if "environment" not in state:
            raise ResponseError(404)
        return state["environment"]
    if rest == "environments/workflow-control/deployment-branch-policies":
        if method == "POST":
            assert body == {"name": "main", "type": "branch"}
            state["policies"].append(body)
        return {"total_count": len(state["policies"]), "branch_policies": state["policies"]}
    if rest.startswith("rulesets?"):
        return state["rules"]
    if rest == "rulesets":
        assert method == "POST"
        rule = {**body, "id": len(state["rules"]) + 1}
        state["rules"].append(rule)
        return rule
    if rest.startswith("rulesets/"):
        assert method == "GET"
        return state["rules"][int(rest.split("/")[1]) - 1]
    if rest.startswith("issues?"):
        return state["issues"]
    if rest == "issues":
        state["issues"].append({**body, "node_id": "issue", "number": 1})
        return state["issues"][-1]
    if rest.startswith("contents/"):
        value = (
            json.dumps(state["catalog"])
            if slug == GENERATOR
            else state["trees"][slug][rest.split("?", 1)[0][9:]]
        )
        return {
            "encoding": "base64",
            "type": "file",
            "content": base64.b64encode(value.encode()).decode(),
        }
    if rest.startswith("actions/workflows/"):
        assert slug == GENERATOR or not state["repos"][slug]["private"]
        if "/runs?" in rest:
            runs = [
                r
                for r in state["runs"].values()
                if r["repository"]["full_name"] == slug
                and r["path"].endswith("/" + rest.split("/")[2])
                and r["head_sha"] in rest
            ]
            return {"total_count": len(runs), "workflow_runs": runs}
        if method == "GET":
            return {"state": "active"}
        assert body["ref"] == "main"
        workflow = rest.split("/")[2]
        inputs = body["inputs"]
        rid = len(state["runs"]) + 1
        head = SOURCE if slug == GENERATOR else state["heads"][slug]
        state["runs"][str(rid)] = {
            "id": rid,
            "event": "workflow_dispatch",
            "display_title": {
                "provision.yml": "Provision",
                "catalog.yml": "Register",
                "ci.yml": "Verify",
                "invoke.yml": "Invoke",
            }[workflow]
            + " "
            + inputs.get("request", ""),
            "path": ".github/workflows/" + workflow,
            "status": "completed",
            "conclusion": "success",
            "head_branch": "main",
            "head_sha": head,
            "repository": {"full_name": slug},
            "inputs": inputs,
        }
        if workflow == "provision.yml":
            assert set(inputs) == {"request"}
            state["template"]["request"] = inputs["request"]
        if workflow == "catalog.yml":
            repo = next(
                r for r in state["repos"].values() if str(r["id"]) == inputs["repository_id"]
            )
            assert not repo["private"] and inputs["revision"] == state["heads"][repo["full_name"]]
            state["catalog"]["resources"][inputs["repository_id"]] = {
                **descriptor(repo["id"], repo["full_name"].split("/")[1]),
                "path": "libraries/" + inputs["repository_id"],
                "repository": repo["full_name"],
                "repository_id": repo["id"],
                "revision": inputs["revision"],
                "split": "5" * 40,
                "version": "0.1.0",
            }
        if workflow == "invoke.yml":
            assert inputs["operation"] == "measure" and inputs["revision"] == head
            assert json.loads(inputs["payload"]) == {"text": "one 二"}
        if state.get("lose_dispatch") == workflow:
            del state["lose_dispatch"]
            raise ResponseError(502)
        return {"workflow_run_id": rid}
    match = re.fullmatch(r"actions/runs/(\d+)", rest)
    if match:
        return state["runs"][match[1]]
    match = re.fullmatch(r"actions/(?:runs/(\d+)/artifacts\?name=\w+|artifacts/(\d+)/zip)", rest)
    if match:
        rid = match[1] or match[2]
        run = state["runs"][rid]
        name = "template" if run["path"].endswith("provision.yml") else "result"
        blob = (
            zipped("tree.json", state["template"])
            if name == "template"
            else zipped("result.json", state.get("result", {"characters": 5, "words": 2}))
        )
        if binary:
            return blob
        return {
            "total_count": 1,
            "artifacts": [
                {
                    "id": int(rid),
                    "name": name,
                    "expired": False,
                    "size_in_bytes": len(blob),
                    "digest": "sha256:" + hashlib.sha256(blob).hexdigest(),
                }
            ],
        }
    raise AssertionError((method, path))


if __name__ == "__main__":
    import os
    import stat
    import sys
    from pathlib import Path

    # The shim implements a subprocess protocol. Never send fixture records to
    # a terminal, test log or file when it is started outside the harness.
    if not stat.S_ISFIFO(os.fstat(sys.stdout.fileno()).st_mode):
        raise SystemExit("The GitHub fixture requires a captured response pipe")
    args = sys.argv[1:]
    assert args[:3] == ["api", "--hostname", "github.com"]
    pos = args.index("-X")
    method, path = args[pos + 1 : pos + 3]
    body = json.load(sys.stdin) if "--input" in args else None
    storage = Path(os.environ["FIXTURE"])
    state = json.loads(storage.read_text())
    try:
        response = respond(state, path, method, body, binary=path.endswith("/zip"))
        if isinstance(response, bytes):
            sys.stdout.buffer.write(response)
        else:
            json.dump(response, sys.stdout)
    except ResponseError as exc:
        print(f"gh: synthetic unprintable-diagnostic (HTTP {exc.args[0]})", file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        storage.write_text(json.dumps(state))
