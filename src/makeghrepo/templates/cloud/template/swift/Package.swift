// swift-tools-version: 6.0
import PackageDescription
let package = Package(
    name: "Workflow",
    platforms: [.macOS(.v13)],
    products: [
        .library(name: "WorkflowClient", targets: ["WorkflowClient"]),
        .executable(name: "workflow-swift", targets: ["Command"])
    ],
    targets: [
        .target(name: "WorkflowClient"),
        .executableTarget(name: "Command", dependencies: ["WorkflowClient"]),
        .testTarget(name: "WorkflowTests", dependencies: ["WorkflowClient"])
    ]
)
