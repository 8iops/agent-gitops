import Foundation
import Security

/// Keeps the person's sign-in between starts. The Keychain gives it back only to an app
/// with the same signature, so a CLI that 8i runs cannot take it.
struct Vault {
    var read: () -> String
    /// An empty text removes it.
    var write: (String) -> Void

    /// Nil when nothing would protect the sign-in. Then it lasts until 8i quits.
    static let account: Vault? = {
        // An ad hoc signature changes with every build and names nobody.
        guard signedByATeam,
              // A test service or another node program must never get the real sign-in.
              !ProcessInfo.processInfo.environment.keys.contains(where: { $0.hasPrefix("EIGHTI_") })
        else { return nil }
        return Vault(read: load, write: store)
    }()

    private static var signedByATeam: Bool {
        var code: SecCode?, still: SecStaticCode?, found: CFDictionary?
        guard SecCodeCopySelf([], &code) == errSecSuccess, let code,
              SecCodeCopyStaticCode(code, [], &still) == errSecSuccess, let still,
              SecCodeCopySigningInformation(still, SecCSFlags(rawValue: kSecCSSigningInformation), &found) == errSecSuccess,
              let details = found as? [String: Any]
        else { return false }
        return details[kSecCodeInfoTeamIdentifier as String] is String
    }

    private static let item: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "fyi.8i.mac.account",
        kSecAttrAccount as String: "8i",
    ]
    private static func load() -> String {
        var query = item, found: CFTypeRef?
        query[kSecReturnData as String] = true
        guard SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess, let data = found as? Data else { return "" }
        return String(decoding: data, as: UTF8.self)
    }
    private static func store(_ secret: String) {
        guard !secret.isEmpty else { SecItemDelete(item as CFDictionary); return }
        let value: [String: Any] = [kSecValueData as String: Data(secret.utf8)]
        guard SecItemUpdate(item as CFDictionary, value as CFDictionary) == errSecItemNotFound else { return }
        var new = item.merging(value) { $1 }
        new[kSecAttrLabel as String] = "8i 云端账号"
        SecItemAdd(new as CFDictionary, nil)
    }
}
