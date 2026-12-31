"""Validate or register a reference. Never read a secret or copy it into Git."""

import argparse
import getpass
import json
import os
import re
import stat
import sys
from pathlib import Path

REFERENCES = Path(__file__).resolve().with_name("references.json")


def validate(provider, ref):
    if not ref:
        raise SystemExit("Missing api_key_ref. Run python3 ops/reference.py --register file.")
    if provider == "op":
        if not re.fullmatch(r"op://[\w .-]+/[\w .-]+/[\w .-]+", ref):
            raise SystemExit("Expected an existing op://vault/item/field reference.")
        return
    if provider != "file":
        raise SystemExit("Unknown provider. Choose file or op.")
    path = Path(ref)
    try:
        if (not path.is_absolute() or path.resolve() != path
                or REFERENCES.parent.parent in path.parents):
            raise SystemExit("Use an absolute file outside this checkout without symlinks.")
        meta = path.stat()
    except (OSError, ValueError, RuntimeError):
        raise SystemExit("The referenced file is missing or inaccessible.") from None
    if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
            or stat.S_IMODE(meta.st_mode) not in (0o400, 0o600) or not meta.st_size):
        raise SystemExit("Use your own nonempty regular file with mode 0400 or 0600.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", choices=("file","op"))
    args = parser.parse_args()
    record = json.loads(REFERENCES.read_text())
    if args.register:
        if not sys.stdin.isatty():
            raise SystemExit("Use an interactive terminal to register a reference.")
        record.update(provider=args.register,
                      api_key_ref=getpass.getpass("Reference only, never the secret value: "))
    validate(record["provider"], record["api_key_ref"])
    if args.register:
        REFERENCES.write_text(json.dumps(record, indent=2)+"\n")
    print("Reference format verified. No secret value was read or stored.")


if __name__ == "__main__":
    main()
