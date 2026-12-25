import CSQLite
import Foundation

public func initializeDatabase(in directory: URL) throws -> URL {
  try FileManager.default.createDirectory(
    at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
  let file = directory.appendingPathComponent("app.db")
  var db: OpaquePointer?
  let opened = sqlite3_open(file.path, &db)
  defer { sqlite3_close(db) }

  func error() -> NSError {
    NSError(
      domain: "SQLite", code: Int(sqlite3_errcode(db)),
      userInfo: [NSLocalizedDescriptionKey: String(cString: sqlite3_errmsg(db))])
  }
  func execute(_ sql: String) throws {
    guard sqlite3_exec(db, sql, nil, nil, nil) == SQLITE_OK else { throw error() }
  }

  guard opened == SQLITE_OK else { throw error() }
  sqlite3_busy_timeout(db, 5000)
  try execute("BEGIN IMMEDIATE")
  var statement: OpaquePointer?
  guard sqlite3_prepare_v2(db, "PRAGMA user_version", -1, &statement, nil) == SQLITE_OK else {
    throw error()
  }
  defer { sqlite3_finalize(statement) }
  guard sqlite3_step(statement) == SQLITE_ROW else { throw error() }
  let version = sqlite3_column_int(statement, 0)
  sqlite3_reset(statement)
  switch version {
  case 0:
    // Add schema migrations here, before advancing the version.
    try execute("PRAGMA user_version = 1")
  case 1:
    break
  default:
    throw NSError(
      domain: "Application", code: 1,
      userInfo: [
        NSLocalizedDescriptionKey: "This database needs a newer version of the app."
      ])
  }
  try execute("COMMIT")
  return file
}
