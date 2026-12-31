"""Explicit agent handoff. Only the caller's own checked, unchanged PR is eligible."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def gh(*args):
    result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=90,
                            env={**os.environ, "GH_PROMPT_DISABLED":"1","GH_HOST":"github.com"})
    if result.returncode:
        raise SystemExit("Blocked by GitHub permissions, required reviews, checks or queue. Review the PR.")
    return result.stdout


def api(path):
    return json.loads(gh("api", "--hostname", "github.com", path))


def main():
    number = int(sys.argv[1])
    if number < 1:
        raise SystemExit("Expected a PR number")
    repo = gh("repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner").strip()
    resource = json.loads(Path("library/resource.json").read_text())
    user = api("user")
    actors = json.loads(Path(".makeghrepo/policy.json").read_text())["agent_ids"]
    if user["id"] not in actors:
        raise SystemExit("A dedicated, configured agent identity is required")
    target = api("repos/" + repo)
    if target["private"] or target["id"] != resource["repository_id"]:
        raise SystemExit("Private or mismatched repository. Stop for manual verification.")
    endpoint = f"repos/{repo}/pulls/{number}"
    url = f"https://github.com/{repo}/pull/{number}"
    print(url, flush=True)
    pr = api(endpoint)
    head = pr["head"]["sha"]
    if pr["merged"]:
        return
    if (pr["draft"] or pr["state"] != "open" or pr["base"]["ref"] != "main"
            or pr["user"]["id"] != user["id"] or pr["head"]["repo"]["id"] != target["id"]
            or not pr["head"]["ref"].startswith("agent/") or pr["commits"] > 100):
        raise SystemExit("Only your own ready agent/ PR against main may enter the queue")
    commits = api(endpoint + "/commits?per_page=100")
    if len(commits) != pr["commits"] or not commits or any(
            (c["author"] or {}).get("id") != user["id"] for c in commits):
        raise SystemExit("Mixed or unknown authorship. Leave human changes intact.")
    gh("pr", "checks", str(number), "--repo", repo, "--required")
    checks = api(f"repos/{repo}/commits/{head}/check-runs?check_name=ci&per_page=100")
    trusted = [c for c in checks["check_runs"] if c["app"]["id"] == 15368 and c["name"] == "ci"]
    if not trusted or max(trusted, key=lambda c: c["id"])["conclusion"] != "success":
        raise SystemExit("No verified Actions ci success on this head")
    permission = api(f"repos/{repo}/collaborators/{user['login']}/permission")
    if permission["permission"] != "write" or permission["user"]["id"] != user["id"]:
        raise SystemExit("Agent permissions changed. Require non-admin write access.")
    method = [] if target["owner"]["type"] == "Organization" else ["--squash"]
    gh("pr", "merge", str(number), "--repo", repo, "--match-head-commit", head, *method)
    for _ in range(90):
        current = api(endpoint)
        if current["merged"] and current["head"]["sha"] == head:
            print("Verified merged", url)
            return
        if current["head"]["sha"] != head or current["state"] != "open":
            break
        time.sleep(20)
    raise SystemExit("Merge not verified. Report the queue, review or check blocker and PR URL.")


if __name__ == "__main__":
    main()
