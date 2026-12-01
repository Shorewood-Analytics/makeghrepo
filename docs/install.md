# Install and update

## Native Rust CLI

From the native source checkout on Linux or macOS, install with Rust 1.89 or later.

```sh
cargo install --locked --path .
```

Open a shell in any directory and run the installed command.

```sh
command -v makeghrepo
makeghrepo --version
makeghrepo --random-name
makeghrepo demo rs api -n
```

Cargo normally puts the executable in `~/.cargo/bin`. If the shell cannot find
it, add `export PATH="$HOME/.cargo/bin:$PATH"` to your shell profile and reopen
the shell. On a system with `~/.local/bin` already on PATH and that executable
name free, `cargo install --locked --path . --root "$HOME/.local"` installs
directly there. Repeat the install command after updating the checkout. Unreleased
builds report `0.0.0-dev`. Release builds embed their selected Git tag version.

To keep a uv-managed command first on PATH, choose a separate Cargo root and
invoke that executable directly.

```sh
cargo install --locked --path . --root "$HOME/.local/makeghrepo-native"
"$HOME/.local/makeghrepo-native/bin/makeghrepo" --version
```

### Install as a mise tool

With mise activated in your shell and Cargo available, install directly from a
Git revision. Run this from a checkout whose current commit is available on the
GitHub remote and contains the native CLI.

```sh
mise use -g "cargo:Shorewood-Analytics/makeghrepo@rev:$(git rev-parse HEAD)"
makeghrepo --version
makeghrepo --random-name
```

Mise compiles the pinned revision with Cargo and its lockfile. Update by repeating
the install command from the desired revision. For a project-scoped installation,
omit `-g` in the intended project directory and supply the full commit ID in
place of `$(git rev-parse HEAD)`. With shell activation disabled, run
`mise exec -- makeghrepo --version`. For uncommitted work, use the Cargo
`--path .` install above. [Mise Cargo backend](https://mise.jdx.dev/dev-tools/backends/cargo.html)

### Enable tab completion

After the native `makeghrepo` is on PATH, install completion for the shell
named by `SHELL`.

```sh
makeghrepo --install-completion
```

You can specify one shell explicitly, for example
`makeghrepo --install-completion bash`. The choices are `bash`, `zsh`, `fish`,
and `powershell` (also `pwsh`). Open a new shell and type
`makeghrepo my-app typ` followed by Tab to complete `typescript`. To inspect
the registration code, run `makeghrepo --show-completion bash`.

| Shell | User files used by the installer |
| --- | --- |
| Bash | `~/.bashrc` loads `~/.bash_completions/makeghrepo.sh`. |
| Zsh | `${ZDOTDIR:-$HOME}/.zshrc` initializes completion if needed and loads `~/.zfunc/_makeghrepo`. |
| Fish | Fish automatically loads `${XDG_CONFIG_HOME:-$HOME/.config}/fish/completions/makeghrepo.fish`. |
| PowerShell | The console host profile under `${XDG_CONFIG_HOME:-$HOME/.config}/powershell/` loads `makeghrepo-completion.ps1`. |

The loader uses the executable on PATH, so completions track the installed
version. Repeating installation keeps one activation line in the shell profile.

### Generate a repository name

`makeghrepo --random-name` prints one adjective-noun pair and exits. It works
offline, including outside a Git checkout. For a name you intend to use, run
`makeghrepo --random-name --available`. This checks local entries under
`MAKEGHREPO_DIR` and repositories visible to the token for the selected GitHub
owner. Pass `--owner ORG` to check an organization. The command checks up to
25 distinct candidates and stops on lookup errors. Availability is a point-in-time
observation. Another process can claim the name before creation. Running
`makeghrepo` or `makeghrepo rust` chooses and checks a name during bootstrap.

### Authenticate live commands

Live bootstrap uses Git 2.31 or newer and a GitHub.com user token. The CLI
uses `GH_TOKEN`, then `GITHUB_TOKEN`, then the GitHub CLI's saved login for
github.com. If you already use `gh auth login`, you can run
`makeghrepo demo rust api` directly. A classic PAT needs `repo`, `workflow`
and `project` for repository administration, pushing workflows and Projects V2.
Organization policies can require additional approval.

The native CLI sends its own HTTPS requests. Git handles the local repository
and initial push. New origins use a credential-free HTTPS URL. Offline
`--help`, `--version`, `--random-name`, `--dry-run` and `--render` also work without Git, tokens,
Python or `gh`.

## Python / Copier

Install the existing Git route with [uv](https://docs.astral.sh/uv/getting-started/installation/):

```sh
uv tool install --python 3.14 git+https://github.com/Shorewood-Analytics/makeghrepo
makeghrepo --version
makeghrepo --help
```

uv manages the required Python environment. If the command is not found, run
`uv tool update-shell`, then open a new terminal. To update that installation:

```sh
uv tool upgrade makeghrepo
makeghrepo --version
uv tool list
```

This assumes the original Git source was unpinned, as shown above. A source pinned
to a tag or commit keeps that constraint during an upgrade; use `uv tool install`
with the intended new source/ref to change it. See [uv's upgrade behavior](https://docs.astral.sh/uv/concepts/tools/#upgrading-tools).

## Native release binaries

The release build produces a standalone binary and SHA-256 file for each target.
Use a tag that includes the native API CLI when one is published. Older binaries
through v0.51.0 use the original gh-based implementation, and the intervening
Python-only tags have no native assets.

| Platform | Asset suffix |
| --- | --- |
| Apple Silicon macOS | `aarch64-apple-darwin` |
| Linux x86_64 | `x86_64-unknown-linux-gnu` |
| Linux ARM64 | `aarch64-unknown-linux-gnu` |

The following Apple Silicon example installs under **`makeghrepo-rs`**, keeping the
uv-managed `makeghrepo` executable intact. For Linux, change `target` to the matching
suffix in the table. No Rust compiler is needed to install it.

```sh
(
  set -eu
  target=aarch64-apple-darwin
  version="${MAKEGHREPO_RELEASE_TAG:?Set this to a published native API CLI tag}"
  download_dir=$(mktemp -d)
  trap 'rm -rf "$download_dir"' EXIT
  gh release download "$version" --repo Shorewood-Analytics/makeghrepo \
    --pattern "makeghrepo-$target" --pattern "makeghrepo-$target.sha256" \
    --dir "$download_dir"
  cd "$download_dir"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c "makeghrepo-$target.sha256"
  else
    shasum -a 256 -c "makeghrepo-$target.sha256"
  fi
  chmod 755 "makeghrepo-$target"
  binary_version=$("./makeghrepo-$target" --version)
  test "$binary_version" = "makeghrepo ${version#v}"
  mkdir -p "$HOME/.local/bin"
  install -m 755 "makeghrepo-$target" "$HOME/.local/bin/makeghrepo-rs"
  "$HOME/.local/bin/makeghrepo-rs" --version
)
```

Invoke `~/.local/bin/makeghrepo-rs`, or add `~/.local/bin` to your shell's `PATH`.
An unavailable asset or failed checksum stops the sequence before installation.
To update, repeat the download and verification with the newer release tag.

## Check the installed tool

These commands render into new local directories without creating a GitHub repo,
running generated-project checks, or publishing anything:

```sh
makeghrepo preview python --lib --private --render ./preview-python
makeghrepo preview rust --render ./preview-rust
```

New projects have no license file or license metadata by default. Add `--license MIT`
only when that is the intended license. The tool refuses to overwrite a nonempty
render directory. For repository creation, omit `--render`; its normal checks and
GitHub configuration then apply. Installing an update does not change any existing
repository's live rules.

## Release verification

CI runs `scripts/distribution-check` on Linux x86_64, Linux ARM64 and Apple Silicon
runners. It builds a wheel, installs it into a clean uv tool directory, and upgrades
a separate Git-installed tool from v0.33.0 to the exact candidate commit. Candidate
version v0.34.0 is a disposable local fixture; no release or remote tag is created.
The runner installs the native release CLI into an isolated Cargo root and
invokes `makeghrepo --version` and `makeghrepo --random-name` by name from
outside the checkout. To also exercise the mise Cargo backend, run
`scripts/distribution-check --mise` with mise, uv and Rust available. It pins
the candidate Git revision in temporary mise directories and records the
observed executable, version and generated name for both install paths.

All three Python/Cargo installations must pass help/version checks and render matching file names,
bytes, and executable bits for eight representative public/private and
licensed/unlicensed projects.

The installed wheel also runs five real-Git bootstrap and retry scenarios against a
controlled GitHub fixture, recording the resulting settings, rulesets and push
behavior. These tests use local bare remotes and never call GitHub or change live
policy.

The native acceptance harness routes the installed CLI's HTTPS traffic to a local
REST/GraphQL fixture and Git's smart HTTP backend. It checks personal and
organization creation, visibility, protection readback, uncertain creates and
configuration retries with later local commits.

The optional `release` input checks the published wheel and, for tags with the
native API CLI, verifies the target binary's checksum and version before running
the installation checks. Each runner uploads JSON evidence containing the tested version,
commit transition where applicable, artifact hashes, rendered-tree hashes,
bootstrap configuration results, and elapsed stage times. These checks complement the full generated-project CI matrix;
they do not exercise live GitHub administrative settings.
