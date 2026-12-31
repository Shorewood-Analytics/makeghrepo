"""Optional uv entry point. The same compiled release handles every invocation."""

import os
import sys
from pathlib import Path


def main():
    launcher = Path(__file__).with_name("install.sh")
    os.execv("/bin/sh", ["sh", str(launcher), "--run", *sys.argv[1:]])
