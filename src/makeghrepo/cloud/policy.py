"""Additive policy for a launch-owned repository. Never patch existing rules."""

from __future__ import annotations

from collections.abc import Callable

from makeghrepo.github import review_ruleset_body, ruleset_body

from . import api

QUEUE = {
    "type": "merge_queue",
    "parameters": {
        "check_response_timeout_minutes": 60,
        "grouping_strategy": "ALLGREEN",
        "max_entries_to_build": 1,
        "max_entries_to_merge": 1,
        "merge_method": "SQUASH",
        "min_entries_to_merge": 1,
        "min_entries_to_merge_wait_minutes": 1,
    },
}


def _covers(actual, required) -> bool:
    if isinstance(required, dict):
        return isinstance(actual, dict) and all(
            key in actual and _covers(actual[key], value) for key, value in required.items()
        )
    if isinstance(required, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(required)
            and all(any(_covers(item, value) for item in actual) for value in required)
        )
    return type(actual) is type(required) and actual == required


def public_security(repo: str, log: Callable) -> None:
    """Preserve the public security defaults without activating any private feature."""
    for name in (
        "vulnerability-alerts",
        "automated-security-fixes",
        "private-vulnerability-reporting",
    ):
        path = f"repos/{repo}/{name}"
        try:
            result = api.request(path)
        except api.APIError as error:
            if error.status != 404:
                raise
            result = {"enabled": False}
        # Alerts return 204 when active. The other endpoints return a JSON status.
        if result is not None and result.get("enabled") is not True:
            api.request(path, "PUT")
            result = api.request(path)
        api.require(
            (result is None and name == "vulnerability-alerts")
            or (result and result.get("enabled") is True and not result.get("paused")),
            f"Could not verify {name}. Check repository security settings.",
        )
    log("Verified Dependabot alerts, security updates and private vulnerability reporting")


def protect(repo: str, *, organization: bool, president: int | None, log: Callable) -> None:
    history = ruleset_body()
    gate = review_ruleset_body(president)
    if organization:
        gate["rules"][1]["parameters"]["strict_required_status_checks_policy"] = False
        gate["rules"].append(QUEUE)
    else:
        log("Personal repository · GitHub has no merge queue here. Require strict CI.")
    root = f"repos/{repo}/rulesets"
    for body in (history, gate):
        existing = api.request(f"{root}?includes_parents=false&per_page=100")
        api.require(len(existing) < 100, "Review the existing rulesets before continuing")
        matches = [r for r in existing if r["name"] == body["name"]]
        api.require(len(matches) <= 1, "Duplicate rulesets. Review them before continuing.")
        rule = matches[0] if matches else api.request(root, "POST", body)
        saved = api.request(f"{root}/{api.number(rule['id'])}")
        api.require(
            _covers(saved, body),
            f"Existing or effective {body['name']} differs. Left intact for review.",
        )
    log(f"Branch protection verified  https://github.com/{repo}/settings/rules")


def agent(repo: str, login: str, human_id: int) -> int:
    access = api.request(f"repos/{repo}/collaborators/{login}/permission")
    user = access["user"]
    actor = api.number(user["id"])
    api.require(
        actor != human_id
        and user["login"].lower() == login.lower()
        and access["permission"] == "write",
        "The dedicated agent must already have non-admin write access",
    )
    return actor


def environment(repo: str, reviewer: int, state, log: Callable) -> None:
    """Set up a credential-free, main-only environment in the public source."""
    path = f"repos/{repo}/environments/workflow-control"
    required = {"protected_branches": False, "custom_branch_policies": True}
    info = api.optional(path)
    if info is None:
        api.require(not state.get("environment_id"), "Deployment environment disappeared")
        # GitHub supports PUT only for this operation. Refuse to update any existing policy.
        state.save(creating_environment=True)
        api.request(
            path,
            "PUT",
            {
                "deployment_branch_policy": required,
                "reviewers": [{"type": "User", "id": api.number(reviewer)}],
            },
        )
        info = api.request(path)
    env_id = api.number(info["id"])
    api.require(
        env_id == state.get("environment_id", env_id)
        and info["deployment_branch_policy"] == required,
        "Expected a custom branch policy on workflow-control. Existing settings left intact.",
    )
    reviews = [r for r in info["protection_rules"] if r["type"] == "required_reviewers"]
    api.require(
        len(reviews) == 1
        and _covers(reviews[0]["reviewers"], [{"type": "User", "reviewer": {"id": reviewer}}]),
        "The launch administrator must be the sole workflow-control reviewer",
    )
    state.save(environment_id=env_id)
    policies = path + "/deployment-branch-policies"
    rules = api.request(policies)
    if rules["total_count"] == 0 and state.get("creating_environment"):
        api.request(policies, "POST", {"name": "main", "type": "branch"})
        rules = api.request(policies)
    api.require(
        rules["total_count"] == 1
        and _covers(rules["branch_policies"], [{"name": "main", "type": "branch"}]),
        "Cannot verify main as the only allowed branch for workflow-control. Check access.",
    )
    state.save(creating_environment=False)
    log(f"Verified main-only environment  https://github.com/{repo}/settings/environments")


PROJECTS = """
query Linked($owner:String!, $name:String!) {
  repository(owner:$owner, name:$name) {
    projectsV2(first:100) {
      pageInfo { hasNextPage }
      nodes { id number title closed public views(first:50) { nodes { number layout } } }
    }
  }
}
"""
CREATE_PROJECT = """
mutation Create($owner:ID!, $repo:ID!, $title:String!) {
  createProjectV2(input:{ownerId:$owner,repositoryId:$repo,title:$title}) {
    projectV2 { id number }
  }
}
"""
ADD_ITEM = """
mutation Add($project:ID!, $issue:ID!) {
  addProjectV2ItemById(input:{projectId:$project,contentId:$issue}) { item { id } }
}
"""


def project(repo: dict, log: Callable) -> None:
    """Link one board and one seed issue. Never adopt a same-title owner-wide project."""
    owner = repo["owner"]
    login, name = repo["full_name"].split("/")
    title = "Workflow" if repo["private"] else f"{name} · workflow #{repo['id']}"

    def linked():
        page = api.graphql(PROJECTS, owner=login, name=name)["repository"]["projectsV2"]
        api.require(not page["pageInfo"]["hasNextPage"], "Too many linked Projects to reconcile")
        matches = [p for p in page["nodes"] if p["title"] == title]
        api.require(len(matches) <= 1, "More than one linked Project matches")
        return matches[0] if matches else None

    board = linked()
    if not board:
        created = api.graphql(
            CREATE_PROJECT, owner=owner["node_id"], repo=repo["node_id"], title=title
        )["createProjectV2"]["projectV2"]
        board = linked()
        api.require(board and created["id"] == board["id"], "Could not verify the linked Project")
    api.require(not board["closed"], "The bootstrap Project was closed. Left intact.")
    api.require(
        not repo["private"] or board["public"] is False,
        "A private source needs a private Project. No issue was linked.",
    )
    org = owner["type"] == "Organization"
    scope = f"orgs/{login}" if org else f"users/{api.number(owner['id'])}"
    area = "orgs" if org else "users"
    base = f"https://github.com/{area}/{login}/projects/{api.number(board['number'])}"
    log(f"Project  {base}")
    views = board["views"]["nodes"]
    api.require(len(views) < 50, "Too many project views to reconcile")
    if not any(v["layout"] == "BOARD_LAYOUT" for v in views):
        api.request(
            f"{scope}/projectsV2/{board['number']}/views",
            "POST",
            {"name": "Workflow", "layout": "board"},
        )
        board = linked()
        views = board["views"]["nodes"]
    view = next((v for v in views if v["layout"] == "BOARD_LAYOUT"), None)
    api.require(view, "The Project board could not be verified")
    log(f"Board  {base}/views/{api.number(view['number'])}")
    root = f"repos/{repo['full_name']}/issues"
    marker = f"<!-- makeghrepo:{repo['id']}:first-workflow -->"
    issues = api.request(f"{root}?state=all&per_page=100")
    api.require(len(issues) < 100, "Too many issues to identify the bootstrap issue safely")
    matches = [i for i in issues if "pull_request" not in i and marker in (i["body"] or "")]
    api.require(len(matches) <= 1, "Multiple bootstrap issues found")
    issue = (
        matches[0]
        if matches
        else api.request(
            root,
            "POST",
            {
                "title": "Define the first reusable workflow",
                "body": f"Describe the repeated task, inputs, outputs and schedule. "
                f"Update the library contract, tests and version together.\n\n{marker}",
            },
        )
    )
    log(f"Issue  https://github.com/{repo['full_name']}/issues/{api.number(issue['number'])}")
    # GitHub returns the existing project item for an already-added issue.
    item = api.graphql(ADD_ITEM, project=board["id"], issue=issue["node_id"])
    api.require(item["addProjectV2ItemById"]["item"]["id"], "Could not verify Project item")
