import Foundation

// Add new actions here. The CLI, HTTP, MCP and native clients share this module.
public let applicationName = "quiet-otter"

public func status() -> [String: Any] {
  ["name": applicationName, "ready": true]
}
