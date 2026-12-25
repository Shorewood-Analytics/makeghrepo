#!/bin/sh
set -eu

output=$1
assets=$2
mkdir -p "$output"
target=quiet-otter
if [ -f src/cli.sh ]; then
    target=quiet-otter-core
    install -m 755 src/cli.sh "$output/quiet-otter"
fi
"${CC:-cc}" -std=c11 -O2 -Wall -Wextra "-DAPP_ROOT=\"$assets\"" \
    src/main.c src/mcp.c src/web.c -lsqlite3 -o "$output/$target"
