#!/usr/bin/env bash
# Runs on a clean public GitHub-hosted runner, never on the bootstrap caller.
set -euo pipefail
export CARGO_BUILD_JOBS=2 CARGO_PROFILE_DEV_DEBUG=0
name=$(python3 -c 'import json; print(json.load(open("library/resource.json"))["capabilities"][0]["invocation"]["cli"][0])')
os=$(uname -s)
cpu=$(uname -m)
if [ "$cpu" = aarch64 ]; then cpu=arm64; fi
mkdir -p dist
case "$1" in
  desktop)
    if [ "$os" = Linux ]; then
      sudo apt-get update
      sudo apt-get install -y --no-install-recommends pkg-config libssl-dev libfontconfig1-dev \
        libfreetype-dev libwayland-dev libx11-dev libx11-xcb-dev libxcb1-dev libxkbcommon-dev \
        libxkbcommon-x11-dev
    elif ! xcrun -sdk macosx metal --version; then
      xcodebuild -downloadComponent MetalToolchain
    fi
    cargo build --locked -p workflow-desktop --profile desktop
    test "$(target/desktop/workflow-desktop --version)" = 0.1.0
    cp target/desktop/workflow-desktop "dist/$name-gui-$os-$cpu"
    ;;
  command)
    rustup target add wasm32-unknown-unknown
    cargo fmt --all -- --check
    cargo build --locked --release -p workflow-core --target wasm32-unknown-unknown
    python3 scripts/package-web.py
    cargo test --locked
    cargo build --locked --release -p workflow-command
    export WORKFLOW_BIN="$PWD/target/release/$name"
    test "$("$WORKFLOW_BIN" --version)" = 0.1.0
    cp "$WORKFLOW_BIN" "dist/$name-$os-$cpu"
    python3 scripts/verify.py
    for lang in c c++ objective-c; do
      clang -x "$lang" -Wall -Werror clients/measure.c -o "$RUNNER_TEMP/client"
      printf '{"text":"one 二"}' | "$RUNNER_TEMP/client" | python3 -c 'import json,sys; assert json.load(sys.stdin) == {"characters":5,"words":2}'
    done
    if [ "$os" = Darwin ]; then
      swift test --package-path swift
      printf 'one 二\n' | swift run --package-path swift workflow-swift | python3 -c 'import json,sys; assert json.load(sys.stdin) == {"characters":5,"words":2}'
    fi
    bash scripts/verify-install.sh "$name" "$os" "$cpu"
    if [ "$os-$cpu" = Linux-x86_64 ]; then
      cp install.sh compose.yaml web/runtime-v0.1.0.js dist/
      cp target/wasm32-unknown-unknown/release/workflow_core.wasm dist/core.wasm
      uv python install --no-bin "$(cat .python-version)"
      uv build --wheel
      uvx --from rust-just==1.60.0 just --list
      uvx --from playwright==1.56.0 playwright install --with-deps webkit
      uv run --no-project --with playwright==1.56.0 python scripts/webkit.py
    fi
    ;;
  image)
    test "$os" = Linux
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends musl-tools
    target="$(uname -m)-unknown-linux-musl"
    rustup target add "$target" wasm32-unknown-unknown
    cargo build --locked --release -p workflow-core --target wasm32-unknown-unknown
    python3 scripts/package-web.py
    cargo build --locked --release --target "$target" -p workflow-command
    mkdir -p image/data
    touch image/data/.keep
    cp "target/$target/release/$name" image/command
    docker build --network none -t "$name:0.1.0" .
    export WORKFLOW_SOCKET_DIR="$RUNNER_TEMP/socket"
    sudo install -d -m 700 -o 65532 -g 65532 "$WORKFLOW_SOCKET_DIR"
    docker compose config --quiet
    docker compose run --rm -T library migrate
    printf '{"text":"one 二"}' | docker compose run --rm -T library measure
    docker compose down
    test "$(docker compose run --rm -T library count)" = 1
    docker compose run --rm -T library backup /data/snapshot.db
    docker compose run --rm -T -e WORKFLOW_DB=/data/restored.db library restore /data/snapshot.db
    test "$(docker compose run --rm -T -e WORKFLOW_DB=/data/restored.db library count)" = 1
    docker compose up -d
    for _ in {1..30}; do
      if sudo test -S "$WORKFLOW_SOCKET_DIR/service.sock"; then break; fi
      sleep 1
    done
    sudo curl -fsS --unix-socket "$WORKFLOW_SOCKET_DIR/service.sock" http://service.invalid/v1/resource >/dev/null
    docker compose down
    docker save "$name:0.1.0" -o "dist/$name-image-$cpu.tar"
    docker load -i "dist/$name-image-$cpu.tar"
    ;;
  *) exit 2 ;;
esac
(
  cd dist
  for file in *; do
    case "$file" in *.sha256) continue ;; esac
    shasum -a 256 "$file" > "$file.sha256"
  done
)
