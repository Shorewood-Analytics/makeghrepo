import Application
import Foundation

private typealias Object = [String: Any]

private func response(to data: Data) throws -> Object? {
  var reply: Object = ["jsonrpc": "2.0", "id": NSNull()]
  func error(_ code: Int, _ message: String) -> Object {
    reply["error"] = ["code": code, "message": message]
    return reply
  }
  guard let message = try? JSONSerialization.jsonObject(with: data, options: .fragmentsAllowed)
  else {
    return error(-32700, "Parse error")
  }
  guard let request = message as? Object, request["jsonrpc"] as? String == "2.0" else {
    return error(-32600, "Invalid request")
  }
  guard let id = request["id"] else { return nil }  // Notifications have no reply.
  reply["id"] = id
  guard let params = (request["params"] ?? Object()) as? Object else {
    return error(-32602, "Invalid params")
  }
  switch request["method"] as? String {
  case "initialize":
    let versions = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
    let requested = params["protocolVersion"] as? String ?? ""
    reply["result"] = [
      "protocolVersion": versions.contains(requested) ? requested : versions[0],
      "capabilities": ["tools": Object()],
      "serverInfo": ["name": applicationName, "version": "0.1.0"],
    ]
  case "ping":
    reply["result"] = Object()
  case "tools/list":
    let schema: Object = ["type": "object", "properties": Object(), "additionalProperties": false]
    let tool: Object = [
      "name": "app_status", "description": "Report the application status", "inputSchema": schema,
    ]
    reply["result"] = ["tools": [tool]]
  case "tools/call":
    guard params["name"] as? String == "app_status",
      let arguments = (params["arguments"] ?? Object()) as? Object, arguments.isEmpty
    else {
      return error(-32602, "Unknown tool or invalid arguments")
    }
    let state = try JSONSerialization.data(withJSONObject: status())
    reply["result"] = [
      "content": [["type": "text", "text": String(decoding: state, as: UTF8.self)]]
    ]
  default:
    return error(-32601, "Method not found")
  }
  return reply
}

func runMCP() throws {
  while let line = readLine() {
    if let reply = try response(to: Data(line.utf8)) {
      try writeJSON(reply)
    }
  }
}
