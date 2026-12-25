import { chmodSync, mkdirSync, readFileSync } from "node:fs";
import { createServer } from "node:http";
import { dirname, join } from "node:path";
import { status } from "./app.ts";

const assets = new Map<string, [string, string]>([
  ["/index.html", ["web/index.html", "text/html; charset=utf-8"]],
  ["/app.js", ["web/app.js", "text/javascript; charset=utf-8"]],
  ["/style.css", ["web/style.css", "text/css; charset=utf-8"]],
  ["/app.wasm", ["web/app.wasm", "application/wasm"]],
  ["/openapi.json", ["openapi.json", "application/json"]],
]);

export function serve(socket: string) {
  mkdirSync(dirname(socket), { recursive: true, mode: 0o700 });
  const server = createServer((request, response) => {
    const path = request.url?.split("?")[0];
    if (request.method !== "GET" || !path) {
      response.writeHead(405, { Allow: "GET" }).end();
      return;
    }
    if (path === "/api/status") {
      response.writeHead(200, { "Content-Type": "application/json" });
      response.end(JSON.stringify(status()));
      return;
    }
    const route = path === "/" || path === "/app" ? "/index.html" : path.replace(/^\/web\//, "/");
    const asset = assets.get(route);
    if (!asset) {
      response.writeHead(404).end();
      return;
    }
    try {
      const body = readFileSync(join(import.meta.dirname, "..", asset[0]));
      response.writeHead(200, { "Content-Type": asset[1] }).end(body);
    } catch {
      response.writeHead(500).end("Missing web asset");
    }
  });
  server.on("error", (error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
  server.listen({ path: socket }, () => chmodSync(socket, 0o600));
  process.once("SIGINT", () => server.close());
  process.once("SIGTERM", () => server.close());
}
