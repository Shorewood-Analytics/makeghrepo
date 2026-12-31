# Launch a workflow library

`makeghrepo quiet-otter` creates `Shorewood-Analytics/quiet-otter` publicly,
creates a separate private companion, and indexes the checked library. Use
`--owner LOGIN` explicitly to change ownership. The installed Python command,
the just recipe and the optional Tk dialog share one plan and transaction.

## Access

Use an existing GitHub CLI session for github.com. The caller needs enough access
to read organization membership, create the selected repositories, administer
those new repositories, write Git contents and workflow files, manage environments,
read checks and Actions artifacts, create issues and linked Projects and dispatch
the public workflows. The generator and collection require dispatch access.
Project access is separate from repository access. Some permissions are knowable
only when GitHub accepts or rejects a request. A 403 stops the transaction.

Keep identities and permissions separate. The CLI never prints `gh` responses on
error, inspects a token, changes authentication or edits organization settings.
The public generator receives just a random request ID. It cannot create or
administer repositories on your behalf. The authenticated client performs only
the target-specific API writes. Its only persistent launch data is a private
[recovery receipt](recovery.md).

## What happens

1. Verify the authenticated actor, owner, numeric generator ID, public collection
   workflow and both target names. Refuse to adopt an unrecognized repository.
2. Dispatch `provision.yml` on generator main. A public runner renders the shared
   Copier templates and builds the pinned WASM runtime. The client verifies the
   run identity, revision, artifact size, SHA-256, inventory and request ID. The
   returned Git tree is handled as data in memory. Nothing is extracted or executed.
3. Create repositories with unique initial README markers. Disable Actions on
   each private repository before adding any template files. Verify public push
   protection and secret scanning. Bind names and numeric IDs, then publish with
   Git Data API commits and non-forced fast-forwards. Check the private mapping
   before publishing the public source. A different initial tree or head blocks
   progress. GitHub is the only remote destination.
4. Verify the new rulesets, Dependabot alerts and security updates, private
   vulnerability reporting, public environment, linked Project board and starter issue. For private-only sources, use only the available policy, board and issue.
5. Dispatch the public verification workflow and follow the exact run. Step
   failures, skipped required work and changed revisions block registration.
6. Dispatch the collection workflow. Verify its published catalog entry by ID and
   source revision. Repeat the same command to resume after an interruption.

The template records a fixed `0.1.0` version, exact Cargo dependencies and a
lockfile. The public release workflow is an explicit maintainer action on protected
main. It verifies the build matrix and checks each uploaded draft asset against
GitHub's digest before publishing. Never replace an existing tag or asset to get
around a mismatch. Advance versions in the manifests, launchers, resource, docs
and release workflow together. The fixed tag does not imply bit-identical output
from different OS and SDK images.

## What the example implements

The one sample operation, `measure`, accepts `{"text":"one 二"}` and returns
`{"characters":5,"words":2}`. It counts Unicode scalar values and whitespace-delimited
words. Its shared Rust library uses Serde, Rayon and, on request, SQLite. Only
aggregate counts are saved. CLI and line TUI, MCP stdio, Axum/Tokio over a Unix
socket, desktop GPUI and browser WASM all use the same semantics. The GPUI build
is native. The static browser starter has a prebuilt JavaScript/WASM runtime, HTML
form and accessible text output. WebGPU, WebGL2 and 2D canvas are progressive
enhancements. WebKit with an iPhone viewport is a proxy for device coverage.

The shell installer selects Linux x86-64, Linux ARM64 or Apple Silicon and checks
SHA-256 and version before installation. The optional Python entry point uses that
same shell launcher for `uvx` and `uv tool install`. It downloads and verifies a
precompiled executable. No user compiler, PATH-file edit or global interpreter
change is needed. Review the pinned installer before use. The checksum file shares
the release's trust root. For higher assurance verify the reviewed source revision
and an independently approved digest. uv provides dependency isolation only.
Use the opt-in networkless Compose image for constrained filesystem access.

## The collection

A single `catalog.json` on the dedicated `catalog-v1` branch of
`Shorewood-Analytics/makeghrepo` is the default collection. The referenced
`Shorewood-Analytics/main` repository could not be resolved during the audit.
The visible `shorewood-main` and `lib` trees did not define a resource catalog.
The existing `registry.py` remains the language registry. Use `--collection OWNER/NAME`
for a different public parent with the same protected-main `catalog.yml` workflow.
A caller must use the same collection for discovery and refresh.

The trusted public job checks the public repository ID, current main commit and
successful GitHub Actions `ci` check. It reads Git objects without a daughter
checkout. Only approved regular source files under `library/` can enter the
collection. It splits that prefix, runs `git subtree add` or `git subtree pull` with
`--squash` under `libraries/REPOSITORY_ID` and records both the original revision
and split SHA. It checks the tree identity, provenance and remote state again
before a normal push. A repeated revision produces no commit. Local subtree edits,
history rewrites, conflicts and branch protection failures require inspection.
The job does not run imported code, open a PR or modify protected main.

`schema_version: 1` identifies the catalog and resource descriptors.
`resources` is keyed by decimal repository ID. Each entry includes `repository`,
`path`, `version`, `revision`, `split` and `capabilities`. A capability declares its
name, description, object input and output schemas, CLI argv, MCP tool, HTTP method
and relative path, WASM operation, dispatch inputs, artifact name and opt-in schedule.
Version one supports bounded strings, integers and booleans in closed objects.
Consumers use those fields for completion and validation. Never evaluate catalog
text as shell commands or trust endpoints embedded in user data.

* For on-demand public input, use `--invoke OWNER/NAME:measure` with JSON on stdin.
  The CLI verifies the repository and revision, dispatches only `invoke.yml` and
  validates the result artifact. Treat all workflow inputs and outputs as public.
* Shortcuts, Home Assistant and other schedulers can use the declared relative
  HTTP route on a separately configured trusted service. A public daily example
  is disabled until both documented public variables are configured. Scheduling
  private operations in GitHub Actions is prohibited.
* Run the public verification workflow at the new main revision before
  `makeghrepo --refresh OWNER/NAME`. Refresh does not rewrite the source.
* `--binding OWNER/NAME` joins the public catalog ID to the verified private
  mapping using the caller's existing access. Keep that output private.
  A private-only source is intentionally excluded from this public collection.
  There is no private Actions or private-subtree fallback.

## Governance

The public branch rules forbid history rewrites and deletion for everyone.
The PR gate requires resolved threads and the GitHub Actions `ci` check.
Organization sources use merge queues and `merge_group` CI. Personal sources
use strict CI because the queue is unavailable there. Existing custom policies
are preserved. No organization rule, billing option or branch bypass is changed
by installing the tool.

`--agent LOGIN` records an existing, separate non-admin writer in the generated
policy. It grants no access. Agents must use their own `agent/` branches and ready
PRs. The explicit `just finish NUMBER` helper checks identity, authorship, head SHA,
required checks and the final merge. It stops with a blocker on changed heads,
human work, mixed authorship, failed checks or queue delays. No agent may use
an administrator's credentials. Checkpoints are off unless enabled in the
reviewed policy. They are time-limited, staged-only and never push. Hooks and
CI check sensitive content and character and word limits including metadata.

`--president LOGIN` is opt-in. The login must match the authenticated organization
owner and the numeric ID already approved in the organization's
`MAKEGHREPO_PRESIDENT_ID` variable. The launcher never creates that variable.
This exception applies only to the new PR, CI and queue gate. It cannot override
history protection, scanning or other existing policy. A platform refusal is a
blocker. There is no broader fallback.

## Private deployment boundary

Only standard public hosted runners are used. A private repository has no workflow
files and Actions is disabled. On GitHub Free, private policy and manual verification
do not provide server-enforced protected branches, queues or paid environments.
Use existing free infrastructure only. There is no billing change, account creation,
automatic runner installation or public network binding.

The companion stores a numeric binding, a disabled policy, secret references and
administrator setup instructions. The public environment is branch-only on main
and requires review by the launch administrator. After reviewing that exact
workflow, an administrator can explicitly register a dedicated, companion-only
GitHub App with `sh ops/register.sh`. No key is supplied during bootstrap.

The separate manual control job checks protected main, repository identity and
the hosted runner, refuses debug mode and requests a scoped installation token.
It reads only the binding and approved policy in memory. It verifies the release,
digest and existing Tailscale Service using OIDC. An explicit deployment request
can create one private issue. There is no private checkout, artifact, cache,
service launch or PR-triggered job with these credentials. Never approve a run
whose control program or workflow has not been reviewed.

The optional administrator step uses HTTPS Tailscale Serve on a preauthorized
tagged service host with a private Unix-socket backend. It needs an existing
service definition, tailnet grants, host approval and a patched supported client.
The default policy refuses unknown costs. Free owner-only file references are the
default. Existing 1Password users may supply references to their own injector.
No secret values go into Git. A sensitive operation that cannot run with public
logs must remain on existing trusted infrastructure.

## Audit and sources

The starting point was main at `e57cc41` (v0.55.5). Its installed command performed
a local Git bootstrap and local project checks. The earlier restart worktree had
no usable implementation. The closed [template proposal #202](https://github.com/Shorewood-Analytics/makeghrepo/pull/202),
[beta #203](https://github.com/Shorewood-Analytics/makeghrepo/pull/203),
[native work #204](https://github.com/Shorewood-Analytics/makeghrepo/pull/204),
[starter #209](https://github.com/Shorewood-Analytics/makeghrepo/pull/209),
[issue #210](https://github.com/Shorewood-Analytics/makeghrepo/issues/210) and
[Swift repair #211](https://github.com/Shorewood-Analytics/makeghrepo/pull/211)
informed the review. The compatible Swift manifest, CLI and regression checks
are retained in the offline templates. The beta planner remains separate.

Platform references include GitHub's [workflow dispatch API](https://docs.github.com/en/rest/actions/workflows?apiVersion=2026-03-10),
[rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets),
[merge queues](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue),
[environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments),
[Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)
and [App tokens](https://docs.github.com/en/rest/apps/apps). The service model
uses Tailscale's [Serve CLI](https://tailscale.com/docs/reference/tailscale-cli/serve),
[Services](https://tailscale.com/docs/features/tailscale-services),
[security bulletins](https://tailscale.com/security-bulletins) and
[workload identity federation](https://tailscale.com/docs/features/workload-identity-federation).
