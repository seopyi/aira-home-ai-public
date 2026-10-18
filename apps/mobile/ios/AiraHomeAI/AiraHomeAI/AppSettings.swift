import Foundation
import Combine

class AppSettings: ObservableObject {
    static let shared = AppSettings()

    private let defaults = UserDefaults.standard
    private let serverUrlKey = "aria_server_url"
    private let userIdKey    = "aria_user_id"
    private let displayNameKey = "aria_display_name"
    private let sleepBriefingKey = "aria_sleep_briefing_enabled"
    private let hapticResponseKey = "aria_haptic_response_enabled"
    static let defaultServerUrl = "https://aria.hoseop.dev/"

    var connectionScope: String { serverUrl + "\n" + userId }

    @Published private(set) var serverUrl: String
    @Published private(set) var userId: String
    @Published private(set) var displayName: String
    @Published private(set) var sleepBriefingEnabled: Bool
    @Published private(set) var hapticResponseEnabled: Bool

    private init() {
        self.serverUrl = defaults.string(forKey: serverUrlKey) ?? AppSettings.defaultServerUrl
        self.userId = defaults.string(forKey: userIdKey) ?? "default"
        self.displayName = defaults.string(forKey: displayNameKey) ?? "사용자"
        self.sleepBriefingEnabled = defaults.object(forKey: sleepBriefingKey) as? Bool ?? true
        self.hapticResponseEnabled = defaults.object(forKey: hapticResponseKey) as? Bool ?? true
    }

    func updateServerUrl(_ raw: String) {
        let normalized = Self.normalize(raw)
        serverUrl = normalized
        defaults.set(normalized, forKey: serverUrlKey)
    }

    func updateUserId(_ raw: String) {
        let cleaned = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        userId = cleaned.isEmpty ? "default" : cleaned
        defaults.set(userId, forKey: userIdKey)
    }

    func updateDisplayName(_ raw: String) {
        let cleaned = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        displayName = cleaned.isEmpty ? "사용자" : String(cleaned.prefix(24))
        defaults.set(displayName, forKey: displayNameKey)
    }

    func updateSleepBriefingEnabled(_ enabled: Bool) {
        sleepBriefingEnabled = enabled
        defaults.set(enabled, forKey: sleepBriefingKey)
    }

    func updateHapticResponseEnabled(_ enabled: Bool) {
        hapticResponseEnabled = enabled
        defaults.set(enabled, forKey: hapticResponseKey)
    }

    func resetToDefault() {
        serverUrl = Self.defaultServerUrl
        defaults.removeObject(forKey: serverUrlKey)
    }

    static func normalize(_ raw: String) -> String {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.isEmpty { return defaultServerUrl }
        let lowercased = s.lowercased()
        if !lowercased.hasPrefix("http://") && !lowercased.hasPrefix("https://") {
            let candidate = URLComponents(string: "http://" + s)?.host?.lowercased() ?? ""
            let local = candidate == "localhost" || candidate == "::1" || candidate.contains(":") || candidate.hasSuffix(".local") || candidate.range(of: #"^\d{1,3}(\.\d{1,3}){3}$"#, options: .regularExpression) != nil
            s = (local ? "http://" : "https://") + s
        }
        guard var components = URLComponents(string: s) else {
            return s.hasSuffix("/") ? s : s + "/"
        }
        components.path = "/"
        components.query = nil
        components.fragment = nil
        let normalized = components.url?.absoluteString ?? s
        return normalized.hasSuffix("/") ? normalized : normalized + "/"
    }

    static func isValidServerURL(_ raw: String) -> Bool {
        guard let components = URLComponents(string: normalize(raw)),
              let scheme = components.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              let host = components.host,
              !host.isEmpty,
              components.user == nil, components.password == nil,
              components.query == nil,
              components.fragment == nil else { return false }
        return true
    }

    static func isLocalhost(_ raw: String) -> Bool {
        guard let host = URL(string: normalize(raw))?.host?.lowercased() else { return false }
        return host == "localhost" || host == "127.0.0.1" || host == "::1"
    }
}
