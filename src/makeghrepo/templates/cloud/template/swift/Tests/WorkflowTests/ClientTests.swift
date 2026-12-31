import Foundation
import XCTest
import WorkflowClient

final class ClientTests: XCTestCase {
    func testCommand() throws {
        let binary = try XCTUnwrap(ProcessInfo.processInfo.environment["WORKFLOW_BIN"])
        let result = try WorkflowClient.measure("one 二", binary: binary)
        XCTAssertEqual(result.characters, 5)
        XCTAssertEqual(result.words, 2)
        XCTAssertThrowsError(try WorkflowClient.measure("", binary: "relative"))
    }
}
