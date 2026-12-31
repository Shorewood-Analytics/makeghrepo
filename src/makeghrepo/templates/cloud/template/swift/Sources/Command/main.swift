import Foundation
import WorkflowClient

guard let binary = ProcessInfo.processInfo.environment["WORKFLOW_BIN"],
      let text = readLine() else { exit(2) }
let result = try WorkflowClient.measure(text, binary: binary)
FileHandle.standardOutput.write(try JSONEncoder().encode(result))
