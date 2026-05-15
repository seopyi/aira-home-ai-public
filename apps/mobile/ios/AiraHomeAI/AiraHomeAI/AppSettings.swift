import Foundation
import Combine

class AppSettings: ObservableObject {
    static let shared = AppSettings()

    private let defaults = UserDefaults.standard
    private let serverUrlKey = "aria_server_url"
    private let userIdKey    = "aria_user_id"
    static let defaultServerUrl = "http://localhost:8000/"

    @Published private(set) var serverUrl: String
    @Published private(set) var userId: String

    private init() {
        self.serverUrl = defaults.string(forKey: "aria_server_url") ?? AppSettings.defaultServerUrl
        self.userId    = defaults.string(forKey: "aria_user_id")    ?? "default"
    }

    func updateServerUrl(_ raw: String) {
        let normalized = Self.normalize(raw)
        serverUrl = normalized
        defaults.set(normalized, forKey: serverUrlKey)
    }

    func updateUserId(_ raw: String) {
        let cleaned = raw.trimmingCharacters(in: .whitespaces)
        userId = cleaned.isEmpty ? "default" : cleaned
        defaults.set(userId, forKey: userIdKey)
    }

    func resetToDefault() {
        serverUrl = Self.defaultServerUrl
        defaults.removeObject(forKey: serverUrlKey)
    }

    static func normalize(_ raw: String) -> String {
        var s = raw.trimmingCharacters(in: .whitespaces)
        if !s.hasPrefix("http://") && !s.hasPrefix("https://") {
            s = "http://" + s
        }
        if !s.hasSuffix("/") { s += "/" }
        return s
    }

    static func isLocalhost(_ raw: String) -> Bool {
        guard let host = URL(string: normalize(raw))?.host?.lowercased() else { return false }
        return host == "localhost" || host == "127.0.0.1" || host == "::1"
    }
}
