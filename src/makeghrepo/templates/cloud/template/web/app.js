// Use await Workflow.measure({text}) anywhere after the prebuilt runtime script.
const field = document.querySelector("textarea");
const output = document.querySelector("output");

document.querySelector("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const { characters, words } = await Workflow.measure({ text: field.value });
    output.textContent = characters + " characters · " + words + " words";
    void draw(characters);
  } catch (error) {
    output.textContent = error instanceof RangeError
      ? "Use at most 1,024 characters."
      : "The local WebAssembly library is unavailable. Check the runtime file.";
  }
});

// The indicator is optional. Controls and results always use native HTML.
let generation = 0;
async function draw(width) {
  const current = ++generation;
  const track = document.querySelector(".track");
  const canvas = () => track.firstElementChild.cloneNode(false);
  let bar = canvas();
  try {
    if (!navigator.gpu || !window.isSecureContext) throw new Error();
    const adapter = await navigator.gpu.requestAdapter();
    const device = await adapter.requestDevice();
    try {
      const gpu = bar.getContext("webgpu");
      gpu.configure({ device, format: navigator.gpu.getPreferredCanvasFormat() });
      const encoder = device.createCommandEncoder();
      const pass = encoder.beginRenderPass({ colorAttachments: [{
        view: gpu.getCurrentTexture().createView(), loadOp: "clear", storeOp: "store",
        clearValue: { r: 0.1, g: 0.65, b: 0.5, a: 1 }
      }] });
      pass.end();
      device.queue.submit([encoder.finish()]);
      await device.queue.onSubmittedWorkDone();
      bar.dataset.renderer = "webgpu";
    } finally {
      device.destroy();
    }
  } catch {
    bar = canvas();
    const gl = bar.getContext("webgl2");
    if (gl && !gl.isContextLost()) {
      gl.clearColor(0.1, 0.65, 0.5, 1);
      gl.clear(gl.COLOR_BUFFER_BIT);
      bar.dataset.renderer = "webgl2";
    } else {
      bar = canvas();
      const ctx = bar.getContext("2d");
      if (!ctx) return;
      ctx.fillStyle = "#1aa680";
      ctx.fillRect(0, 0, bar.width, bar.height);
      bar.dataset.renderer = "canvas";
    }
  }
  if (generation === current) {
    bar.style.width = width / 1024 * 100 + "%";
    track.replaceChildren(bar);
  }
}
