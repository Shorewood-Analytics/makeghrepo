"""Guard staged bytes, CI files, text budgets and opt-in staged-only agent commits."""

import base64
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

POLICY = json.loads(Path(".makeghrepo/policy.json").read_text())
SENSITIVE = re.compile(
    rb"(?i)-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----|github_pat_[a-z0-9_]{20,}|gh[pousr]_[a-z0-9]{20,}|"
    rb"(?-i:AKIA[A-Z0-9]{16})|(?:password|api[_-]?key|secret)\s*[:=]\s*['\"][^'\"\s]{12,}['\"]|"
    rb"[\w.+-]{1,64}@(?![\w.-]{1,253}\.invalid\b)[\w.-]{1,253}\.[a-z]{2,}\b|"
    rb"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"
)
FORBIDDEN = re.compile(
    rb"(?i)(^|/)(?:\.env[^/]*|\.DS_Store|\.Spotlight-V100|\.netrc|credentials[^/]*|"
    rb"secrets\.[^/]*|[^/]*\.(?:pem|key|p12|pfx|db|sqlite3?)(?:-[^/]*)?)(?:/|$)"
)


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)


def check(value, kind):
    chars, words = POLICY["limits"][kind]
    if len(value) > chars or len(value.split()) > words or SENSITIVE.search(value.encode()):
        raise SystemExit(f"{kind} exceeds its text budget or contains sensitive data")


def scan(staged):
    # NUL delimiters, index blobs and no checkout filters, including for unusual names.
    names = (git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z")
             if staged else git("ls-files", "-z")).split(b"\0")
    for name in filter(None, names):
        if FORBIDDEN.search(name) or SENSITIVE.search(name):
            raise SystemExit("Remove sensitive or machine-local paths from the index")
        entry = git("ls-files", "--stage", "-z", "--", b":(literal)" + name)
        if entry.split(b" ", 1)[0] not in (b"100644", b"100755"):
            raise SystemExit("Only regular files are permitted")
        content = git("cat-file", "blob", entry.split(b" ", 2)[1])
        if len(content) > 1_000_000 or b"\0" in content:
            raise SystemExit("Remove large or binary files from the index")
        if name == b"web/runtime-v0.1.0.js":
            # Inspect the actual bytes, not random sequences in their Base64 encoding.
            adapter = git("cat-file", "blob", ":clients/runtime.js")
            match = re.search(rb'atob\("([A-Za-z0-9+/=]+)"\)', content)
            if not match or content != adapter.replace(b"__WASM_BYTES__", match[1]):
                raise SystemExit("Expected the generated browser adapter")
            module = base64.b64decode(match[1], validate=True)
            if not module.startswith(b"\0asm\1\0\0\0") or SENSITIVE.search(module):
                raise SystemExit("Invalid or sensitive data in the embedded WASM module")
            content = adapter
        if SENSITIVE.search(content):
            raise SystemExit("Remove sensitive data from the staged text")


def metadata():
    scan(False)
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pr = event.get("pull_request")
    code = True
    if pr:
        head = pr["head"]["ref"]
        if pr["draft"]:
            raise SystemExit("Draft PRs are not accepted. Publish only when ready for review.")
        check(head, "ref")
        check(pr["title"], "title")
        check("\n".join([pr["title"], pr["body"] or "", head, pr["base"]["ref"],
                         *[item["name"] for item in pr["labels"]]]), "metadata")
        base, tip = pr["base"]["sha"], pr["head"]["sha"]
        for rev in (base, tip):
            if not re.fullmatch("[a-f0-9]{40}", rev):
                raise SystemExit("Unexpected pull request revision")
        for message in git("log", "--format=%B%x00", base + ".." + tip).decode().split("\0"):
            check(message, "commit")
        paths = git("diff", "--no-renames", "--name-only", "-z", base+"..."+tip).split(b"\0")
        code = any(path and not path.lower().endswith((b".md", b".txt")) for path in paths)
    with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
        print("code=" + str(code).lower(), file=stream)


def checkpoint():
    options = POLICY["checkpoint"]
    if not options["enabled"]:
        raise SystemExit("Enable checkpoint explicitly in the reviewed policy first")
    seconds, lines, minutes = (options[key] for key in ("seconds", "changed_lines", "max_minutes"))
    if not (60 <= seconds <= 86400 and 1 <= lines <= 10000 and 1 <= minutes <= 240):
        raise SystemExit("Invalid checkpoint thresholds")
    branch = git("branch", "--show-current").decode().strip()
    if not branch.startswith("agent/"):
        raise SystemExit("Checkpoints are limited to agent/ branches")
    end = time.monotonic() + 60 * minutes
    while time.monotonic() < end:
        if git("branch", "--show-current").decode().strip() != branch:
            raise SystemExit("Branch changed")
        count = sum(int(n) for row in git("diff", "--cached", "--numstat").splitlines()
                    for n in row.split(b"\t")[:2] if n.isdigit())
        age = time.time() - int(git("log", "-1", "--format=%ct"))
        if count and (count >= lines or age >= seconds):
            scan(True)
            subprocess.run(["git", "commit", "-m", "Checkpoint staged workflow changes"], check=True)
        time.sleep(15)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "commit":
        check(Path(sys.argv[2]).read_text(), "commit")
    elif mode == "ci":
        metadata()
    elif mode == "checkpoint":
        checkpoint()
    elif mode in ("tree", "staged"):
        scan(mode == "staged")
    else:
        raise SystemExit("Unknown policy operation")
