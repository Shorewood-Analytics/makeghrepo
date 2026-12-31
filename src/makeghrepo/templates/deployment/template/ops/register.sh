#!/bin/sh
# Explicit administrator operation on the private companion, never run during bootstrap.
set -eu
set +x
unset GH_DEBUG DEBUG
test -t 0 || { echo 'Run interactively to enter the dedicated App credentials.' >&2; exit 1; }
cd "$(dirname "$0")/.."
source_id=$(python3 -c 'import json;print(json.load(open(".makeghrepo/binding.json"))["source_id"])')
companion=$(python3 -c 'import json;print(json.load(open(".makeghrepo/binding.json"))["repository_id"])')
test "$source_id" != "$companion"
case "$source_id:$companion" in *[!0-9:]*) echo "Invalid repository identity" >&2; exit 1 ;; esac
source_repo=$(gh api --hostname github.com "repositories/$source_id" --jq 'select(.visibility == "public") | .full_name')
test -n "$source_repo"
private_repo=$(gh api --hostname github.com "repositories/$companion" --jq 'select(.visibility == "private") | .full_name')
test "$private_repo" = "$source_repo-private"
test "$(gh api --hostname github.com "repos/$private_repo/actions/permissions" --jq .enabled)" = false
actor=$(gh api --hostname github.com user --jq .id)
test "$(gh api --hostname github.com "repos/$source_repo/environments/workflow-control" --jq '[.protection_rules[] | select(.type == "required_reviewers") | .reviewers[] | select(.type == "User") | .reviewer.id] | if length == 1 then .[0] else 0 end')" = "$actor"
test "$(gh api --hostname github.com "repos/$source_repo/environments/workflow-control/deployment-branch-policies" --jq '[.branch_policies[] | [.name,.type]] == [["main","branch"]]')" = true
printf '%s' "$companion" | gh secret set MGH_COMPANION_ID --repo "github.com/$source_repo" --env workflow-control
for field in MGH_APP_ID MGH_APP_INSTALLATION MGH_APP_KEY; do
  gh secret set "$field" --repo "github.com/$source_repo" --env workflow-control
done
echo 'Registered the selected environment secrets. No service has been deployed.'
