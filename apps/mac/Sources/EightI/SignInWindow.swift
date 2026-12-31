import AppKit
import AuthenticationServices

/// The system's window for a sign-in page, which the App Store build uses instead of the
/// browser. The answer goes to the port of the node program. That sends the window on to
/// an address of the app, and the address only means that the window can close.
@MainActor
final class SignInWindow: NSObject, ASWebAuthenticationPresentationContextProviding {
    static let scheme = "fyi.8i.mac"
    private var session: ASWebAuthenticationSession?
    var isOpen: Bool { session != nil }

    /// `ended` hears when the person closes the window, with an empty text, or why it did
    /// not open. It hears nothing after the sign-in or after `close`.
    func open(_ url: URL, ended: @escaping @MainActor (String) -> Void) {
        close()
        var this: ASWebAuthenticationSession?
        let made = ASWebAuthenticationSession(url: url, callbackURLScheme: Self.scheme) { [weak self] _, error in
            DispatchQueue.main.async {
                guard let self, let mine = this, self.session === mine else { return }
                this = nil
                self.session = nil
                guard let error else { return }
                ended((error as? ASWebAuthenticationSessionError)?.code == .canceledLogin ? "" : "打不开登录窗口，请重试。")
            }
        }
        this = made
        session = made
        made.presentationContextProvider = self
        if !made.start(), session === made {
            session = nil
            ended("打不开登录窗口，请重试。")
        }
    }

    func close() {
        let old = session
        session = nil
        old?.cancel()
    }

    func presentationAnchor(for _: ASWebAuthenticationSession) -> ASPresentationAnchor {
        NSApp.keyWindow ?? NSApp.mainWindow ?? NSApp.windows.first { $0.isVisible && $0.canBecomeMain } ?? ASPresentationAnchor()
    }
}
