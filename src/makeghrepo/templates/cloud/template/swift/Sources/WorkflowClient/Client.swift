import Foundation

public struct Measurement: Codable, Equatable {
    public let characters: Int
    public let words: Int
}

public enum ClientError: Error { case invalidCommand, failed }

public func measure(_ text: String, binary: String) throws -> Measurement {
    guard binary.hasPrefix("/"), text.unicodeScalars.count <= 1024 else { throw ClientError.invalidCommand }
    let process = Process()
    let input = Pipe()
    let output = Pipe()
    process.executableURL = URL(fileURLWithPath: binary)
    process.arguments = ["measure"]
    process.standardInput = input
    process.standardOutput = output
    let payload = try JSONEncoder().encode(["text": text])
    try process.run()
    try input.fileHandleForWriting.write(contentsOf: payload)
    try input.fileHandleForWriting.close()
    let result = output.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { throw ClientError.failed }
    return try JSONDecoder().decode(Measurement.self, from: result)
}
