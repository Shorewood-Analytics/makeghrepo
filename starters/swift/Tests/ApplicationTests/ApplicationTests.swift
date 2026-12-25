import Foundation
import XCTest

@testable import Application

final class ApplicationTests: XCTestCase {
  func testStatus() {
    XCTAssertEqual(status()["name"] as? String, "quiet-otter")
    XCTAssertEqual(status()["ready"] as? Bool, true)
  }

  func testDatabaseInitializationIsRepeatable() throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: root) }
    let path = try initializeDatabase(in: root)
    XCTAssertEqual(path.lastPathComponent, "app.db")
    XCTAssertTrue(FileManager.default.fileExists(atPath: path.path))
    XCTAssertEqual(try initializeDatabase(in: root), path)
  }
}
