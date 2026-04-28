import Foundation
import Combine

class AppSettings: ObservableObject {
    static let shared = AppSettings()

    private let defaults = UserDefaults.standard
    private let serverUrlKey = "aria_server_url"
    static let defaultServerUrl = "http://localhost:8000/"

    @Published private(set) var serverUrl: String

    private init() {
        self.serverUrl = defaults.string(forKey: "aria_server_url") ?? AppSettings.defaultServerUrl
    }

    func updateServerUrl(_ raw: String) {
        let normalized = Self.normalize(raw)
        serverUrl = normalized
        defaults.set(normalized, forKey: serverUrlKey)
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
}
