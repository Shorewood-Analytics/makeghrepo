# Install and update

Install the Python/Copier distribution with uv. Repository creation relies on
the host's existing authorized Git and GitHub CLI operations; the native launcher
uses the host-provided HTTP operation interface. Neither manages, reads or
changes GitHub credentials. A failed remote operation aborts without attempting
credential setup or recovery. Offline rendering needs no remote access. Selected
language checks can additionally require their own toolchains.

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

## Native Rust binaries (parked)

The Rust implementation is parked on the `rust` branch (see #150). Releases up to
and including **v0.51.0** contain optimized binaries and `.sha256` files; later
releases are Python-only, so the commands below pin that tag instead of following
the latest release. Existing tags and release assets are unchanged.

| Platform | Runtime requirement for v0.51.0 | Asset suffix |
| --- | --- | --- |
| Apple Silicon macOS | Mach-O arm64, minimum macOS 11.0 | `aarch64-apple-darwin` |
| Linux x86_64 | ELF x86-64, glibc 2.39 or newer | `x86_64-unknown-linux-gnu` |
| Linux ARM64 | ELF AArch64, glibc 2.39 or newer | `aarch64-unknown-linux-gnu` |

The Linux binaries use the GNU loader and link to libc, libm and libgcc_s.
Musl-only systems, including standard Alpine installations, require a different
build. The installer checks the OS, architecture and Linux libc before downloading.
It verifies the exact [v0.51.0 release asset](https://github.com/Shorewood-Analytics/makeghrepo/releases/tag/v0.51.0)
for that target before executing it. It installs under `makeghrepo-rs` alongside
the uv-managed Python tool and uses no system package manager.

```sh
(
  set -eu
  version=v0.51.0
  case "$(uname -s)/$(uname -m)" in
    Darwin/arm64)
      target=aarch64-apple-darwin
      digest=fb02b7d023fbce9f8a38cd5bacfe3fae0a6862b242d6e7d970adf76431dae4f8 ;;
    Linux/x86_64)
      target=x86_64-unknown-linux-gnu
      digest=4788943983c671b397ff832ba1fa5f5857cbd228e4dd98a6cde8567dbb6c0bb8 ;;
    Linux/aarch64)
      target=aarch64-unknown-linux-gnu
      digest=fa2f28138f8942ab885d3c2626aacb236bec4b6643087d5b8a57b0c50a0b9a6b ;;
    *) echo "No v0.51.0 native binary for this OS and architecture." >&2; exit 1 ;;
  esac
  case "$target" in
    *-linux-gnu)
      if ! getconf GNU_LIBC_VERSION 2>/dev/null | awk -F '[ .]' '
        $1 == "glibc" && $2 ~ /^[0-9]+$/ && $3 ~ /^[0-9]+$/ {
          ok = ($2 + 0 > 2 || ($2 + 0 == 2 && $3 + 0 >= 39))
        }
        END { exit !ok }'; then
        echo "The v0.51.0 Linux native binary requires glibc 2.39 or newer." >&2
        exit 1
      fi ;;
  esac
  download_dir=$(mktemp -d)
  trap 'rm -rf "$download_dir"' EXIT
  name=makeghrepo-$target
  gh release download "$version" --repo Shorewood-Analytics/makeghrepo \
    --pattern "$name" --dir "$download_dir"
  cd "$download_dir"
  if command -v sha256sum >/dev/null 2>&1; then
    printf '%s  %s\n' "$digest" "$name" | sha256sum -c -
  else
    printf '%s  %s\n' "$digest" "$name" | shasum -a 256 -c -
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
render directory. For repository creation, omit `--render`; its normal checks and
GitHub configuration then apply. Installing an update does not change any existing
repository's live rules.

## Release verification

CI runs `scripts/distribution-check` on Linux x86_64, Linux ARM64 and Apple Silicon
runners. It builds a wheel, installs it into a clean uv tool directory, and upgrades
a separate Git-installed tool from v0.33.0 to the exact candidate commit. Candidate
version v0.34.0 is a disposable local fixture; no release or remote tag is created.
Both installed tools must pass help/version checks and render matching file names,
bytes, and executable bits for eight representative public/private and
licensed/unlicensed projects.

The installed Python wheel also runs eleven real-Git bootstrap and retry
scenarios against a controlled GitHub fixture, including the public CI/PR opt-outs,
conflicting resumes and later stricter live rules. They record resulting settings,
rulesets and push behavior. These tests use local bare remotes and never call
GitHub or change live policy.

The workflow's optional `release` input runs the same installation/render checks
against a published stable tag's wheel instead, verifying its version before
execution. Each runner uploads JSON evidence containing the tested version,
commit transition where applicable, artifact hashes, rendered-tree hashes,
bootstrap configuration results, and elapsed stage times. These checks complement the full generated-project CI matrix;
they do not exercise live GitHub administrative settings.
