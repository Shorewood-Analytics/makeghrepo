"""Exercise all native transports without binding a TCP port."""

import http.client
import json
import os
import socket
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path


def command(*args, data=""):
    return subprocess.run([os.environ["WORKFLOW_BIN"], *args], input=data, text=True,
                          check=True, capture_output=True, timeout=15).stdout


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    payload = {"text": "one 二"}
    expected = {"characters": 5, "words": 2}
    os.environ["WORKFLOW_DB"] = str(root / "results.db")
    os.environ["WORKFLOW_SOCKET"] = str(root / "api.sock")
    assert json.loads(command("measure", data=json.dumps(payload))) == expected
    assert "5 characters · 2 words" in command("tui", data="one 二\n:q\n")
    descriptor = json.loads(command("catalog"))
    requests = [
        {"method": "initialize", "id": 1},
        {"method": "notifications/initialized"},
        {"method": "tools/list", "id": 2},
        {"method": "tools/call", "id": 3, "params": {"name": "measure", "arguments": payload}},
    ]
    stream = "".join(json.dumps({"jsonrpc":"2.0", **request})+"\n" for request in requests)
    replies = [json.loads(line)["result"] for line in command("mcp", data=stream).splitlines()]
    assert replies[1]["tools"][0]["inputSchema"] == descriptor["capabilities"][0]["inputSchema"]
    assert replies[2]["structuredContent"] == expected
    server = subprocess.Popen([os.environ["WORKFLOW_BIN"], "serve"])
    try:
        for _ in range(100):
            if (root / "api.sock").is_socket():
                break
            time.sleep(0.05)
        connection = http.client.HTTPConnection("service.invalid", timeout=5)
        connection.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.sock.settimeout(5)
        connection.sock.connect(os.environ["WORKFLOW_SOCKET"])
        connection.request("POST", "/v1/measure", json.dumps(payload), {"Content-Type":"application/json"})
        assert json.load(connection.getresponse()) == expected
        connection.close()
    finally:
        server.terminate()
        server.wait(timeout=10)
    assert not (root / "api.sock").exists()
    assert command("count").strip() == "4"
    db = sqlite3.connect(os.environ["WORKFLOW_DB"])
    assert db.execute("PRAGMA user_version").fetchone() == (1,)
    assert "one 二" not in "\n".join(db.iterdump())
    db.close()
