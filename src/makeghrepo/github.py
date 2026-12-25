"""Repository operations through the host's existing GitHub CLI interface.

Every step is idempotent, so ``makeghrepo NAME`` can be re-run
after a partial failure.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from makeghrepo.config import DEFAULT_MERGE_METHODS
from makeghrepo.config import MERGE_METHODS as MERGE_METHODS_ALL

RULESET_NAME = "protect-main"
REVIEW_RULESET_NAME = "require-pr-and-ci"
REQUIRED_CHECK = "ci"  # must match the job name in templates/*/.github/workflows/ci.yml
GITHUB_ACTIONS_APP_ID = 15368  # only GitHub Actions may satisfy the required check
LABELS = {"epic": "3E4B9E", "task": "C5DEF5"}
MERGE_METHODS = MERGE_METHODS_ALL  # every GitHub merge method (roadmap #9)


class GhError(RuntimeError):
    pass


def gh(*args: str, body: Any = None) -> str:
    # Deliberately allow only ordinary repository operations used by this module.
    allowed = {
        ("repo", "view"),
        ("repo", "create"),
        ("project", "list"),
        ("project", "create"),
        ("project", "link"),
        ("label", "create"),
    }
    if not args or (args[0] != "api" and tuple(args[:2]) not in allowed):
        raise GhError("Unsupported host operation; aborting")
    cmd = ["gh", *args] + (["--input", "-"] if body is not None else [])
    if body is None:
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    else:
        result = subprocess.run(cmd, input=json.dumps(body), capture_output=True, text=True)
    if result.returncode != 0:
        # Only preserve the expected missing-repository classification. Never
        # relay raw backend diagnostics or suggestions to change the host.
        if tuple(args[:2]) == ("repo", "view") and "Could not resolve to a Repository" in (
            result.stderr or result.stdout
        ):
            raise GhError("Could not resolve to a Repository")
        raise GhError(f"GitHub host operation failed (exit {result.returncode}); aborting")
    return result.stdout


def api(method: str, path: str, body: Any = None) -> Any:
    out = gh("api", "-X", method, path, body=body)
    return json.loads(out) if out.strip() else None


def current_user() -> str:
    return gh("api", "user", "--jq", ".login").strip()


def user_orgs() -> list[str]:
    """Logins of the organizations the authenticated user belongs to (may be empty)."""
    out = gh("api", "--paginate", "user/orgs", "--jq", ".[].login")
    return [line.strip() for line in out.splitlines() if line.strip()]


def owner_type(login: str) -> str:
    """``"User"`` or ``"Organization"`` for an existing login; GhError if there is none."""
    kind = api("GET", f"users/{login}").get("type")
    if kind not in ("User", "Organization"):
        raise GhError(f"{login!r} is neither a GitHub user nor an organization")
    return str(kind)


def repo_exists(full_name: str) -> bool:
    try:
        gh("repo", "view", full_name, "--json", "name")
    except GhError as exc:
        if "Could not resolve to a Repository" in str(exc):
            return False
        raise  # network/auth/rate-limit: don't treat as "name is free"
    return True


def is_private(repo: str) -> bool:
    return bool(api("GET", f"repos/{repo}")["private"])


def create_repo(repo: str, source: Path, description: str, private: bool) -> None:
    """Create an empty repo and add it as ``origin``. The push happens later, in
    configure_all, once push protection is on."""
    gh("repo", "create", repo, "--private" if private else "--public",
       "--description", description, "--source", str(source), "--remote", "origin")  # fmt: skip


def ruleset_body(merge_methods: tuple[str, ...] = DEFAULT_MERGE_METHODS) -> dict[str, Any]:
    """History protections apply to everyone, including the owner.

    Linear history is dropped whenever merge commits are allowed (the default);
    it would otherwise reject every merge-commit PR.
    """
    rules: list[dict[str, Any]] = [{"type": "deletion"}, {"type": "non_fast_forward"}]
    if "merge" not in merge_methods:
        rules.append({"type": "required_linear_history"})
    return {
        "name": RULESET_NAME,
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": rules,
    }


def review_ruleset_body(
    owner_id: int | None,
    merge_methods: tuple[str, ...] = DEFAULT_MERGE_METHODS,
    *,
    no_ci: bool = False,
    no_pr: bool = False,
) -> dict[str, Any]:
    """PR plus passing ``ci`` for everyone except a personal repository's owner.

    The PR may merge only by ``merge_methods`` (all three by default).

    ``owner_id`` is the verified numeric ID of a personal owner, or ``None`` for an
    organization repository, where nobody bypasses the gate. The personal exception
    exists because one account cannot separate the human from their agents;
    an organization can (member accounts, a GitHub App), so it needs no exception.
    """
    bypass: list[dict[str, Any]] = (
        []
        if owner_id is None
        else [{"actor_type": "User", "actor_id": owner_id, "bypass_mode": "always"}]
    )
    body = {
        **ruleset_body(merge_methods),
        "name": REVIEW_RULESET_NAME,
        "bypass_actors": bypass,
        "rules": [
            {
                "type": "pull_request",
                "parameters": {
                    "required_approving_review_count": 0,
                    "dismiss_stale_reviews_on_push": True,
                    "require_code_owner_review": False,
                    "require_last_push_approval": False,
                    "required_review_thread_resolution": True,
                    "allowed_merge_methods": list(merge_methods),
                },
            },
            {
                "type": "required_status_checks",
                "parameters": {
                    # Retain the strict live gate on configure reruns (#126).
                    "strict_required_status_checks_policy": True,
                    "do_not_enforce_on_create": False,
                    "required_status_checks": [
                        {"context": REQUIRED_CHECK, "integration_id": GITHUB_ACTIONS_APP_ID}
                    ],
                },
            },
        ],
    }

    body["rules"] = [
        rule
        for rule in body["rules"]
        if not (no_pr and rule["type"] == "pull_request")
        and not (no_ci and rule["type"] == "required_status_checks")
    ]
    return body


def configure_ruleset(
    repo: str,
    merge_methods: tuple[str, ...] = DEFAULT_MERGE_METHODS,
    *,
    no_ci: bool = False,
    no_pr: bool = False,
    validate_only: bool = False,
) -> None:
    """Plan and optionally install creation rules without weakening live policy.

    validate_only runs the same discovery and validation, but performs no writes.
    Opt-out bootstrap uses it before settings/publishing, then repeats validation
    when installing rules to avoid trusting a stale first read. It is a preflight,
    not a transaction: concurrent administrators can still change policy between
    API requests. Never delete an omitted rule or migrate its owner-bypass scope.
    """
    # Use GitHub's repository owner, never the caller or commit author identity.
    owner = api("GET", f"repos/{repo}")["owner"]
    owner_id = owner.get("id")
    login_matches = owner.get("login", "").lower() == repo.split("/")[0].lower()
    if owner.get("type") == "Organization" and login_matches:
        owner_id = None  # organization repository: the PR/CI gate has no bypass actor
    elif (
        owner.get("type") != "User"
        or not isinstance(owner_id, int)
        or isinstance(owner_id, bool)
        or not 0 < owner_id < 2**64
        or not login_matches
    ):
        raise GhError("owner push bypass requires a personal repository with a verified owner ID")

    bodies = [
        ruleset_body(merge_methods),
        review_ruleset_body(owner_id, merge_methods, no_ci=no_ci, no_pr=no_pr),
    ]
    existing = []
    page = 1
    while True:
        batch = api("GET", f"repos/{repo}/rulesets?includes_parents=false&per_page=100&page={page}")
        existing.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    ids: dict[str, int] = {}
    saved_rules: dict[str, dict[str, Any]] = {}
    # Read and validate both full bodies before writing anything. Lists omit
    # rules/bypasses. Refuse custom scopes and conflicting gate policies rather
    # than silently granting a wider bypass or dropping an existing requirement.
    for body in bodies:
        name = body["name"]
        matches = [r for r in existing if r.get("name") == name]
        if len(matches) > 1:
            raise GhError(f"duplicate ruleset {name!r}; reconcile it manually before configuring")
        rules: dict[str, Any] = {}
        if matches:
            ids[name] = matches[0]["id"]
            saved = api("GET", f"repos/{repo}/rulesets/{ids[name]}")
            if any(saved.get(k) != body[k] for k in ("target", "enforcement", "conditions")) or (
                saved.get("bypass_actors") not in ([], body["bypass_actors"])
            ):
                raise GhError(f"customized ruleset {name!r}; review its scope/bypasses manually")
            # A gate with no bypass may be an owner's stricter post-creation
            # choice. Default legacy migration still follows its existing policy,
            # but opt-outs must never introduce a bypass into such a live gate.
            if (
                (no_ci or no_pr)
                and name == REVIEW_RULESET_NAME
                and saved["bypass_actors"] != body["bypass_actors"]
            ):
                raise GhError("creation opt-outs cannot add an owner bypass to an existing gate")
            for rule in saved["rules"]:
                if rule["type"] in rules:
                    raise GhError(f"duplicate rule in {name!r}; reconcile it manually")
                rules[rule["type"]] = rule
        saved_rules[name] = rules

    history, review = bodies
    legacy = saved_rules[RULESET_NAME]
    gates = saved_rules[REVIEW_RULESET_NAME]
    gate_types = {rule["type"] for rule in review["rules"]}
    # An opt-out affects *new* rules only. A same-named live gate or a legacy
    # history gate may have been tightened by its owner after project creation.
    # Refuse even an otherwise "idempotent" retry if it would omit such a rule.
    omitted = {"pull_request", "required_status_checks"} - gate_types
    if omitted & (legacy.keys() | gates.keys()):
        raise GhError(
            "creation opt-outs would weaken existing rules; refusing to change live policy"
        )
    # Moving a remaining rule out of protect-main would also introduce an owner
    # bypass it did not previously have. Opt-outs are not migration authority.
    if (no_ci or no_pr) and gate_types & legacy.keys():
        raise GhError("creation opt-outs cannot migrate existing history gates; review live policy")
    if gates.keys() - gate_types:
        raise GhError(f"customized rules in {REVIEW_RULESET_NAME!r}; cannot grant owner bypass")
    for index, default in enumerate(review["rules"]):
        kind = default["type"]
        if kind in legacy and kind in gates and legacy[kind] != gates[kind]:
            raise GhError(f"conflicting {kind} rules; reconcile them manually before configuring")
        # Preserve extra checks/review parameters, including fields GitHub adds.
        review["rules"][index] = gates.get(kind, legacy.get(kind, default))
    history["rules"] = list(
        (
            {r["type"]: r for r in history["rules"]}
            | {kind: rule for kind, rule in legacy.items() if kind not in gate_types}
        ).values()
    )

    # Install the replacement gate before removing the legacy gate. If either
    # request fails, an existing protected repo retains its PR/CI requirements.
    if validate_only:
        return
    for body in (review, history):
        if not body["rules"]:
            # Both flags selected: keep history protection, create no empty gate,
            # and never DELETE a saved ruleset (custom policy belongs to its owner).
            continue
        match = ids.get(body["name"])
        if match:
            api("PUT", f"repos/{repo}/rulesets/{match}", body)
        else:
            api("POST", f"repos/{repo}/rulesets", body)


FIND_PROJECT_QUERY = """
query($owner: String!, $title: String!) {
  %s(login: $owner) {
    projectsV2(first: 100, query: $title) {
      nodes { number title }
    }
  }
}
"""


def _find_project_by_title(owner: str, title: str, *, org: bool = False) -> int:
    """GraphQL text search: cheap, but a substring match, and capped at one page.

    If the page comes back full (100) with no exact title match, an existing
    project could be sitting on a second page — fall back to the old full
    scan rather than risk creating a duplicate board.
    """
    kind = "organization" if org else "user"  # GraphQL has no owner-agnostic lookup
    query = FIND_PROJECT_QUERY % kind
    listing = gh("api", "graphql", "-f", f"query={query}", "-f", f"owner={owner}",
                 "-f", f"title={title}")  # fmt: skip
    nodes = json.loads(listing)["data"][kind]["projectsV2"]["nodes"]
    number = next((p["number"] for p in nodes if p["title"] == title), 0)
    if number or len(nodes) < 100:
        return number
    full = gh("project", "list", "--owner", owner, "--closed", "--limit", "1000",
              "--format", "json")  # fmt: skip
    return next((p["number"] for p in json.loads(full)["projects"] if p["title"] == title), 0)


def configure_project(repo: str, *, org: bool = False) -> None:
    """Link the repo to a same-named project, creating one if it doesn't exist."""
    owner, title = repo.split("/")
    number = _find_project_by_title(owner, title, org=org)
    if not number:
        created = gh("project", "create", "--owner", owner, "--title", title, "--format", "json")
        number = json.loads(created)["number"]
    gh("project", "link", str(number), "--owner", owner, "--repo", repo)


def disable_actions(repo: str) -> None:
    """Turn off GitHub Actions entirely for this repo.

    Private repos here have no Actions minutes to spare, and `ci.yml`/
    `release.yml`/Dependabot-triggered runs would otherwise fire on the very
    first push regardless of branch protection (which Free doesn't offer on
    private repos anyway) — so this has to happen before that push, not after.
    """
    api("PUT", f"repos/{repo}/actions/permissions", {"enabled": False})


def settings_body(
    private: bool,
    new_repo: bool = True,
    merge_methods: tuple[str, ...] = DEFAULT_MERGE_METHODS,
) -> dict[str, Any]:
    """Settings for the repo. A new repo enables ``merge_methods`` (every method by default).

    A rerun on a repo that already existed sends no merge-method flags, so a live
    repo set up squash-only is never silently widened (roadmap #9). The caller passes
    ``new_repo=True`` on a resume only when the resume marker recorded the methods
    chosen at creation, so an interrupted first run still converges on that choice.
    """
    body: dict[str, Any] = {
        "has_wiki": False,
        # Requested either way, but confirmed live (GET after PATCH) that this
        # silently stays false on a Free-plan private repo — there's no
        # ruleset/required-check there for auto-merge to wait on, so GitHub
        # appears to just drop it rather than error. Not worth branching on:
        # it's harmless to keep requesting, and it does apply on public repos.
        "allow_auto_merge": True,
        "allow_update_branch": True,
        "delete_branch_on_merge": True,
    }
    if "squash" in merge_methods:
        body["squash_merge_commit_title"] = "PR_TITLE"
        body["squash_merge_commit_message"] = "PR_BODY"
    if new_repo:
        # Every method is set explicitly, so the repo converges on the chosen set.
        body |= {
            "allow_squash_merge": "squash" in merge_methods,
            "allow_merge_commit": "merge" in merge_methods,
            "allow_rebase_merge": "rebase" in merge_methods,
        }
    if not private:  # free on public repos; private needs Advanced Security
        body["security_and_analysis"] = {
            "secret_scanning": {"status": "enabled"},
            "secret_scanning_push_protection": {"status": "enabled"},
        }
    return body


def configure_all(
    repo: str,
    *,
    private: bool,
    project: bool = True,
    no_ci: bool = False,
    no_pr: bool = False,
    push: Callable[[], object] | None = None,
    log: Callable[[str], None] = print,
    org: bool = False,
    new_repo: bool = True,
    merge_methods: tuple[str, ...] = DEFAULT_MERGE_METHODS,
) -> list[str]:
    """Apply every setting; return the names of failed steps (the rest still run).

    ``org`` says the owner is an organization: the project board lookup differs,
    and ``configure_ruleset`` installs the PR/CI gate without a bypass actor.

    Repo settings settle before the push. Independent steps then run concurrently;
    the ruleset starts as soon as the push succeeds, without waiting for Project
    board lookup or other unrelated steps to finish.

    Publishing is gated on the relevant protection step: public repo settings
    enable secret-scanning push protection; private repos must have Actions
    disabled. If that prerequisite fails, independent settings still run, but
    the push and the ruleset for that unpushed main are skipped. A settings-only
    retry (push=None) can still repair protection on an existing main.
    """
    failed: list[str] = []
    if private and (no_ci or no_pr):
        raise GhError("--no-ci and --no-pr only apply to public repositories")
    if no_ci or no_pr:
        # Opt-out resumes can encounter stricter owner-added rules. Validate them
        # before settings, publishing or independent mutations, not only in the
        # later fanout. A refused policy returns a normal failed-step result so the
        # CLI reports a recoverable bootstrap failure with the local project intact.
        # Without flags, preserve the established sequencing and concurrency.
        try:
            configure_ruleset(repo, merge_methods, no_ci=no_ci, no_pr=no_pr, validate_only=True)
        except GhError as exc:
            log(f"  ✗ creation policy: {exc}")
            return ["creation policy"]

    def run(fn: Callable[[], object]) -> Exception | None:
        try:
            fn()
        except Exception as exc:  # report and keep going
            return exc
        return None

    def report(name: str, err: Exception | None) -> None:
        log(f"  ✗ {name}: {err}" if err else f"  ✓ {name}")
        if err:
            failed.append(name)

    if private:
        # GitHub Free: no rulesets, secret scanning or code scanning on private repos,
        # and Actions get disabled below rather than left running with nothing to
        # gate — the local smoke test is the only gate left for these repos.
        log("  - private repo: skipping ruleset, secret scanning, vuln reporting (need paid plan)")

    settings_err = run(
        lambda: api("PATCH", f"repos/{repo}", settings_body(private, new_repo, merge_methods))
    )
    report("repo settings", settings_err)
    actions_disabled = True  # only meaningful, and only checked below, when private
    if private:
        actions_err = run(lambda: disable_actions(repo))
        report("disable actions", actions_err)
        actions_disabled = actions_err is None

    fanout: list[tuple[str, Callable[[], object]]] = [
        # One task, alerts before fixes: enabling automated fixes while alerts
        # are still off can 422. They're independent of everything else here,
        # just not of each other.
        ("dependabot alerts + security fixes", lambda: (
            api("PUT", f"repos/{repo}/vulnerability-alerts"),
            api("PUT", f"repos/{repo}/automated-security-fixes"),
        )),
    ]  # fmt: skip
    if not private:
        pvr = f"repos/{repo}/private-vulnerability-reporting"
        fanout.append(("private vulnerability reporting", lambda: api("PUT", pvr)))
    fanout += [
        ("labels: " + ", ".join(LABELS), lambda: [
            gh("label", "create", name, "--repo", repo, "--color", color, "--force")
            for name, color in LABELS.items()
        ]),
        ("mute notifications (watch: ignore)",
         lambda: api("PUT", f"repos/{repo}/subscription", {"subscribed": False, "ignored": True})),
    ]  # fmt: skip
    if project:
        fanout.append(("project board", lambda: configure_project(repo, org=org)))
    push_blocked = bool(push) and (
        not actions_disabled or (not private and settings_err is not None)
    )
    if push and not actions_disabled:
        # Refuse to push rather than risk a run: disabling Actions is the one
        # thing standing between a private repo and burning its own minutes.
        log("  - push main: skipped (couldn't disable Actions; refusing to risk a run)")
        failed.append("push main")
    elif push_blocked:
        log("  - push main: skipped (couldn't enable push protection; refusing to publish)")
        failed.append("push main")
    elif push:
        fanout.append(("push main", push))

    # Submit the push first so a slow Project lookup cannot occupy its slot.
    # Reporting remains in declared order after every in-flight step settles.
    with ThreadPoolExecutor(max_workers=min(4, len(fanout))) as pool:
        futures = {}
        push_index = None
        if push and not push_blocked:
            push_index = next(i for i, (_, fn) in enumerate(fanout) if fn is push)
            futures[push_index] = pool.submit(run, push)
        for i, (_, fn) in enumerate(fanout):
            if i not in futures:
                futures[i] = pool.submit(run, fn)
        push_failed = push_index is not None and futures[push_index].result() is not None
        ruleset_err = (
            run(lambda: configure_ruleset(repo, merge_methods, no_ci=no_ci, no_pr=no_pr))
            if not private and not push_blocked and not push_failed
            else None
        )
        errors = [futures[i].result() for i in range(len(fanout))]
    for (name, _), err in zip(fanout, errors, strict=True):
        report(name, err)

    if not private and not push_blocked and not push_failed:
        report(f"ruleset '{RULESET_NAME}'", ruleset_err)

    return failed
