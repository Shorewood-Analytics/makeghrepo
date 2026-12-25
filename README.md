# makeghrepo

## Host boundary: no GitHub authentication management

**makeghrepo does not authenticate to GitHub.** It never reads, extracts, accepts,
stores, prints, changes, refreshes or revokes GitHub tokens, never invokes login,
and never changes host credential configuration. Authentication must already be
provisioned outside the tool. The native caller supplies an already authorized
operation interface; the legacy Python CLI uses ordinary operations through the
host's existing GitHub CLI. A failed remote request is reported as a failed operation; the launcher aborts
without login, credential recovery, privilege escalation or fallback. Already
completed or in-flight ordinary operations are not undone by a failure. Offline
preview and rendering need no network access. This boundary does not alter
GitHub Actions' own job-scoped permissions or the optional daughter app's sign-in.

The native Rust launcher creates a blank application with a CLI, SQLite, stdio MCP,
an HTTP API, WebAssembly, a GPUI window and Docker Compose. Pick Rust, Swift,
Python, TypeScript, C or POSIX shell. Each starter owns its language toolchain.
Python uses uv and TypeScript uses Node 24. The GPUI executable is shared.

## Start with a native app

From this checkout, run `mise install` and `mise exec -- just build` to build the
launcher. Preview a complete starter offline in a new directory.

```sh
./target/release/makeghrepo desk-tool swift --render desk-tool
cd desk-tool
mise install
mise exec -- just run status
mise exec -- just db-init
mise exec -- just install
```

For prebuilt desktop tools, download the **Desktop binaries** workflow artifact
for your platform and extract the artifact ZIP. From the checkout, use
`just install /path/to/makeghrepo-TARGET.tar.gz`. This installs the native
launcher and GPUI host to `~/.local/bin` and adds `mgr` and `makeghrepo`
as aliases when those names are free. The native executable is always
`makeghrepo-native`. An existing uv tool can coexist with it.

```sh
mgr --templates
mgr --random-name
mgr swift --dry-run
mgr notebook python --render notebook
mgr quick-web ts --render quick-web
```

With the matching starter catalog published on GitHub, `mgr swift` launches a
randomly named Swift project. `mgr my-tool rust --owner my-org --private`
uses a specific organization. Add `--project "My tools"` to link a GitHub
Project by exact title and create it when absent. Use `--remote-only` to
skip cloning. The native path uses REST, GraphQL and libgit2. The host provides
its existing authorized HTTP operation interface via the non-secret endpoint
`MAKEGHREPO_API_URL` or a caller-provided client. The default endpoint is
`https://api.github.com`; an ordinary standalone client will fail if the host
has not provided access to it. The launcher does not read the GitHub CLI's
stored credential or token environment variables.

The **Starter projects** workflow builds, tests and publishes six
`scaffolds/<language>` branches from trusted main. The launcher fetches the
bundle and requires a byte match to its embedded revision before creating
anything. Launch runs no project commands, compilers or tests. The initial
application commit skips CI. Subsequent changes run CI, and successful main
pushes get automatic patch releases. Rulesets block branch deletion and force
pushes everywhere and require PRs and CI on main. The oldest open PR, including
drafts, is retained by the daughter workflow. GitHub closes extras asynchronously.

If publication is interrupted, inspect the reported target and retry with
the **same name and options** plus `--resume`. The local journal lives under
`MAKEGHREPO_DIR` (default `~/code/GitHub`). A lost repository creation response
requires manual verification before reuse. A GitHub plan that disallows
rulesets can leave a published project awaiting protection.

### Day-to-day commands

| Command | Behavior |
| --- | --- |
| `just gui` | Open a blank native GPUI window |
| `just menubar` | Open the Swift menu bar helper on macOS |
| `just shortcut` | Print the installed status command for Apple Shortcuts |
| `just serve` | Serve the API and bundled WASM app on a Unix socket |
| `just tailscale` | Start the private Tailscale Serve deployment through Compose |
| `just mcp` | Run the MCP server on standard I/O |
| `mgr status OWNER/REPO` | Report branches, PRs, drafts, CI and CodeQL |
| `mgr triage OWNER/REPO` | Preview deduplicated issues. Add `--apply` to create them |
| `mgr adopt DIR PROFILE` | Preview adding managed tooling to an existing checkout |
| `mgr pull DIR` | Preview a fast-forward using cached refs. Add `--apply` to fetch and fast-forward a clean checkout |
| `mgr sync DIR` | Preview managed file updates and list preserved local edits |

Apply adoption or template updates with `--apply` on a clean review branch.
Review the resulting changes before committing. Adopted projects retain their
own workflows. The generated README explains how to enable Apple, Google and
GitHub sign-in for your app using Supabase Auth.

## Python generator and compatibility

The following sections describe the separate uv-installed Python generator,
which retains the wider language combinations and its existing bootstrap path.

Experimental work lives in the separate [makeghrepo-beta package](beta/README.md).
Its first increment adds transactional offline generation and a genuine
`--dry-run`; installing it as a uv tool does not replace `makeghrepo`. See the
[numbered platform roadmap](docs/roadmap.md) for the ten-minute working-project
target, current evidence and remaining scope.

## Python template library

Use the installed `makeghrepo` package to render a project without GitHub access.
The CLI's `--render` option calls the same library and uses the same module registry.

```python
from pathlib import Path
from makeghrepo import plan, render

starter = plan("sample", ["python", "sqlite"], lib=True, license="MIT")
render(starter, Path("sample"))
```

## Install

```sh
uv tool install git+https://github.com/Shorewood-Analytics/makeghrepo
```

Repository operations require the host's existing working Git and GitHub CLI
operation interface. makeghrepo does not set it up, inspect credentials, or
change permissions. If an operation fails, stop and report the failure.

Update the existing unpinned Git installation with `uv tool upgrade makeghrepo`,
then check `makeghrepo --version`. Python and Copier remain supported. See
[installation and updates](docs/install.md) for pinned installs and the last
prebuilt Rust binaries (v0.51.0).

## Use

```sh
makeghrepo                          # random name (e.g. quiet-otter), language-neutral
makeghrepo quiet-otter              # named, language-neutral
makeghrepo quiet-otter python       # one language
makeghrepo quiet-otter rust docker  # several
makeghrepo swift                    # first word is a language, so the name is random
makeghrepo quiet-otter --private
makeghrepo quiet-otter python --owner my-org  # create it in an organization you belong to
makeghrepo quiet-otter python --license MIT # explicitly opt in to an MIT license
makeghrepo quiet-otter python --lib # library layout, no console script (like `uv init --lib`)
makeghrepo --version
makeghrepo -h                       # --help also works
makeghrepo quiet-otter python -n    # --dry-run: print the plan, change nothing
makeghrepo quiet-otter python --render ./preview
```

Languages: `python` `rust` `swift` `js` `css` `c` `cpp` `objc` `objcpp` `api` `postgres` `sql` `docker` `shell` `go` `ts` `ruby` `sqlite`. Aliases like `c++`, `objc++`, `rest`, `pg`, `golang`, `typescript` and `rb` also work.

The first positional word is a repository name unless it is reserved by the
installed language registry. Every later positional must be reserved; an unknown
word is an error. Flags retain their explicit meanings, including
`makeghrepo python --lib sqlite api`. Names keep their existing normalization
(`My Repo` becomes `my-repo`); normalization never selects an action. Piped stdin
is not a source of commands. Python dispatches the registry's declared actions
through fixed `match`/`case` branches, then renders with Copier/Jinja.
Python projects can use a keyword as the repository name. For example, a
repository and distribution named `class` expose the import package `class_`.

`--render DIR` previews the packaged template offline, without authentication,
GitHub requests, local checks, or creating a git repository or resume marker.
It preserves Copier in the Python installation; Copier may inspect local Git
metadata when Git is available. The destination must be absent or empty.
The installed CLI passes the packaged project template and registry values to
Copier. Jinja renders conditional paths, shared includes and filtered values
using `[[ … ]]` and `[% … %]`, leaving GitHub Actions expressions intact.
Copier runs with `unsafe=False`. The template declares no tasks, migrations or
custom Jinja extensions. Generated projects have no Copier answers file or
template-revision record for `copier update`.

To update an existing project, render the old and new generator versions into
separate empty directories with identical inputs. Review their diff, then apply
the desired changes on a branch of the project and run its checks. Preserve
project-specific edits when resolving conflicts. Revert the update commit to roll back.

Previews use fixed defaults: `quiet-otter` when no name is
given, owner `someone`, author `Test User`, description `a test project`, and
year `2026`. For repeatable previews, `--owner`, `--author`, `--description`, and
`--year` override those values alongside `--render`. `--private` and `--lib`
work as usual. Preview folders have no resume marker and cannot be published
by rerunning the bootstrap command against them.

`--dry-run` (`-n`) is separate from `--render`: it checks the name and languages,
prints the planned bootstrap and returns without writing files, running commands
or making network requests. GitHub identity, name availability, remote state and
resume metadata are reported as unverified. It cannot be combined with `--render`.

If anything fails, fix it and run the same command again. The repo already exists, so makeghrepo skips creating it and only finishes what's missing: pushing `main` and re-applying settings. Every setting is safe to re-apply.

makeghrepo only resumes folders it created itself. It records that, along with the visibility, languages and license you chose, in `.git/makeghrepo.json`, which is never committed. It refuses any other git repo at that path, so an unrelated local project can't be published by accident. A re-run keeps the original visibility, languages and license. `--private` on a repo created public is refused rather than ignored, and makeghrepo never changes an existing repo's visibility.

New projects have **no license by default**, whether public or private: no `LICENSE` file or license metadata is added. Choose `--license MIT` to add an MIT license and matching package/API metadata, or `--license none` to state the default explicitly. This leaves private and commercial projects' licensing for their owners to decide. Resuming never rewrites license files, including any terms you added yourself; a conflicting `--license` is refused. Older resume markers without a license field retain the legacy MIT choice. makeghrepo itself remains MIT-licensed.

For newly created **public** repositories, Python and Rust both accept these independent options:

| Options | Required pull request/reviews | Required GitHub Actions `ci` |
| --- | --- | --- |
| Neither | Yes (existing owner exception) | Yes (existing owner exception) |
| `--no-ci` | Yes, resolved review threads | No |
| `--no-pr` | No | Yes, passing and up to date |
| `--no-ci --no-pr` | No | No |

These exact ASCII long options change enforcement, not workflow generation.
`--no-ci` keeps Actions, CodeQL/security scanning, release CI gates, and local
bootstrap checks. `--no-pr` removes the PR rule and its review requirements but
keeps the CI requirement unless `--no-ci` is also passed. Generated README and
agent instructions describe the selected policy; history protections still apply.
With both options, no empty review ruleset is created. Any remaining gate retains
the verified personal owner's existing exception. Security settings and licensing
are unchanged. `--private` rejects either option; its existing Actions-disable
policy remains in effect. Both options work with offline `--render DIR`.

The original choice is recorded in `.git/makeghrepo.json`. Resume without flags
keeps that choice; legacy markers keep both requirements. A conflicting opt-out or
invalid marker is rejected before mutation. These options are creation choices,
not live-policy migration commands: existing stricter rules are preserved, and
an opt-out that would remove a live requirement is refused before configuration
or publishing. Customized scopes, bypasses and conflicting policies still fail
closed. See [the command manual](docs/makeghrepo.1).

Projects go in `~/code/GitHub/<name>`. Set `MAKEGHREPO_DIR` to use another folder.

### Release assets and private repos

Releases attach **no files by default**: `release.yml` and `auto-release.yml` run
the tests, audit and version checks, then create a release from a tag with
generated notes. They no longer build wheels, binaries or tarballs, or upload and
download workflow artifacts, which can exhaust storage and stall Actions.
`--release-assets` opts a new repo back in to the build-and-attach pipeline
(wheel and sdist, Rust/Go/CMake binaries, npm tarball, each with `SHA256SUMS`).
It is decided at creation: a resume never re-renders workflows, so it refuses a
changed `--release-assets`.

Private repos get **no GitHub Actions files at all**: no `ci.yml`, `release.yml`,
`auto-release.yml`, `codeql.yml` or `dependabot.yml`, in addition to Actions being
disabled on the repository. Their only gate is the local checks run before the
first commit. `--release-assets` has no effect on them.

### Default owner and merge methods

No account or organization is built into makeghrepo. Choose your default once:

```sh
makeghrepo --configure                         # pick your account or an organization you belong to
makeghrepo --configure --owner my-org          # non-interactive (also needed without a terminal)
makeghrepo --configure --owner my-org --merge-methods squash,rebase
```

The choice is saved in `~/.config/makeghrepo/config.toml` (override the path with
`MAKEGHREPO_CONFIG`). It holds only a login and a list of merge methods, never a
secret, and an invalid file is an error rather than a silent fallback. The owner is
resolved as `--owner`, then `MAKEGHREPO_OWNER`, then this file, then your account.
On the first run in an interactive terminal with nothing configured, makeghrepo
asks once; without a terminal it keeps using your account and never prompts.

Where projects live and their default visibility are saved the same way, so no owner
or path is built into the tool:

```sh
makeghrepo --configure --owner my-org --visibility public --layout owner
makeghrepo --configure --owner my-org --base-dir ~/work/GitHub   # default: ~/code/GitHub
makeghrepo quiet-otter --private    # or --public: overrides the saved visibility once
```

`--layout` is `flat` (`BASE/NAME`, the default), `owner` (`BASE/OWNER/NAME`) or
`owner-visibility` (`BASE/OWNER/public|private/NAME`). The base directory is
`MAKEGHREPO_DIR`, then the saved `base_dir`, then `~/code/GitHub`. Choosing a layout
never moves anything: a project this tool created in the flat location is still found
and resumed in place (only if its resume marker names the same owner and name), and a
project present in two places is refused rather than guessed at. Visibility defaults to
public; a resume keeps the repository's recorded visibility and refuses a conflicting
`--private` or `--public`.

New repositories enable **all three merge methods** (squash, merge commit, rebase).
`--merge-methods squash,rebase` (or `all`) narrows them for one repo, and the saved
default applies to every new one. The methods are applied only when the repository is
created: a rerun or resume never sends merge settings, so it cannot re-widen a repo
someone has since narrowed, and repos that already exist keep their current policy.
The choice is recorded in the resume marker, which is used only to build the ruleset
if an interrupted first run never created it, and a resume refuses a conflicting
`--merge-methods`. Merge commits and linear history are mutually exclusive:
enabling merge commits (the default) leaves out the required-linear-history rule,
and a narrowed set without them keeps it. Force-push and deletion stay blocked either way.

`--owner LOGIN` (or `MAKEGHREPO_OWNER`) creates the repository in an organization
instead of your account. The normal account metadata response identifies the
caller: your own login behaves as if the flag were absent, another user's
account is refused, and an organization is accepted. Whether that organization lets
you create a repo of the requested visibility is GitHub's decision at creation time;
a refusal there stops the run before anything is pushed. The commit identity stays
yours. Resuming an organization project needs the same `--owner`; the resume marker
records it and a mismatch is refused. Organization repositories get the PR/CI gate
**without** an owner bypass — see [owner pushes](docs/owner-pushes.md#organizations).

makeghrepo falls back to a `users.noreply.github.com` commit identity if none is configured, and never touches your global git config. Commit identity does not grant remote access.

Local checks run third-party code: npm packages, pinned `npx`/`uvx` tools, and the new project's own tests. They run with credential *channels* removed from the environment: no `GH_*`/`GITHUB_*` variables, no keyring session, no ssh agent. That is not isolation: a check can still read files under your home directory, including `gh`'s stored token (#113 tracks an OS-level sandbox). Until then, treat a generated project's checks like any code you run by hand. npm installs use `--ignore-scripts`. Checks that can't work on this machine are skipped and left to CI, which runs them on GitHub:

Local checks also remove `UV_GITHUB_TOKEN` and disable uv dotenv loading. They ignore inherited `UV_ENV_FILE`, `UV_PROJECT`, `UV_NO_PROJECT`, `UV_WORKING_DIR`, and `UV_PROJECT_ENVIRONMENT`, and `UV_ISOLATED`. The latter must not make `uv run --no-sync` bypass the synced project environment. In particular, `UV_NO_PROJECT` must not make later `uv run` checks ignore the project and use an unrelated active `VIRTUAL_ENV`. Normal uv workspace and configuration discovery still apply. The parent environment used by `gh` is unchanged. This policy also covers required lockfile commands when other local checks are skipped; it does not sandbox dependency resolution, installation, or builds.

- ObjC/ObjC++ need macOS.
- The Docker scaffolder checks the Dockerfile with the local `hadolint` executable.
  Building images and starting services with `docker compose up --build app` require Docker Engine.
  With `python --lib docker`, the image runs the generated library's `hello()` via Python.
- `cargo fmt`/`clippy` need their rustup components.

Before the first commit, makeghrepo refuses to commit anything CI would reject: `.env` files, private keys, databases, OS junk. Rust and Ruby need a project name that starts with a letter.

On a constrained host (no cooling, a minimal CI runner) set `MAKEGHREPO_SKIP_LOCAL_CHECKS=1` to skip local lint/test/build even for tools that are installed — CI runs the same checks anyway. Lockfiles (`uv.lock`, `package-lock.json`) are still generated locally, since CI and the Dockerfiles depend on them.

## What it does

1. Renders one copier template (`src/makeghrepo/templates/project/`). The shared base is always included; each language you name adds its own files.
2. Runs each language's lint, test and build locally, skipping any tool that isn't installed (CI still runs it). A failed check stops this invocation before its GitHub creation/push steps. The recovery message identifies the target and earlier lookup result; it does not establish whether an earlier attempt published anything. See [effect accounting and recovery](docs/recovery.md).
3. Runs `git init -b main`, `git add --all`, `git commit -m setup`.
4. Creates the GitHub repo empty, then configures it:
   - every merge method enabled by default: merge commit, squash and rebase (choose a subset with `--merge-methods` or in your saved defaults; each method is set explicitly), auto-merge and branch updates on, delete branches after merge, wiki off. Re-running on an existing repo never widens its merge methods or drops its saved linear-history/squash-only rules (roadmap #9)
   - Dependabot alerts and security fixes
   - public repos: secret scanning, push protection, private vulnerability reporting
   - **pushes `main`**, after public push protection is on or private Actions are disabled
   - public personal repos: `protect-main` blocks force-push and deletion for everyone (and merge commits too if you enable only squash/rebase, via required linear history). A separate `require-pr-and-ci` ruleset requires a PR merged by an enabled method (0 approvals) and up-to-date passing `ci` from GitHub Actions, with a bypass for the exact repository owner. The owner's own pushes need neither a PR nor passing CI; agents still use PRs and CI. See [owner pushes and migration](docs/owner-pushes.md) for the credential boundary and existing-repo setup.
   - public organization repos (`--owner`): the same two rulesets, but `require-pr-and-ci` has no bypass actor at all, so owners, members and agents all merge through a PR with passing `ci`. An organization can give agents their own credentials (a GitHub App or member account), which is the boundary the personal bypass cannot enforce.
   - labels `epic` and `task`, and a Project board linked to the repo
   - notifications set to **Ignore**, and no CODEOWNERS file, so nothing pings you

**Private repos on GitHub Free** can't have rulesets, secret scanning or code scanning, so makeghrepo skips them and leaves CodeQL out. It disables GitHub Actions before the first push to avoid using Actions minutes without an enforceable merge gate, and refuses that push if disabling Actions fails. Workflow files are still generated, but they do not run while Actions is disabled. Local checks are the only gate; skipped local checks have no CI fallback in this mode.

## What every repo gets

- `.gitignore` covering every supported language, plus `.DS_Store`, databases and data files, secrets, and editor/cache files. A `repo` CI job fails if any of those get committed anyway.
- `README.md` and `AGENTS.md` (plus `CLAUDE.md`), each listing that project's check commands; `SECURITY.md`, `.editorconfig`. `LICENSE` is included only with `--license MIT`.
- Issue templates for bug, task and epic (epics use native sub-issues), and a PR template.
- `ci.yml`: one job per language, plus a final `ci` job that passes only if all of them passed. That `ci` job is required by default; `--no-ci` makes it optional for merge/push enforcement.
- `codeql.yml` (public repos): actions, plus python, js, rust, go, ruby, c-cpp and swift as chosen.
- `dependabot.yml`: GitHub Actions, plus uv, cargo, gomod, bundler, swift, npm, docker and docker-compose as chosen; weekly and grouped, with a 7-day cooldown.
- `release.yml`: push a `v*` tag and it publishes a GitHub Release. For Python the version *is* the tag (hatchling + uv-dynamic-versioning, nothing to bump by hand): it checks the tag against the computed version, tests, runs `uv audit` and `uv build`, and attaches `dist/*`. For Rust it checks the tag against `Cargo.toml`, tests, builds a release binary and attaches it with a `SHA256SUMS` file. For Go it tests and attaches static linux amd64 and arm64 binaries with `SHA256SUMS`. For C/C++ (without ObjC) it builds Release, runs ctest and attaches the linux x86_64 binaries with `SHA256SUMS`. For js/ts/css it attaches the `npm pack` tarball.
- `auto-release.yml` (public Python repos): every merge to `main` waits for that commit's `ci` check, then tags the next minor version and publishes the release. Generated projects retain their own release workflow; makeghrepo's repository pipeline is described below.

makeghrepo itself uses one shared automatic/manual release build graph. The exact source commit selects one stable tag version (a retry reuses its existing tag). A read-only build runner verifies the Python wheel/sdist metadata against the selected version. A fresh checkout-free publisher has write authority for its whole job, executes only reviewed workflow code, and independently verifies the downloaded inventories before any publication request. Uploads first form a draft release; a remote digest/size check verifies the complete two-asset set (wheel and sdist) before publication. A failed build or upload leaves no newly public partial release. Recover a failed draft by re-running auto-release on its source or Release on its existing stable tag. Drafts are resolved through `gh release view` and verified using their validated numeric REST ID. Both authorized callers hold the same publication queue while reading every release-list page, comparing published stable versions numerically, and explicitly setting `make_latest=true` only when the candidate is at least as new as their maximum; otherwise they send `false`. Malformed or ambiguous evidence leaves the release as a draft. This ordering guarantee applies to those serialized callers: GitHub documents no conditional release PATCH, so an external publisher outside the queue can race the read/update and must be coordinated separately. Creation dates and the legacy latest policy do not determine this decision. Existing public releases are verified and never overwritten; older incomplete releases require explicit review. No source branch/version-bump commit is pushed.

Main-push CI runs independently for each run; only superseded PR runs are canceled. Auto-releases use GitHub's native `queue: max` to serialize releases without replacing pending runs. The queue holds at most 100 pending runs; overflow runs are canceled. Queue order follows arrival at the concurrency group, not necessarily commit order. Failed CI still blocks that commit's release. These are platform limits on the every-merge release policy; see [GitHub's concurrency documentation](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).

| language | files | checks (locally and in CI) |
|---|---|---|
| python | `pyproject.toml` (version from git tags), `src/<pkg>/`, `tests/` | ruff format + check, pytest, `uv audit`, `uv build` |
| python --lib | same, minus the console script; adds `py.typed` | same checks |
| rust | `Cargo.toml`, `src/main.rs` | `cargo fmt --check`, `clippy -D warnings` (pedantic), `cargo test` |
| swift | `Package.swift`, `Sources/`, `Tests/` | `swift build`, `swift test` (CI runs them in the pinned `swift:6.4.0-noble` image, so the Ubuntu 26.04 runner change can't break them) |
| js | `package.json`, `eslint.config.js`, `src/`, `test/` | eslint, `node --test`, `npm audit` (CI) |
| ts | `tsconfig.json`, `src/index.ts`, `test/index.test.ts` (shares `package.json` with js/css) | TypeScript uses `tsc --noEmit` for static checks. With `js`, ESLint checks JavaScript files. `node --test` runs TypeScript tests (Node 24 strips types natively). Node Docker runtime and `npm pack` release tarball. |
| css | `styles/`, `.stylelintrc.json` | stylelint |
| ruby | `Gemfile` (+ multi-platform `Gemfile.lock`), `Rakefile`, `.rubocop.yml`, `lib/<pkg>.rb`, `test/<pkg>_test.rb`; gems install to `vendor/bundle` | rubocop, minitest via `rake test`; Ruby 3.4 slim Docker runtime |
| c, cpp, objc, objcpp | one `CMakeLists.txt`, `src/main.{c,cpp,m,mm}` | CMake build with `-Wall -Wextra -Werror`, ctest (macOS runner if ObjC); c/cpp: Debian slim Docker runtime with a Release build, release attaches linux x86_64 binaries with `SHA256SUMS` |
| go | `go.mod`, `main.go`, `main_test.go` | `go vet`, `go test` (CI adds `gofmt -l` and `-race`); distroless static Docker runtime; release builds linux amd64 + arm64 binaries |
| api | `openapi.yaml` describes the endpoints. Implement the API server separately. | Spectral |
| postgres | `compose.yaml` (db service, `pgdata` volume), `db/migrations/` | CI applies the migrations to a real Postgres 17 |
| sql | `sql/`, `.sqlfluff` | sqlfluff (Postgres dialect with `postgres`) |
| sqlite | `sqlite/schema.sql` defines the initial schema. Your application must open a database and apply the schema. | schema applied to an in-memory database with `sqlite3 -bail` |
| docker | `Dockerfile` for your language (non-root, `/data` volume), `compose.yaml` (app service, `appdata` volume), `.dockerignore` | hadolint, `docker build` (CI) |
| shell | `scripts/hello.sh` | shellcheck |

## Historical Rust releases

The previous Rust implementation is preserved on the `rust` branch (see #150).

Releases up to v0.51.0 still carry its prebuilt binaries; later releases are
Python-only. Generating Rust *projects* (`makeghrepo NAME rust`) is unchanged. See
[the native binaries section](docs/install.md#native-rust-binaries-parked).

## Develop

Use `mise exec -- just` to list commands for the native launcher and Python
generator. `just check` runs format, lint and fast tests. The shared files in
`starters/common` and language directories are assembled by Cargo at build time.
Test a published candidate with `python3 scripts/check-launcher target/debug/makeghrepo`.

```sh
uv sync
uv run ruff format && uv run ruff check
uv run pytest              # includes slow end-to-end tests for python and rust (network)
uv run pytest -m "not slow"
```

### Cloud checks

makeghrepo's own CI does all the real verification on GitHub runners; nothing needs to run on a dev machine.

- **`test`:** ruff, the full pytest suite, and the golden snapshots.
- **`templates`:** renders every combo in `tests/golden_snapshots.py` and runs the generated project's own local checks on real toolchains. ObjC combos run on macOS.
- **`actionlint`:** lints makeghrepo's workflows and every generated one.
- **`distribution`:** clean wheel installs, Git tool upgrades, wheel/Git-install render parity, and real local Git bootstrap/retry checks on Linux x86_64, Linux ARM64 and Apple Silicon. GitHub responses use a controlled fixture; these checks do not change live settings.
- **`ci`:** rolls all of the above up into the one required check.

### Golden snapshots

`tests/golden/` holds the exact rendered output of a fixed set of language combos (listed in `tests/golden_snapshots.py`). `tests/test_golden.py` fails on any difference in a file's bytes, name or exec bit, so a refactor that shouldn't change output can prove it doesn't. When you change templates on purpose, regenerate and review the diff:

```sh
uv run scripts/regen-golden
git diff tests/golden
```

The multi-language combos include every Dockerfile branch (`python+docker`, `js+docker`, `rust+docker`, `python+rust+docker`) and `all`, which CI checks three times in a row to flush out ordering races between concurrent checks.

Regeneration accepts only a dedicated directory containing expected regular snapshot files. It refuses symlinks, subdirectories, and unrelated or obsolete entries without deleting them; review and move those entries aside before regenerating.

Never edit or hand-merge a `.golden` file. On a conflict, rebase and regenerate. CI renders and uploads the `golden` artifact only for trusted `main` pushes and manual runs, never for pull requests. Download only an artifact from a trusted run, validate its complete contents in a staging directory, and then replace the snapshots:

```sh
staging=$(mktemp -d) &&
gh run download <trusted-run-id> -n golden -D "$staging" &&
uv run scripts/regen-golden --check --out "$staging" &&
rm -rf tests/golden &&
mv "$staging" tests/golden &&
git status --short tests/golden &&
git diff -- tests/golden
```

The validation rejects missing, changed, non-regular, and unexpected files. Do not copy an artifact into `tests/` before it passes validation.

To add a language or component, add only files it owns:

- `src/makeghrepo/langs/<id>.toml`: its registry entry (aliases, local checks, CI job, Dependabot ecosystem, CodeQL language, npm scripts). `src/makeghrepo/registry.py` documents every field.
- `src/makeghrepo/templates/project/_ci/<job>.jinja`: its job in the generated `ci.yml`.
- `src/makeghrepo/templates/project/_checks/<job>.jinja`: its line in the README and AGENTS checks list.
- Its project files under `templates/project/template/`, behind `[% if '<id>' in languages %]` names.

Then regenerate the golden snapshots, and review the diff: every new token gets its own snapshot automatically.

## Template state and local patch tags

`makeghrepo` renders the packaged Copier/Jinja template, fails on undefined
variables, and records portable `.copier-answers.yml` state. The repository-root
`copier.yml` exposes the same template for reviewed Copier updates. Installed
stable wheels pin their release tag; clean development wheels pin the commit
encoded in their build metadata; source checkouts pin their source commit.
Dirty/unidentified wheel metadata is refused instead of claiming a released base.
Uncommitted template edits are previews, not a published update base. Use a
released version or a published reviewed commit before sharing daughter answers.

`mise run bump:patch:preview` shows the next patch tag without effects.
`mise run bump:patch` creates an annotated **local-only** patch tag on a clean
commit; it never commits, pushes, or publishes. Neither command changes the
automatic patch-release policy. Follow normal PR/release procedures.
