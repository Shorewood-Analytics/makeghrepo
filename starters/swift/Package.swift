// swift-tools-version: 6.1
import PackageDescription

let package = Package(
  name: "Application",
  platforms: [.macOS(.v13)],
  products: [
    .executable(name: "quiet-otter", targets: ["AppCLI"]),
    .library(name: "Application", targets: ["Application"]),
  ],
  dependencies: [
    .package(url: "https://github.com/apple/swift-nio.git", from: "2.86.2")
  ],
  targets: [
    .systemLibrary(
      name: "CSQLite",
      pkgConfig: "sqlite3",
      providers: [.apt(["libsqlite3-dev"]), .brew(["sqlite"])]
    ),
    .target(name: "Application", dependencies: ["CSQLite"]),
    .executableTarget(
      name: "AppCLI",
      dependencies: [
        "Application",
        .product(name: "NIOCore", package: "swift-nio"),
        .product(name: "NIOPosix", package: "swift-nio"),
        .product(name: "NIOHTTP1", package: "swift-nio"),
      ]
    ),
    .testTarget(name: "ApplicationTests", dependencies: ["Application"]),
  ]
)

#if os(macOS)
  package.products.append(.executable(name: "quiet-otter-menubar", targets: ["MenuBar"]))
  package.targets.append(.executableTarget(name: "MenuBar", dependencies: ["Application"]))
#endif
