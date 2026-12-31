# makeghrepo-sync

Independent, unpublished Rust companion. The stable and beta generators, parked
Rust generator and daughter templates are unchanged. No workflows are added.

## Operator guide

Use an authenticated GitHub CLI for github.com with read access to the selected
issues, pull requests, checks and statuses. Git needs its own working HTTPS
credential helper for private clones. No token flags or credential setup.
Use a trusted host, Git configuration, PATH, target and cache. The examples
assume an already installed binary. Replace the example repositories and paths.

```sh
makeghrepo-sync --repo example/widget
makeghrepo-sync --repo example/widget \
  --repo example/site --json --jobs 2 \
  --watch 600 --stale-days 21 \
  --cache "$HOME/.cache/repo-status"
```

Each repeated --repo is one exact owner or organization plus repository.
No implicit discovery. Case folds to lowercase and duplicates collapse.
Status works without a target. --watch waits after each cycle, with a
30-second minimum. Interrupt to stop. It never applies changes or installs
a scheduled job. Use --jobs 1 for serial reads, up to 8 for independent repos.
A one-shot failure exits 1. Invalid arguments exit 2. In watch mode, errors
are reported each cycle and double the wait up to 64 times the interval
or one hour, whichever comes first, without shortening a longer interval.
Retry-After, exhausted quota reset and 403/429 cooldowns can extend the wait.
In-flight requests may finish. A hung external command can stall the cycle.

```sh
makeghrepo-sync --repo example/widget \
  --target "$HOME/projects" --dry-run
makeghrepo-sync --repo example/widget \
  --target "$HOME/projects"
makeghrepo-sync --repo example/widget \
  --target "$HOME/projects" --apply
```

The first plans offline. The second adds a remote inventory. The last
performs a single clone or fetch after successful inventory. Supply an
existing root, with no concurrent writers. Paths are root/owner/name.
New clones check out the default branch without submodules. A clean
standalone HTTPS origin checkout receives only remote-tracking refs.
Local branches and checked-out files stay put even if upstream advances.
Dirty trees are reported and skipped successfully. Symlinked owner,
checkout or .git, linked worktrees, mismatched origins and occupied
non-repositories are refused. Inspect a failed target before retrying.
A partial clone or fetch can remain. No cleanup, push, build, tests,
merge, issue changes or branch switching. This is one-way Git retrieval
from GitHub per host. Unpublished machine changes stay on that machine.

## Interpreting results

JSON Lines carries the local plan/result, path, remote items, Unix observation
time and separate errors. A null remote means offline or failed. An empty array
means no open work. Treat reports and optional cache as private. Use an
existing dedicated cache directory (mode 0700) per account outside checkouts.
Only projected REST entries, page links and ETags are saved via atomic file
replacement. No issue bodies or auth headers. A 304 reuses the matching page.
Check data is refreshed even if issue metadata is unchanged.

GitHub REST lists open issues including PRs in pages of 100. Each PR needs
a read-only GraphQL query per 100 check contexts. Large inventories cost more
requests. Snapshots can change during pagination. An API failure suppresses
the affected repo's remote inventory and blocks its apply. Repeat for fresh
data. GitHub's aggregate check state covers check runs and status contexts.
JSON includes individual results, head SHA, review decision and merge state.
Missing checks and unknown mergeability never count as passing and ready.
A ready candidate requires passing checks, CLEAN, no draft and approval or
no reported decision. Confirm actual policy and permissions on GitHub.
Actionable includes open issues, stale work (default 30 days since update),
requested changes, failures, and non-draft candidates, review needs or
merge obstacles. Labels can overlap.

## Development in Cloud

From tools/sync, use Rust edition 2024, Cargo, rustfmt, Clippy, Git, sh
and just. Run these on the companion only. Tests use temporary fixtures.

```sh
just lint
just test
just build
just package
just run --help
```

The optional authenticated smoke test reads this public repository twice
and samples one open PR if available.

```sh
cargo test --locked public_read_only_smoke \
  -- --ignored --nocapture
```

The opt-in just install recipe runs cargo install from this crate.
It is separate from verification and does not install either generator.
