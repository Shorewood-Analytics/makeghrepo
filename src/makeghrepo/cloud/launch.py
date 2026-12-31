"""The bootstrap transaction. Only gh API requests and a small local receipt."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass

from makeghrepo import names

from . import api, bundle, catalog, contract, policy
from .api import number, require, sha
from .state import Receipt, receipt


@dataclass(frozen=True)
class Plan:
    name: str
    owner: str = "Shorewood-Analytics"
    private: bool = False
    license: str = "none"
    president: str | None = None
    agent: str | None = None
    collection: str = catalog.DEFAULT

    def __post_init__(self):
        if any(
            contract.SENSITIVE.search(value)
            for value in (
                self.name,
                self.owner,
                self.collection,
                self.president or "",
                self.agent or "",
            )
        ):
            raise ValueError("Remove sensitive data from repository and identity arguments")
        names.validate_owner(self.owner)
        names.validate_name(self.name)
        if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", self.name):
            raise ValueError(
                "Cloud repository names must start with a letter and use single dashes"
            )
        if len(self.name) > 55:
            raise ValueError(
                "Use at most 55 characters to leave room for the service and companion"
            )
        if self.agent is not None:
            names.validate_owner(self.agent)
            if self.private:
                raise ValueError("Private agent verification is manual")
        if self.president is not None:
            names.validate_owner(self.president)
            if self.private:
                raise ValueError("A president exception needs a public organization ruleset")
        if self.license not in ("none", "MIT"):
            raise ValueError("Invalid license")
        catalog.validate_slug(self.collection)

    @property
    def repo(self):
        return f"{self.owner}/{self.name}"

    @property
    def targets(self):
        return [self.repo] if self.private else [self.repo, f"{self.repo}-private"]

    def describe(self) -> list[str]:
        return [
            f"Target  https://github.com/{self.repo} ({'private' if self.private else 'public'})",
            *(
                [f"Private companion  https://github.com/{self.targets[1]}"]
                if not self.private
                else []
            ),
            f"License  {self.license}",
            *([f"Dedicated agent  {self.agent} (existing access required)"] if self.agent else []),
            "Prepare the shared template in public GitHub Actions using an opaque request ID.",
            "Create new targets or reconcile their receipts. Disable all private Actions.",
            "Publish with a non-forced GitHub API update. Configure issues and a Projects board.",
            (
                "Private policy only. No private builds, checks or public registration."
                if self.private
                else f"Verify public CI and register the library in {self.collection}."
            ),
            *(
                [f"President exception  {self.president} (verification required)"]
                if self.president
                else []
            ),
        ]


def _preflight(plan: Plan):
    user = api.request("user")
    login = names.validate_owner(user["login"])
    owner = api.request(f"users/{plan.owner}")
    require(owner["login"].lower() == plan.owner.lower(), "Owner lookup was redirected")
    org = owner["type"] == "Organization"
    if org:
        member = api.request(f"user/memberships/orgs/{plan.owner}")
        require(member["state"] == "active", "Active organization membership required")
    else:
        require(
            owner["type"] == "User" and number(owner["id"]) == number(user["id"]),
            "Only your own account or an organization can own the repository",
        )
    if plan.president:
        require(
            org and member["role"] == "admin" and plan.president.lower() == login.lower(),
            "Only the authenticated organization owner can request their own exception",
        )
        approved = api.optional(f"orgs/{plan.owner}/actions/variables/MAKEGHREPO_PRESIDENT_ID")
        require(
            approved and approved.get("value") == str(number(user["id"])),
            "The organization must already designate this account in MAKEGHREPO_PRESIDENT_ID",
        )
    if plan.agent:
        require(plan.agent.lower() != login.lower(), "Use a separate account for the agent")
    generator = catalog.generator()
    if not plan.private:
        catalog.collection(plan.collection)
    return user, owner, generator


def _validate(info: dict, target: str, owner: dict, private: bool, saved: dict) -> None:
    require(
        info["full_name"].lower() == target.lower()
        and info["owner"]["id"] == owner["id"]
        and info["private"] is private
        and info["default_branch"] == "main"
        and info["permissions"].get("admin")
        and not info["archived"]
        and not info["fork"],
        f"Target, visibility, main branch or permissions changed for {target}. Refusing changes.",
    )
    if saved.get("id"):
        require(number(info["id"]) == saved["id"], f"Repository identity changed for {target}")
    else:
        require(
            saved.get("creating") and info["description"] == saved["creating"],
            f"{target} already exists without a matching launch receipt. Left intact.",
        )


def _read_targets(plan, owner, state):
    for target in plan.targets:
        saved = state.get(target, {})
        info = api.optional(f"repos/{target}")
        if info:
            _validate(info, target, owner, plan.private or target != plan.repo, saved)
        else:
            require(
                not saved.get("id"), f"Previously created {target} is inaccessible. Inspect it."
            )


def _create(plan: Plan, owner: dict, target: str, state: Receipt, log: Callable):
    private = target != plan.repo or plan.private
    saved = state.setdefault(target, {})
    root = f"repos/{target}"
    info = api.optional(root)
    if not info:
        require(not saved.get("id"), f"Lost access to {target}. No replacement will be created.")
        login, name = target.split("/")
        path = f"orgs/{login}/repos" if owner["type"] == "Organization" else "user/repos"
        saved["creating"] = f"makeghrepo {state['nonce']}"
        state.save()
        created = api.request(
            path,
            "POST",
            {
                "name": name,
                "private": private,
                "auto_init": True,
                "has_issues": True,
                "has_wiki": False,
                "description": saved["creating"],
                "allow_squash_merge": True,
                "allow_merge_commit": True,
                "allow_rebase_merge": True,
            },
        )
        saved["id"] = number(created["id"])
        state.save()
        info = api.request(root)
    _validate(info, target, owner, private, saved)
    saved["id"] = number(info["id"])
    state.save()
    log(f"Verified {'private' if private else 'public'} target  https://github.com/{target}")
    permissions = f"{root}/actions/permissions"
    if private:
        if api.request(permissions)["enabled"]:
            api.request(permissions, "PUT", {"enabled": False})
        require(api.request(permissions)["enabled"] is False, "Private Actions must be disabled")
        log("Private Actions disabled · agent policy only, no paid protections assumed")
    else:
        require(
            api.request(permissions)["enabled"] is True,
            "Public Actions unavailable. Check the repository policy.",
        )
        features = ("secret_scanning", "secret_scanning_push_protection")
        if any(
            info.get("security_and_analysis", {}).get(field, {}).get("status") != "enabled"
            for field in features
        ):
            api.request(
                root,
                "PATCH",
                {"security_and_analysis": {key: {"status": "enabled"} for key in features}},
            )
            status = api.request(root).get("security_and_analysis", {})
            require(
                all(status.get(key, {}).get("status") == "enabled" for key in features),
                "Push protection could not be verified. Publication stopped.",
            )
    return info


def _head(repo: str) -> str:
    return sha(api.request(f"repos/{repo}/git/ref/heads/main")["object"]["sha"])


def _publish(info, target, state, entries, user, log):
    saved = state[target]
    root = f"repos/{target}"
    current = _head(target)
    if not saved.get("base"):
        first = api.request(f"{root}/commits/{current}")
        require(
            not first["parents"]
            and [x["filename"] for x in first["files"]] == ["README.md"]
            and saved["creating"] in first["files"][0].get("patch", ""),
            f"Unexpected initial content in {target}. Human changes left intact.",
        )
        saved["base"] = current
        state.save()
    if not saved.get("commit"):
        require(current == saved["base"], f"Unexpected work on {target}/main. Left intact.")
        tree_id = sha(api.request(f"{root}/git/trees", "POST", {"tree": entries})["sha"])
        login = user["login"]
        identity = {
            "name": login,
            "email": f"{number(user['id'])}+{login}@users.noreply.github.com",
        }
        saved["commit"] = sha(
            api.request(
                f"{root}/git/commits",
                "POST",
                {
                    "tree": tree_id,
                    "parents": [current],
                    "author": identity,
                    "committer": identity,
                    "message": f"Initialize workflow from makeghrepo {state['generator']}",
                },
            )["sha"]
        )
        state.save()
    expected = sha(saved["commit"])
    if current == saved["base"]:
        require(not saved.get("published"), "A published branch was rewound. Inspect it.")
        api.request(f"{root}/git/refs/heads/main", "PATCH", {"sha": expected, "force": False})
    require(_head(target) == expected, f"Unexpected work on {target}/main. Left intact.")
    saved["published"] = True
    state.save()
    if info["description"] == saved["creating"]:
        api.request(root, "PATCH", {"description": "Reusable workflow resources"})
    log(f"Published  https://github.com/{target}/commit/{expected}")
    return expected


def _prepare(state: Receipt, generator: str, log: Callable) -> dict:
    revision = state["generator"]
    run_id = api.dispatch(
        generator,
        "provision.yml",
        revision,
        {"request": state["nonce"]},
        log,
        previous=state.get("provision"),
        timeout=900,
        remember=lambda rid: state.save(provision=rid),
    )
    data = api.artifact(generator, run_id, "template", "tree.json")
    require(
        data["schema_version"] == 1
        and data["generator"] == revision
        and data["request"] == state["nonce"],
        "Template provenance does not match the request",
    )
    return data


def _execute(plan, state, user, owner, generator, log):
    _read_targets(plan, owner, state)
    if state.get("complete"):
        private = plan.targets[-1]
        require(
            api.request(f"repos/{private}/actions/permissions")["enabled"] is False,
            "Private Actions policy changed. Inspect the private repository immediately.",
        )
        log(f"Already provisioned  https://github.com/{plan.repo}")
        return
    if not state.get("generator"):
        state.save(generator=_head(generator))
    data = None
    if any(not state.get(target, {}).get("commit") for target in plan.targets):
        log("2/6  Preparing a checked template on GitHub")
        data = _prepare(state, generator, log)
    log("3/6  Creating repositories and verifying publication policy")
    targets = {target: _create(plan, owner, target, state, log) for target in plan.targets}
    public_id = number(targets[plan.repo]["id"])
    if plan.agent:
        actor = policy.agent(plan.repo, plan.agent, number(user["id"]))
        require(actor == state.get("agent_id", actor), "Agent identity changed")
        state.save(agent_id=actor)
        log("Verified dedicated agent access without granting new privileges")
    for target in reversed(plan.targets):
        info = targets[target]
        entries = (
            bundle.tree(
                data,
                info,
                public_id,
                mit=plan.license == "MIT",
                agent=state.get("agent_id") if target == plan.repo else None,
            )
            if data
            else []
        )
        revision = _publish(info, target, state, entries, user, log)
        if info["private"]:
            mapping = api.content(target, ".makeghrepo/binding.json", revision)
            require(
                mapping
                == {"schema_version": 1, "repository_id": info["id"], "source_id": public_id},
                "Private repository binding mismatch",
            )
            log("Verified private binding and source ID")
    log("4/6  Configuring governance, issues and Projects")
    if not plan.private:
        policy.protect(
            plan.repo,
            organization=owner["type"] == "Organization",
            president=number(user["id"]) if plan.president else None,
            log=log,
        )
        policy.public_security(plan.repo, log)
        policy.environment(plan.repo, number(user["id"]), state, log)
    if not state.get("project"):
        policy.project(targets[plan.repo], log)
        state.save(project=True)
    if not plan.private:
        log("5/6  Checking the exact public revision in Actions")
        api.dispatch(
            plan.repo,
            "ci.yml",
            revision,
            {"request": state["nonce"]},
            log,
            previous=state.get("ci"),
            remember=lambda rid: state.save(ci=rid),
        )
        log("6/6  Registering the verified library subtree")
        catalog.register(plan.collection, targets[plan.repo], revision, state, log)
    else:
        log("No private Actions or writes to a public catalog. Private integration is blocked.")
    state.save(complete=True)
    log(f"Ready  https://github.com/{plan.repo}")


def launch(plan: Plan, log: Callable[[str], None] = print):
    """Drive the same transaction from the installed command or a graphical client."""
    log(f"1/6  Checking GitHub access for https://github.com/{plan.repo}")
    user, owner, generator = _preflight(plan)
    with receipt(plan.repo, {"actor_id": number(user["id"]), **asdict(plan)}) as state:
        log(f"Resume receipt  {state.path}")
        _execute(plan, state, user, owner, generator, log)
