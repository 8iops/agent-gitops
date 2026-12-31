import SwiftUI

// Sparkle is only in the website build (bundle.sh). The App Store updates its own build, and
// `swift test` has no bundle to update.
#if canImport(Sparkle) && !STORE
import Sparkle

@MainActor
private final class Updates: ObservableObject {
    static let shared = Updates()
    @Published private(set) var ready = false
    private let controller = SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: nil, userDriverDelegate: nil)

    private init() { controller.updater.publisher(for: \.canCheckForUpdates).assign(to: &$ready) }

    func check() {
        // The menu bar item also works while another app is in front.
        NSApp.activate(ignoringOtherApps: true)
        controller.checkForUpdates(nil)
    }
}

struct UpdateButton: View {
    @ObservedObject private var updates = Updates.shared
    /// From here on Sparkle looks once a day by itself.
    @MainActor static func start() { _ = Updates.shared }
    var body: some View { Button("检查更新…") { updates.check() }.disabled(!updates.ready) }
}
#else
struct UpdateButton: View {
    @MainActor static func start() {}
    var body: some View { EmptyView() }
}
#endif
