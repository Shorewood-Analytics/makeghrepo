# makeghrepo

Create a GitHub repository from the terminal. The native Rust CLI embeds the
language registry and templates, builds the initial Git commit, and configures
the repository through GitHub's REST and GraphQL APIs.

## Install

From this checkout on Linux or macOS, install the native command with Cargo.

```sh
cargo install --locked --path .
makeghrepo --help
```

With Cargo's bin directory on your shell PATH, `makeghrepo` works from any directory.
Try `makeghrepo --random-name` to print a name or `makeghrepo demo rust -n` to
preview a repository. Running `makeghrepo` by itself creates a language-neutral
repository with an available random name.

Live creation uses Git. The native client reads `GH_TOKEN`, then `GITHUB_TOKEN`,
then your existing `gh auth login` for github.com. A classic token needs
`repo`, `workflow` and `project` scopes for the full bootstrap. Select
`--project none` to skip the board and its permission requirement. Local
checks use the selected languages' tools.

The Python/Copier CLI uses `gh` for GitHub operations and remains available through uv.

```sh
uv tool install git+https://github.com/Shorewood-Analytics/makeghrepo
```

See [installation and updates](docs/install.md) for side-by-side
installs, mise, shell PATH setup and updating an existing uv installation.
The experimental cloud build has a separate [beta command](beta/README.md).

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

### GitHub options in the native CLI

| Task | Command or bootstrap option |
| --- | --- |
| Print a name available locally and to an organization | `makeghrepo --random-name --available --owner my-org` |
| Link an existing Project | `--project number:7` or `--project 'title:Engineering roadmap'` |
| Reuse or create a Project named after the repo | `--project auto` (default) |
| Set the initial Git commit message | `--commit-message 'Start the CLI'` |
| Choose how PRs can merge | `--merge-methods merge,squash,rebase` (all three on creation) |
| Choose the text GitHub suggests when merging | `--squash-commit-title pr-title --squash-commit-message commit-messages` or `--merge-commit-title pr-title --merge-commit-message pr-body` |
| Require reviews or signed commits on main | `--required-approvals 2 --require-signed-commits` |
| Enforce classic main protection, including administrators | `--classic-branch-protection` |
| Restrict creation of matching branches | `--restrict-branch-creation 'release/*'` (repeat for more patterns) |

Add `-n` to preview a bootstrap with these options. Custom branch protection
requires a public bootstrap. Private bootstrap disables Actions before publication.
For defaults, accepted values and examples, run `makeghrepo --help`.

### Work with branches and pull requests

These commands accept an existing GitHub repository from any working directory.
For example, on a repository named `my-org/widget`:

```sh
makeghrepo branch create my-org/widget feature/cli
# Commit and push your changes to feature/cli using Git.
makeghrepo pr open my-org/widget --head feature/cli \
  --title 'Add CLI entry point' --draft
makeghrepo pr list my-org/widget
makeghrepo pr status my-org/widget 12
makeghrepo pr ready my-org/widget 12
```

Use the PR number printed by `pr open` or `pr list`. Status includes the
current head, review decision and checks. To merge a reviewed PR explicitly,
run `makeghrepo pr merge my-org/widget 12 --method squash`. The command checks
the PR, reviews, merge queue and CI status, pins the request to the checked head
commit and reports the resulting commit. `branch create` also accepts `--from BRANCH`
or `--from-commit SHA`. Run `makeghrepo branch --help` or `makeghrepo pr --help`
for command details. The explicit `makeghrepo github pr` and `makeghrepo github
branch` forms work too. Bare names such as `makeghrepo pr rust` still scaffold
repositories.

The first positional word is a repository name unless it is reserved by the
installed language registry. Every later positional must be reserved; an unknown
word is an error. Flags retain their explicit meanings, including
`makeghrepo python --lib sqlite api`. Names keep their existing normalization
(`My Repo` becomes `my-repo`); normalization never selects an action. Both CLIs resolve these words against the same installed registry.

`--render DIR` previews the packaged template offline, without authentication,
GitHub requests, local checks, or creating a git repository or resume marker.
It preserves Copier in the Python installation; Copier may inspect local Git
metadata when Git is available. The destination must be absent or empty.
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

After a failure, inspect the reported GitHub URL and local path, then repeat the
same command. The native CLI checks the recorded repository identity and reads
back publication protection before the first push. A settings-only retry leaves
later local commits unpublished. [Recovery details](docs/recovery.md#native-bootstrap).

makeghrepo only resumes folders it created itself. It records that, along with the visibility, languages and license you chose, in `.git/makeghrepo.json`, which is never committed. It refuses any other git repo at that path, so an unrelated local project can't be published by accident. A re-run keeps the original visibility, languages and license. `--private` on a repo created public is refused rather than ignored, and makeghrepo never changes an existing repo's visibility.

New projects have **no license by default**, whether public or private: no `LICENSE` file or license metadata is added. Choose `--license MIT` to add an MIT license and matching package/API metadata, or `--license none` to state the default explicitly. This leaves private and commercial projects' licensing for their owners to decide. Resuming never rewrites license files, including any terms you added yourself; a conflicting `--license` is refused. Older resume markers without a license field retain the legacy MIT choice. makeghrepo itself remains MIT-licensed.

Projects go in `~/code/GitHub/<name>`. Set `MAKEGHREPO_DIR` to use another folder.

`--owner LOGIN` (or `MAKEGHREPO_OWNER`) creates the repository in an organization
instead of your account. makeghrepo checks the login with the authenticated GitHub account first: your own login behaves as if the flag were absent, another user's
account is refused, and an organization is accepted. Whether that organization lets
you create a repo of the requested visibility is GitHub's decision at creation time;
a refusal there stops the run before anything is pushed. The commit identity stays
yours. Resuming an organization project needs the same `--owner`; the resume marker
records it and a mismatch is refused. Organization repositories get the PR/CI gate
**without** an owner bypass — see [owner pushes](docs/owner-pushes.md#organizations).

If Git has no commit identity configured, makeghrepo sets a local
`users.noreply.github.com` identity in the new checkout.

Local checks run third-party code: npm packages, pinned `npx`/`uvx` tools, and the new project's own tests. They run with credential *channels* removed from the environment: no `GH_*`/`GITHUB_*` variables, no keyring session, no ssh agent. That is not isolation: a check can still read files under your home directory, including `gh`'s stored token (#113 tracks an OS-level sandbox). Until then, treat a generated project's checks like any code you run by hand. npm installs use `--ignore-scripts`. Checks that can't work on this machine are skipped and left to CI, which runs them on GitHub:

Local checks also remove `UV_GITHUB_TOKEN` and disable uv dotenv loading. They ignore inherited `UV_ENV_FILE`, `UV_PROJECT`, `UV_NO_PROJECT`, `UV_WORKING_DIR`, and `UV_PROJECT_ENVIRONMENT`, and `UV_ISOLATED`. The latter must not make `uv run --no-sync` bypass the synced project environment. In particular, `UV_NO_PROJECT` must not make later `uv run` checks ignore the project and use an unrelated active `VIRTUAL_ENV`. Normal uv workspace and configuration discovery still apply. The CLI uses its original environment for authentication. This policy also covers required lockfile commands when other local checks are skipped; it does not sandbox dependency resolution, installation, or builds.

- ObjC/ObjC++ need macOS.
- Docker needs a daemon that answers `docker info`.
- `cargo fmt`/`clippy` need their rustup components.

Before the first commit, makeghrepo refuses to commit anything CI would reject: `.env` files, private keys, databases, OS junk. Rust and Ruby need a project name that starts with a letter.

On a constrained host (no cooling, a minimal CI runner) set `MAKEGHREPO_SKIP_LOCAL_CHECKS=1` to skip local lint/test/build even for tools that are installed — CI runs the same checks anyway. Lockfiles (`uv.lock`, `package-lock.json`) are still generated locally, since CI and the Dockerfiles depend on them.

## What it does

1. Renders the shared template in `src/makeghrepo/templates/project/` and initializes a Git repository on `main`. Each selected language adds its own files.
2. Runs each language's lint, test and build locally, skipping any tool that isn't installed (CI still runs it). A failed check stops this invocation before its GitHub creation/push steps. The recovery message identifies the target and retained checkout. See [effect accounting and recovery](docs/recovery.md).
3. Stages the generated files and creates the initial `setup` commit.
4. Creates the GitHub repo empty, then configures it:
   - new repos default to all three merge methods, enable auto-merge and branch updates, delete branches after merge, and turn the wiki off. A plain re-run preserves existing merge settings. Explicit merge options must be compatible with the existing main rules.
   - Dependabot alerts and security fixes
   - public repos: secret scanning, push protection, private vulnerability reporting
   - **pushes `main`**, after public push protection is on or private Actions are disabled
   - public personal repos: `protect-main` blocks force-push and deletion for everyone. A separate `require-pr-and-ci` ruleset requires a PR merged by any method (0 approvals) and up-to-date passing `ci` from GitHub Actions, with a bypass for the exact repository owner. The owner's own pushes need neither a PR nor passing CI; agents still use PRs and CI. See [owner pushes and migration](docs/owner-pushes.md) for the credential boundary and existing-repo setup.
   - public organization repos (`--owner`): the same two rulesets, but `require-pr-and-ci` has no bypass actor at all, so owners, members and agents all merge through a PR with passing `ci`. An organization can give agents their own credentials (a GitHub App or member account), which is the boundary the personal bypass cannot enforce.
   - labels `epic` and `task`, and a Project board linked to the repo
   - notifications set to **Ignore**, and no CODEOWNERS file, so nothing pings you

**Private repos on GitHub Free** can't have rulesets, secret scanning or code scanning, so makeghrepo skips them and leaves CodeQL out. It disables GitHub Actions before the first push to avoid using Actions minutes without an enforceable merge gate, and refuses that push if disabling Actions fails. Workflow files are still generated, but they do not run while Actions is disabled. Local checks are the only gate; skipped local checks have no CI fallback in this mode.

## What every repo gets

- `.gitignore` covering every supported language, plus `.DS_Store`, databases and data files, secrets, and editor/cache files. A `repo` CI job fails if any of those get committed anyway.
- `README.md` and `AGENTS.md` (plus `CLAUDE.md`), each listing that project's check commands; `SECURITY.md`, `.editorconfig`. `LICENSE` is included only with `--license MIT`.
- Issue templates for bug, task and epic (epics use native sub-issues), and a PR template.
- `ci.yml`: one job per language, plus a final `ci` job that passes only if all of them passed. That `ci` job is the one required check.
- `codeql.yml` (public repos): actions, plus python, js, rust, go, ruby, c-cpp and swift as chosen.
- `dependabot.yml`: GitHub Actions, plus uv, cargo, gomod, bundler, swift, npm, docker and docker-compose as chosen; weekly and grouped, with a 7-day cooldown.
- `release.yml`: push a `v*` tag and it publishes a GitHub Release. For Python the version *is* the tag (hatchling + uv-dynamic-versioning, nothing to bump by hand): it checks the tag against the computed version, tests, runs `uv audit` and `uv build`, and attaches `dist/*`. For Rust it checks the tag against `Cargo.toml`, tests, builds a release binary and attaches it with a `SHA256SUMS` file. For Go it tests and attaches static linux amd64 and arm64 binaries with `SHA256SUMS`. For C/C++ (without ObjC) it builds Release, runs ctest and attaches the linux x86_64 binaries with `SHA256SUMS`. For js/ts/css it attaches the `npm pack` tarball.
- `auto-release.yml` (public Python repos): every merge to `main` waits for that commit's `ci` check, then tags the next minor version and publishes the release. Generated projects retain their own release workflow; makeghrepo's repository pipeline is described below.

makeghrepo itself uses one shared automatic/manual release build graph. The exact source commit selects one stable tag version (a retry reuses its existing tag). Read-only build runners verify each native binary's version and checksum and the Python wheel/sdist metadata against the selected version. A fresh checkout-free publisher has write authority for its whole job, executes only reviewed workflow code, and independently verifies the downloaded inventories before any publication request. Uploads first form a draft release; a remote digest/size check verifies all eight assets (three binaries, their checksums, the wheel and sdist) before publication. A failed build or upload leaves no newly public partial release. Recover a failed draft by re-running auto-release on its source or Release on its existing stable tag. Drafts are resolved through `gh release view` and verified using their validated numeric REST ID. Both authorized callers hold the same publication queue while reading every release-list page, comparing published stable versions numerically, and explicitly setting `make_latest=true` only when the candidate is at least as new as their maximum; otherwise they send `false`. Malformed or ambiguous evidence leaves the release as a draft. This ordering guarantee applies to those serialized callers: GitHub documents no conditional release PATCH, so an external publisher outside the queue can race the read/update and must be coordinated separately. Creation dates and the legacy latest policy do not determine this decision. Existing public releases are verified and never overwritten; older incomplete releases require explicit review. No source branch/version-bump commit is pushed.

Main-push CI runs independently for each run; only superseded PR runs are canceled. Auto-releases use GitHub's native `queue: max` to serialize releases without replacing pending runs. The queue holds at most 100 pending runs; overflow runs are canceled. Queue order follows arrival at the concurrency group, not necessarily commit order. Failed CI still blocks that commit's release. These are platform limits on the every-merge release policy; see [GitHub's concurrency documentation](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).

| language | files | checks (locally and in CI) |
|---|---|---|
| python | `pyproject.toml` (version from git tags), `src/<pkg>/`, `tests/` | ruff format + check, pytest, `uv audit`, `uv build` |
| python --lib | same, minus the console script; adds `py.typed` | same checks |
| rust | `Cargo.toml`, `src/main.rs` | `cargo fmt --check`, `clippy -D warnings` (pedantic), `cargo test` |
| swift | `Package.swift`, `Sources/`, `Tests/` | `swift build`, `swift test` (CI runs them in the pinned `swift:6.4.0-noble` image, so the Ubuntu 26.04 runner change can't break them) |
| js | `package.json`, `eslint.config.js`, `src/`, `test/` | eslint, `node --test`, `npm audit` (CI) |
| ts | `tsconfig.json`, `src/index.ts`, `test/index.test.ts` (shares `package.json` with js/css) | `tsc --noEmit`, `node --test` on `.ts` (Node 24 strips types natively); Node Docker runtime; release attaches the `npm pack` tarball |
| css | `styles/`, `.stylelintrc.json` | stylelint |
| ruby | `Gemfile` (+ multi-platform `Gemfile.lock`), `Rakefile`, `.rubocop.yml`, `lib/<pkg>.rb`, `test/<pkg>_test.rb`; gems install to `vendor/bundle` | rubocop, minitest via `rake test`; Ruby 3.4 slim Docker runtime |
| c, cpp, objc, objcpp | one `CMakeLists.txt`, `src/main.{c,cpp,m,mm}` | CMake build with `-Wall -Wextra -Werror`, ctest (macOS runner if ObjC); c/cpp: Debian slim Docker runtime with a Release build, release attaches linux x86_64 binaries with `SHA256SUMS` |
| go | `go.mod`, `main.go`, `main_test.go` | `go vet`, `go test` (CI adds `gofmt -l` and `-race`); distroless static Docker runtime; release builds linux amd64 + arm64 binaries |
| api | `openapi.yaml` | Spectral |
| postgres | `compose.yaml` (db service, `pgdata` volume), `db/migrations/` | CI applies the migrations to a real Postgres 17 |
| sql | `sql/`, `.sqlfluff` | sqlfluff (Postgres dialect with `postgres`) |
| sqlite | `sqlite/schema.sql` (idempotent, WAL, `schema_version`); the app opens `${APP_DATA:-.}/app.db`, on the `appdata` volume with Docker | schema applied to an in-memory database with `sqlite3 -bail` |
| docker | `Dockerfile` for your language (non-root, `/data` volume), `compose.yaml` (app service, `appdata` volume), `.dockerignore` | hadolint, `docker build` (CI) |
| shell | `scripts/hello.sh` | shellcheck |

## Develop

```sh
cargo fmt --check
cargo clippy --all-targets --locked -- -D warnings
cargo test --locked
python3 scripts/native-api-check target/debug/makeghrepo --evidence evidence.json

uv sync
uv run ruff format && uv run ruff check
uv run pytest              # includes slow end-to-end tests for python and rust (network)
uv run pytest -m "not slow"
```

### Cloud checks

makeghrepo's own CI does all the real verification on GitHub runners; nothing needs to run on a dev machine.

- **`native`** runs the Rust tests, matches every shared golden snapshot, and exercises REST, GraphQL and real Git HTTPS against a loopback service. Its `native-api-evidence` artifact records the commands, API operations and outcomes.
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
