// The cloud build embeds the versioned Rust module. No fetch, framework or server.
globalThis.Workflow = (() => {
  let ready;
  async function measure(input) {
    if (!input || typeof input.text !== "string" || Object.keys(input).length !== 1)
      throw new TypeError("Expected {text: string}");
    const text = input.text;
    if (Array.from(text).length > 1024) throw new RangeError("Use at most 1,024 characters.");
    ready ??= WebAssembly.instantiate(Uint8Array.from(atob("__WASM_BYTES__"), c => c.charCodeAt(0)), {});
    const core = (await ready).instance.exports;
    core.reset();
    for (const byte of new TextEncoder().encode(text)) core.append(byte);
    const length = core.measure();
    const bytes = Uint8Array.from({ length }, (_, i) => core.read_byte(i));
    return JSON.parse(new TextDecoder().decode(bytes));
  }
  return Object.freeze({ version: "0.1.0", measure });
})();
