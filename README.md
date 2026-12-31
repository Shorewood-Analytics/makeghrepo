# makeghrepo

Create a reusable workflow library in GitHub and make it discoverable from one
versioned catalog. The installed command uses your existing GitHub CLI session.
It sends API requests and keeps a small private progress receipt. Source generation,
compilation, tests and release packaging run on standard public GitHub-hosted runners.

## Start here

Install the [Python tool with uv](docs/install.md) on macOS or Linux. Git is
needed for a Git install. The launch command itself needs only the installed tool
and an authenticated `gh` with access to the intended repositories and Projects.

```sh
uv tool install --python 3.14 git+https://github.com/Shorewood-Analytics/makeghrepo
export PATH="$(uv tool dir --bin):$PATH"
makeghrepo quiet-otter --dry-run
makeghrepo quiet-otter
```

**The last command creates a public repository in Shorewood-Analytics and a
private companion.** Use `--owner LOGIN` to select another organization you belong
to or your own GitHub account. Use `--license MIT` only if you intend to grant
that license. The default omits the license file. No existing repository is adopted.

```sh
just makeghrepo quiet-otter --owner another-org --dry-run
makeghrepo --gui
makeghrepo quiet-otter --private --dry-run
```

The just recipe forwards arguments to the installed command. The optional Tk dialog
uses the same API transaction and has no web server. Run the command directly.
Only an explicitly chosen release installer should be piped to a shell.

A private-only launch creates one private source repository, disables Actions and
excludes it from public builds, publishing and registration. Private companions also
have no workflows. No local or self-hosted runner is installed or required.

## Use a library

A fresh public library includes a prebuilt Rust/WebAssembly example. Open
`web/index.html` directly and edit the plain HTML, CSS and JavaScript. The example
counts Unicode characters and words. The native CLI, TUI, MCP, Axum API and GPUI
desktop app use the same operation. The optional service binds a private Unix socket.
The deployment scaffold starts disabled.

```sh
makeghrepo --catalog
makeghrepo --complete Shorewood-Analytics/quiet-otter:
printf '%s' '{"text":"one 二"}' | makeghrepo --invoke Shorewood-Analytics/quiet-otter:measure
makeghrepo --binding Shorewood-Analytics/quiet-otter
makeghrepo --refresh Shorewood-Analytics/quiet-otter
```

Only send **non-sensitive public JSON** through GitHub Actions. The catalog stores
capabilities, inputs, outputs, invocation methods, schedule support and exact Git
revisions. Private mappings are checked separately using authorized API reads.
The generated README covers verified shell installation from fixed release assets
and optional `uvx` and `uv tool install` launchers for the same compiled command.

## Recovery and options

Repeat the same name, owner and options to resume. Inspect the printed repository,
workflow and receipt links first. An interrupted request may already have succeeded.
See [recovery](docs/recovery.md) and the [cloud bootstrap guide](docs/cloud-bootstrap.md)
for required access, identity checks, catalog layout, governance, limits and safe
deployment configuration.

Names normalize to lower-case words separated by dashes. The cloud profile requires
an initial letter and at most 55 characters. An omitted name generates a random one.
The installed language registry still treats a language in the first position as a
request for a random name. The cloud profile always includes its shared toolchain.

`--dry-run` validates inputs and displays the plan without any writes, commands or
network calls. `--render DIR` is a separate, offline preview of the earlier
language-specific templates. It writes to an absent or empty directory and cannot
be resumed as a cloud launch. Use `makeghrepo --help` for the language list.

```sh
makeghrepo preview swift python --render ./preview
makeghrepo sample python --lib --private --render ./library-preview
```

The [experimental beta](beta/README.md) retains its separate planner and distribution.
The [numbered roadmap](docs/roadmap.md) records the scope and historical priorities.

## Develop

```sh
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run pytest -m "not slow"
uv run python scripts/bootstrap-check .venv/bin/makeghrepo
```

The installed-command fixture supplies only a recording `gh` on PATH. It exercises
an interrupted publication, repeat launch, catalog discovery and a public invocation.
The Git fixture exercises actual subtree operations with synthetic histories.

Public CI checks the installed wheel and a Git upgrade on Intel Linux, ARM Linux
and Apple Silicon. The cloud library matrix verifies generated commands, native
desktops, WebKit, Compose persistence and release installation using synthetic
repositories. No live daughter, deployment or credential is required. The legacy
template matrix and the beta asset checks remain separate. The `ci` job requires
every group to pass.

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
