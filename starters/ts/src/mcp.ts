import { createInterface } from "node:readline";
import { status } from "./app.ts";

const versions = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const statusTool = {
  name: "app_status",
  description: "Report the application status",
  inputSchema: { type: "object", properties: {}, additionalProperties: false },
};

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function respond(request: unknown) {
  if (!isObject(request) || request.jsonrpc !== "2.0") {
    return { jsonrpc: "2.0", id: null, error: { code: -32600, message: "Invalid request" } };
  }
  if (!("id" in request)) return;
  const reply = { jsonrpc: "2.0", id: request.id };
  const { method, params = {} } = request;
  if (!isObject(params)) {
    return { ...reply, error: { code: -32602, message: "Invalid params" } };
  }
  switch (method) {
    case "initialize": {
      const version = versions.find((v) => v === params.protocolVersion);
      return {
        ...reply,
        result: {
          protocolVersion: version ?? versions[0],
          capabilities: { tools: {} },
          serverInfo: { name: "quiet-otter", version: "0.1.0" },
        },
      };
    }
    case "ping":
      return { ...reply, result: {} };
    case "tools/list":
      return { ...reply, result: { tools: [statusTool] } };
    case "tools/call": {
      const { name, arguments: args = {} } = params;
      if (name !== statusTool.name || !isObject(args) || Object.keys(args).length) {
        return { ...reply, error: { code: -32602, message: "Unknown tool or invalid arguments" } };
      }
      const content = [{ type: "text", text: JSON.stringify(status()) }];
      return { ...reply, result: { content } };
    }
    default:
      return { ...reply, error: { code: -32601, message: "Method not found" } };
  }
}

export async function runMcp() {
  const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of input) {
    let request: unknown;
    try {
      request = JSON.parse(line);
    } catch {
      const error = { code: -32700, message: "Parse error" };
      console.log(JSON.stringify({ jsonrpc: "2.0", id: null, error }));
      continue;
    }
    const reply = respond(request);
    if (reply) console.log(JSON.stringify(reply));
  }
}
