import AppKit
import Application
@preconcurrency import ApplicationServices
import SwiftUI

@main
struct MenuBar: App {
  @State private var hasAccessibilityAccess = AXIsProcessTrusted()
  private let manager = FileManager.default
  private let gui = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent(".local/bin/makeghrepo-gui")

  private var account: URL? {
    guard let address = ProcessInfo.processInfo.environment["APP_WEB_URL"],
      var components = URLComponents(string: address),
      components.scheme == "https", components.host != nil,
      components.user == nil, components.password == nil
    else { return nil }
    components.fragment = "account"
    return components.url
  }

  var body: some Scene {
    MenuBarExtra(applicationName, systemImage: "square.grid.2x2") {
      Button("Open \(applicationName)") {
        let process = Process()
        process.executableURL = gui
        process.arguments = [applicationName, "--stdin"]
        let pipe = Pipe()
        process.standardInput = pipe
        do {
          let data = try JSONSerialization.data(withJSONObject: status())
          try process.run()
          defer { try? pipe.fileHandleForWriting.close() }
          try pipe.fileHandleForWriting.write(contentsOf: data)
        } catch {
          NSAlert(error: error).runModal()
        }
      }
      .disabled(!manager.isExecutableFile(atPath: gui.path))
      if let account {
        Button("Sign In…") { NSWorkspace.shared.open(account) }
      }
      Divider()
      Button(hasAccessibilityAccess ? "Accessibility Enabled" : "Request Accessibility Access…") {
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        hasAccessibilityAccess = AXIsProcessTrustedWithOptions([key: true] as CFDictionary)
      }
      .disabled(hasAccessibilityAccess)
      .onAppear { hasAccessibilityAccess = AXIsProcessTrusted() }
      Divider()
      Button("Quit \(applicationName)") { NSApp.terminate(nil) }
        .keyboardShortcut("q")
    }
  }
}
