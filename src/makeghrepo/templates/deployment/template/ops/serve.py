"""Explicit service-host setup only. No node registration, login, listener or public endpoint."""

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path


def run(*args):
    result = subprocess.run(["tailscale", *args], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise SystemExit("Tailscale unavailable or service unsupported. Check the existing tagged host.")
    return result.stdout


def main():
    policy = json.loads(Path(__file__).with_name("policy.json").read_text())
    service = policy["tailscale"]["service"]
    if not (policy["enabled"] is True and policy["existing_free_infrastructure"] is True
            and re.fullmatch(r"svc:[a-z][a-z0-9-]{0,54}", service)):
        raise SystemExit("Configure and approve an existing, zero-cost service first.")
    version = tuple(map(int, run("version").splitlines()[0].split("-")[0].split(".")))
    if version < (1, 104, 4):
        raise SystemExit("Use an up-to-date Tailscale client with Unix socket protections.")
    status = json.loads(run("status", "--json"))
    if status["BackendState"] != "Running" or not status["Self"].get("Tags"):
        raise SystemExit("A connected, tagged Service host is required.")
    if not status.get("CertDomains"):
        raise SystemExit("HTTPS must already be enabled on this tailnet.")
    if not os.environ.get("WORKFLOW_SOCKET"):
        raise SystemExit("Missing WORKFLOW_SOCKET for the private backend.")
    socket = Path(os.environ["WORKFLOW_SOCKET"])
    if (not socket.is_absolute() or socket.resolve() != socket or not socket.is_socket()
            or stat.S_IMODE(socket.parent.stat().st_mode) != 0o700
            or stat.S_IMODE(socket.stat().st_mode) != 0o600
            or socket.parent.stat().st_uid != socket.stat().st_uid
            or socket.name != "service.sock"):
        raise SystemExit("Expected an owned, private service.sock without links.")
    config = json.loads(run("serve", "status", "--json") or "{}") or {}
    if any((config.get("AllowFunnel") or {}).values()) or service in (config.get("Services") or {}):
        raise SystemExit("Review existing endpoints manually. Nothing was replaced.")
    if sys.argv[1:] != ["--apply"] or os.geteuid() != 0:
        raise SystemExit("Preflight passed. Apply explicitly as the service-host administrator.")
    run("serve", "--service=" + service, "--https=443", "unix:" + str(socket))
    print("Service configured. Verify tailnet access grants and host approval.")


if __name__ == "__main__":
    main()
