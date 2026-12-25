"""Add application operations here so the CLI, HTTP and MCP adapters can share them."""

import sqlite3
from contextlib import closing
from pathlib import Path


def status() -> dict:
    return {"name": "quiet-otter", "ready": True}


def init_db(directory: Path) -> Path:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "app.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 1:
            raise ValueError("This database requires a newer version of the app")
        if version == 0:
            # Add schema migrations here, before advancing the version.
            db.execute("PRAGMA user_version = 1")
    return path
