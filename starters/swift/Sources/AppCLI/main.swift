import Application
import Foundation

let environment = ProcessInfo.processInfo.environment
let home = FileManager.default.homeDirectoryForCurrentUser
let dataHome = environment["XDG_DATA_HOME"] ?? home.appendingPathComponent(".local/share").path
let directory = URL(fileURLWithPath: environment["APP_DATA"] ?? "\(dataHome)/\(applicationName)")
let usage = "Usage: \(applicationName) [status | db-init | mcp | serve]"

func writeJSON(_ value: [String: Any]) throws {
  var data = try JSONSerialization.data(withJSONObject: value)
  data.append(0x0a)
  try FileHandle.standardOutput.write(contentsOf: data)
}

func fail(_ message: String, code: Int32) -> Never {
  FileHandle.standardError.write(Data((message + "\n").utf8))
  exit(code)
}

guard CommandLine.arguments.count <= 2 else { fail(usage, code: 2) }
do {
  switch CommandLine.arguments.dropFirst().first ?? "status" {
  case "status":
    try writeJSON(status())
  case "db-init":
    let file = try initializeDatabase(in: directory)
    try writeJSON(["database": file.path])
  case "mcp":
    try runMCP()
  case "serve":
    try serve(
      socket: environment["APP_SOCKET"] ?? directory.appendingPathComponent("app.sock").path)
  case "-h", "--help":
    print(usage)
  default:
    fail(usage, code: 2)
  }
} catch {
  fail("\(applicationName): \(error.localizedDescription)", code: 1)
}
