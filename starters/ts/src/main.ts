#!/usr/bin/env node
import { homedir } from "node:os";
import { join } from "node:path";
import { initDb, status } from "./app.ts";
import { runMcp } from "./mcp.ts";
import { serve } from "./web.ts";

const base = process.env.XDG_DATA_HOME || join(homedir(), ".local/share");
const data = process.env.APP_DATA || join(base, "quiet-otter");
const usage = "Usage: quiet-otter [status|db-init|mcp|serve]";

async function main() {
  if (process.argv.length > 3) throw new Error(usage);
  switch (process.argv[2] ?? "status") {
    case "status":
      console.log(JSON.stringify(status()));
      break;
    case "db-init":
      console.log(JSON.stringify(await initDb(data)));
      break;
    case "mcp":
      await runMcp();
      break;
    case "serve":
      serve(process.env.APP_SOCKET ?? join(data, "app.sock"));
      break;
    case "--help":
    case "-h":
      console.log(usage);
      break;
    default:
      throw new Error(usage);
  }
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
