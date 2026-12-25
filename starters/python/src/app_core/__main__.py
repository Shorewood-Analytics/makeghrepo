import argparse
import json
import os
import sqlite3
from pathlib import Path

from . import init_db, status
from .mcp import run
from .web import serve


def main() -> None:
    parser = argparse.ArgumentParser(prog="quiet-otter")
    parser.add_argument(
        "command", choices=["status", "db-init", "mcp", "serve"], nargs="?", default="status"
    )
    args = parser.parse_args()
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    data = Path(os.environ.get("APP_DATA") or base / "quiet-otter")
    try:
        if args.command == "mcp":
            run()
        elif args.command == "serve":
            serve(Path(os.environ.get("APP_SOCKET", data / "app.sock")))
        elif args.command == "db-init":
            print(json.dumps({"database": str(init_db(data))}))
        else:
            print(json.dumps(status()))
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"quiet-otter: {exc}\n")


if __name__ == "__main__":
    main()
