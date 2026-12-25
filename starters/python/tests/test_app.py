import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from app_core import init_db, status
from app_core.mcp import respond


class AppTests(unittest.TestCase):
    def test_database_migration_is_repeatable(self):
        with TemporaryDirectory() as directory:
            path = init_db(Path(directory))
            self.assertEqual(init_db(Path(directory)), path)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_mcp_exposes_status_and_rejects_unknown_tools(self):
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}
        reply = respond({**request, "params": {"name": "app_status"}})
        self.assertEqual(json.loads(reply["result"]["content"][0]["text"]), status())
        error = respond({**request, "params": {"name": "missing"}})
        self.assertEqual(error["error"]["code"], -32602)
