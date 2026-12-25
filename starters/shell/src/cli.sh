#!/bin/sh
set -eu

# Add POSIX commands here. The compiled helper owns storage and protocol I/O.
case "${1:-status}" in
    status|db-init|serve|mcp|-h|--help)
        exec "$(dirname "$0")/quiet-otter-core" "$@"
        ;;
    *)
        printf 'Unknown command: %s\n' "$1" >&2
        exit 2
        ;;
esac
