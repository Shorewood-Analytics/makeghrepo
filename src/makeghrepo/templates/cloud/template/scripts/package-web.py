"""Embed the compiled module so the starter can open directly from disk."""

import base64
from pathlib import Path

module = Path("target/wasm32-unknown-unknown/release/workflow_core.wasm").read_bytes()
if not module.startswith(b"\x00asm\x01\x00\x00\x00") or len(module) > 700_000:
    raise SystemExit("Invalid or oversized WebAssembly module")
source = Path("clients/runtime.js").read_text()
bundle = source.replace("__WASM_BYTES__", base64.b64encode(module).decode("ascii"))
Path("web/runtime-v0.1.0.js").write_text(bundle)
