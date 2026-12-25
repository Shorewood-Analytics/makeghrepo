"""MCP over newline-delimited JSON-RPC. Keep stdout for protocol responses."""

import json
import sys

from . import status

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
STATUS_TOOL = {
    "name": "app_status",
    "description": "Report the application status",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def respond(request: object) -> dict | None:
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid request"},
        }
    if "id" not in request:
        return None
    reply = {"jsonrpc": "2.0", "id": request["id"]}
    method = request.get("method")
    params = request.get("params", {})
    if not isinstance(params, dict):
        reply["error"] = {"code": -32602, "message": "Invalid params"}
    elif method == "initialize":
        version = params.get("protocolVersion")
        reply["result"] = {
            "protocolVersion": version if version in VERSIONS else VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "quiet-otter", "version": "0.1.0"},
        }
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/list":
        reply["result"] = {"tools": [STATUS_TOOL]}
    elif method == "tools/call":
        if params.get("name") != "app_status" or params.get("arguments", {}) != {}:
            reply["error"] = {"code": -32602, "message": "Unknown tool or invalid arguments"}
        else:
            reply["result"] = {"content": [{"type": "text", "text": json.dumps(status())}]}
    else:
        reply["error"] = {"code": -32601, "message": "Method not found"}
    return reply


def run() -> None:
    for line in sys.stdin:
        try:
            reply = respond(json.loads(line))
        except json.JSONDecodeError:
            reply = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        if reply is not None:
            print(json.dumps(reply), flush=True)
