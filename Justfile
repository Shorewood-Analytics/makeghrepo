set positional-arguments

# List development commands.
default:
    @just --list

setup:
    uv sync --locked
    cargo fetch --locked

# Preview a language-native starter locally.
run *args:
    cargo run --locked -- "$@"

# Compile the launcher. GUI builds are separate.
build:
    cargo build --release --locked

# Install a prebuilt, verified archive from the Desktop binaries workflow.
install archive:
    #!/usr/bin/env bash
    set -euo pipefail
    archive="$1"
    dir="$(mktemp -d)"
    trap 'rm -rf "$dir"' EXIT
    tar -xzf "$archive" -C "$dir" makeghrepo makeghrepo-gui SHA256SUMS
    cd "$dir"
    shasum -a 256 -c SHA256SUMS
    bin="${MAKEGHREPO_BIN_DIR:-$HOME/.local/bin}"
    mkdir -p "$bin"
    name=makeghrepo-native
    for tool in "$name" makeghrepo-gui; do
        if [[ -L "$bin/$tool" ]]; then
            echo "Existing link $bin/$tool. Set MAKEGHREPO_BIN_DIR to a separate directory." >&2
            exit 1
        fi
    done
    install -m 755 makeghrepo "$bin/$name"
    install -m 755 makeghrepo-gui "$bin/makeghrepo-gui"
    for alias_name in mgr makeghrepo; do
        if [[ ! -e "$bin/$alias_name" && ! -L "$bin/$alias_name" ]]; then
            ln -s "$name" "$bin/$alias_name"
        fi
    done
    echo "$bin/$name"

# Format source only.
fmt:
    uv run --locked ruff format
    cargo fmt
    cargo fmt --manifest-path desktop/Cargo.toml

lint:
    uv run --locked ruff format --check
    uv run --locked ruff check
    cargo fmt --check
    cargo fmt --manifest-path desktop/Cargo.toml --check
    cargo clippy --locked --all-targets -- -D warnings

# Run native and fast Python tests.
test: native-test
    uv run --locked pytest -m 'not slow'

native-test:
    cargo test --locked
    python3 scripts/check-launcher target/debug/makeghrepo

test-all: native-test
    uv run --locked pytest

test-beta:
    uv run --locked python scripts/regen-beta-sources --check
    PYTHONPATH=beta/src:src uv run --locked pytest beta/tests

golden-check:
    uv run --locked scripts/regen-golden --check

golden-regen:
    uv run --locked scripts/regen-golden

version-preview:
    uv run --no-project --python 3.14 python src/makeghrepo/templates/project/template/.makeghrepo/bump_version.py --dry-run

version-tag:
    uv run --no-project --python 3.14 python src/makeghrepo/templates/project/template/.makeghrepo/bump_version.py

check: lint test
