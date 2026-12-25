import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { initDb, status } from "../src/app.ts";
import { respond } from "../src/mcp.ts";

test("database migration is repeatable", async (t) => {
  const directory = mkdtempSync(join(tmpdir(), "app-"));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const { database } = await initDb(directory);
  await initDb(directory);
  const db = new DatabaseSync(database);
  t.after(() => db.close());
  assert.equal(db.prepare("PRAGMA user_version").get().user_version, 1);
});

test("MCP exposes status and rejects unknown tools", () => {
  const request = { jsonrpc: "2.0", id: 1, method: "tools/call" };
  const reply = respond({ ...request, params: { name: "app_status" } });
  assert.deepEqual(JSON.parse(reply.result.content[0].text), status());
  const error = respond({ ...request, params: { name: "missing" } });
  assert.equal(error.error.code, -32602);
});
