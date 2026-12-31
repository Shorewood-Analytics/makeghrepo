#!/usr/bin/env bash
# A tagged, isolated fixture, using actual binaries built by this workflow.
set -euo pipefail
name=$1
artifact="$name-$2-$3"
temp=$(mktemp -d)
export FIXTURE="$PWD/dist" UV_TOOL_DIR="$temp/tools" UV_TOOL_BIN_DIR="$temp/bin"
export WORKFLOW_BIN_DIR="$temp/installed"
mkdir "$temp/shim" "$temp/source"
(cd dist && shasum -a 256 "$artifact" > "$artifact.sha256")
cat > "$temp/shim/curl" <<'SH'
#!/bin/sh
set -eu
while [ "$#" -gt 0 ]; do
  case "$1" in
    https://github.com/*/releases/download/v0.1.0/*) file=${1##*/} ;;
    -o) shift; output=$1 ;;
  esac
  shift
done
cp "$FIXTURE/$file" "$output"
SH
chmod +x "$temp/shim/curl"
export PATH="$temp/shim:$PATH"
sh < install.sh
expect_measure() {
  printf '{"text":"one 二"}' | "$@" measure | python3 -c 'import json,sys; assert json.load(sys.stdin) == {"characters":5,"words":2}'
}
expect_measure "$WORKFLOW_BIN_DIR/$name"
git archive HEAD | tar -x -C "$temp/source"
(
  cd "$temp/source"
  git init -q -b main
  git add .
  git -c user.name=Fixture -c user.email=fixture@example.invalid commit -qm fixture
  git tag v0.1.0
)
url="git+file://$temp/source@v0.1.0"
expect_measure uvx --isolated --from "$url" "$name"
uv tool install "$url"
expect_measure "$UV_TOOL_BIN_DIR/$name"
echo "Confirm rejection of a damaged checksum"
printf 'broken\n' > "dist/$artifact.sha256"
if sh install.sh --run --version; then echo "Unverified binary executed" >&2; exit 1; fi
(cd dist && shasum -a 256 "$artifact" > "$artifact.sha256")
