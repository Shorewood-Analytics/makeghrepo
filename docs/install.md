# Install and update

Install the Python/Copier launcher with uv. It uses the authenticated `gh`
already on PATH. Keep credentials out of Git, arguments and shell transcripts.
See [required repository access](cloud-bootstrap.md#access). No local daughter
toolchain, server or GitHub Actions runner is required.

## Python / Copier

Install the existing Git route with [uv](https://docs.astral.sh/uv/getting-started/installation/):

```sh
uv tool install --python 3.14 git+https://github.com/Shorewood-Analytics/makeghrepo
makeghrepo --version
makeghrepo --help
```

uv manages the required Python environment. For this shell only, use
`export PATH="$(uv tool dir --bin):$PATH"`. To update the unpinned installation,
run the following commands.

```sh
uv tool upgrade makeghrepo
makeghrepo --version
uv tool list
```

This assumes the original Git source was unpinned, as shown above. A source pinned
to a tag or commit keeps that constraint during an upgrade; use `uv tool install`
with the intended new source/ref to change it. See [uv's upgrade behavior](https://docs.astral.sh/uv/concepts/tools/#upgrading-tools).

## Native Rust binaries (parked)

These historical **generator** binaries predate the cloud bootstrap. They do not
implement this workflow. The compiled executables produced by a new library have
their own fixed tags and verified release installer.

The Rust implementation is parked on the `rust` branch (see #150). Releases up to
and including **v0.51.0** contain optimized binaries and `.sha256` files; later
releases are Python-only, so the commands below pin that tag instead of following
the latest release. Existing tags and release assets are unchanged.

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
  version=v0.51.0  # last release with native binaries; the Rust port is parked (#150)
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
It receives no further updates; prefer the Python route for new features.

## Check the installed tool

These commands render into new local directories without creating a GitHub repo,
running generated-project checks, or publishing anything:

```sh
makeghrepo preview python --lib --private --render ./preview-python
makeghrepo preview rust --render ./preview-rust
```

New projects have no license file or license metadata by default. Add `--license MIT`
only when that is the intended license. The tool refuses to overwrite a nonempty
render directory. Use `makeghrepo preview --dry-run` for the cloud plan. Installing an update does not change any existing
repository's live rules.

## Release verification

CI runs `scripts/distribution-check` on Linux x86_64, Linux ARM64 and Apple Silicon
runners. It builds a wheel, installs it into a clean uv tool directory, and upgrades
a separate Git-installed tool from v0.33.0 to the exact candidate commit. Candidate
version v0.34.0 is a disposable local fixture; no release or remote tag is created.
Both installed tools must pass help/version checks and render matching file names,
bytes, and executable bits for ten representative public/private and
licensed/unlicensed projects.

Each candidate installation runs the remote bootstrap against a recording GitHub
CLI, including interrupted publication, a repeat launch and catalog invocation.
The fixture does not call GitHub or change live policy. Use a release containing
the cloud command for the matching release acceptance checks.

The workflow's optional `release` input runs the same installation/render checks
against a published stable tag's wheel instead, verifying its version before
execution. Each runner uploads JSON evidence containing the tested version,
commit transition where applicable, artifact hashes, rendered-tree hashes,
bootstrap configuration results, and elapsed stage times. These checks complement the full generated-project CI matrix;
they do not exercise live GitHub administrative settings.
