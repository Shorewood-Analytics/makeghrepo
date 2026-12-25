#!/bin/sh
set -eu
data=$(mktemp -d)
trap 'rm -rf "$data"' EXIT
export APP_DATA="$data"
app=./dist/quiet-otter
"$app" status | grep -q '"ready":true'
"$app" db-init
"$app" db-init
test -s "$data/app.db"
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"app_status"}}' \
    | "$app" mcp | grep -q '"result"'
printf '%s\n' '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"missing"}}' \
    | "$app" mcp | grep -q '"code":-32602'
