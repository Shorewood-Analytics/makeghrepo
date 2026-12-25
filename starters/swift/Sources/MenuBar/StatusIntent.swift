import AppIntents
import Application
import Foundation

// For native Shortcuts discovery, add this source to a macOS app target in Xcode,
// link the local Application package product, then build and launch the app bundle.
// For the CLI-only install, use the command printed by `just shortcut`.
struct StatusIntent: AppIntent {
  static let title: LocalizedStringResource = "quiet-otter Status"

  func perform() async throws -> some IntentResult & ReturnsValue<String> {
    let data = try JSONSerialization.data(withJSONObject: status())
    return .result(value: String(decoding: data, as: UTF8.self))
  }
}
