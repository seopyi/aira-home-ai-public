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
        if !lowercased.contains("://") {
            let candidate = URLComponents(string: "http://" + s)?.host?.lowercased() ?? ""
            s = (isLocalServerHost(candidate) ? "http://" : "https://") + s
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
              scheme == "https" || isLocalServerHost(host),
              components.port.map({ (1...65535).contains($0) }) ?? true,
              components.user == nil, components.password == nil,
              components.query == nil,
              components.fragment == nil else { return false }
        return true
    }

    // Plain HTTP is reserved for a direct home LAN or simulator connection.
    static func isLocalServerHost(_ raw: String) -> Bool {
        let host = raw.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        if host == "localhost" || host == "::1" || host.hasSuffix(".local") { return true }
        if host.contains(":") {
            guard let first = host.split(separator: ":").first.flatMap({ UInt16($0, radix: 16) }) else { return false }
            return (0xfc00...0xfdff).contains(first) || (0xfe80...0xfebf).contains(first)
        }
        let parts = host.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 4,
              parts.allSatisfy({ !$0.isEmpty && $0.allSatisfy({ $0.isASCII && $0.isNumber }) }),
              parts.compactMap({ Int($0) }).count == 4 else { return false }
        let octets = parts.compactMap { Int($0) }
        guard octets.allSatisfy({ (0...255).contains($0) }) else { return false }
        return octets[0] == 10 || octets[0] == 127
            || (octets[0] == 172 && (16...31).contains(octets[1]))
            || (octets[0] == 192 && octets[1] == 168)
            || (octets[0] == 169 && octets[1] == 254)
    }

    static func isLocalhost(_ raw: String) -> Bool {
        guard let host = URL(string: normalize(raw))?.host?.lowercased() else { return false }
        return host == "localhost" || host == "127.0.0.1" || host == "::1" || host == "[::1]"
    }
}
