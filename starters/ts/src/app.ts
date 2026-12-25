import { mkdirSync } from "node:fs";
import { join } from "node:path";

// Add application operations here so the CLI, HTTP and MCP adapters can share them.
export function status() {
  return { name: "quiet-otter", ready: true };
}

export async function initDb(directory: string) {
  const { DatabaseSync } = await import("node:sqlite");
  mkdirSync(directory, { recursive: true, mode: 0o700 });
  const database = join(directory, "app.db");
  const db = new DatabaseSync(database, { timeout: 5000 });
  try {
    db.exec("BEGIN IMMEDIATE");
    const version = db.prepare("PRAGMA user_version").get()?.user_version;
    if (version === 0) {
      // Add schema migrations here, before advancing the version.
      db.exec("PRAGMA user_version = 1");
    } else if (version !== 1) {
      throw new Error("This database requires a newer version of the app");
    }
    db.exec("COMMIT");
    return { database };
  } finally {
    db.close();
  }
}
