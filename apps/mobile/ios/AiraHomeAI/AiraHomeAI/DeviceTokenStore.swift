import Foundation
import Security
#if canImport(UIKit)
import UIKit
#endif

/// 서버가 기기 등록 때 한 번만 돌려주는 ARIA 기기 토큰과 그 신분 정보.
///
/// Cloudflare Access 키가 "문 앞을 지나갈 자격"이라면 이 토큰은 "누구의 어떤 기기인가"를 말한다.
/// 토큰 문자열은 `description`·`debugDescription`·`Mirror`(print, dump, 디버거 요약) 어디에도 나오지 않는다.
struct DeviceCredential: Codable, Equatable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    static let tokenPrefix = "aria_dev_"

    let origin: String
    let token: String
    let deviceId: String
    let userId: String
    let deviceName: String
    let expiresAt: String?

    var description: String { "DeviceCredential(device: \(deviceId), user: \(userId), token: <redacted>)" }
    var debugDescription: String { description }
    var customMirror: Mirror {
        Mirror(self, children: ["origin": origin, "deviceId": deviceId, "userId": userId,
                                "deviceName": deviceName, "token": "<redacted>"])
    }

    /// 헤더에 넣어도 안전한 모양인지 본다 (접두어, 길이, 공백·제어 문자 없음).
    static func isWellFormed(_ token: String) -> Bool {
        token.hasPrefix(tokenPrefix)
            && token.utf8.count > tokenPrefix.utf8.count
            && token.utf8.count <= 512
            && token.utf8.allSatisfy { (0x21...0x7e).contains($0) }
    }

    /// 토큰을 발급한 서버(origin)로 가는 요청에만 `Authorization: Bearer`를 붙인다.
    func authorize(_ request: inout URLRequest) {
        guard let address = request.url?.absoluteString,
              DeviceTokenStore.origin(for: address) == origin else { return }
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    }
}

/// `POST /api/auth/register` 201 응답.
struct DeviceRegistration: Decodable, CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
    let deviceId: String
    let token: String
    let userId: String
    let scopes: [String]
    let role: String?
    let deviceName: String?
    let expiresAt: String?

    enum CodingKeys: String, CodingKey {
        case token, scopes, role
        case deviceId = "device_id"
        case userId = "user_id"
        case deviceName = "device_name"
        case expiresAt = "expires_at"
    }

    var description: String { "DeviceRegistration(device: \(deviceId), user: \(userId), token: <redacted>)" }
    var debugDescription: String { description }
    var customMirror: Mirror {
        Mirror(self, children: ["deviceId": deviceId, "userId": userId, "scopes": scopes, "token": "<redacted>"])
    }

    /// 응답을 해석하고 토큰 모양까지 확인한다. 실패해도 응답 본문(토큰)은 오류 문장에 넣지 않는다.
    static func parse(_ data: Data) throws -> DeviceRegistration {
        guard let registration = try? JSONDecoder().decode(DeviceRegistration.self, from: data),
              DeviceCredential.isWellFormed(registration.token),
              !registration.deviceId.isEmpty, !registration.userId.isEmpty else {
            throw AriaError.invalidResponse
        }
        return registration
    }
}

/// 기기 토큰을 키체인에 서버 origin별로 하나씩 둔다. UserDefaults에는 절대 두지 않는다.
struct DeviceTokenStore {
    nonisolated static let shared = DeviceTokenStore(service: "ai.aria.device-token")

    /// 키체인 항목의 service 이름. 테스트는 다른 이름을 써서 실제 앱 항목을 건드리지 않는다.
    let service: String

    /// `scheme://host:port`. HTTPS 또는 집 LAN·시뮬레이터용 로컬 HTTP만 받는다.
    static func origin(for address: String) -> String? {
        guard let url = URL(string: address),
              let scheme = url.scheme?.lowercased(),
              let host = url.host?.lowercased(), !host.isEmpty,
              url.user == nil, url.password == nil,
              scheme == "https" || (scheme == "http" && AppSettings.isLocalServerHost(host)) else { return nil }
        let port = url.port ?? (scheme == "https" ? 443 : 80)
        guard (1...65535).contains(port) else { return nil }
        return "\(scheme)://\(host):\(port)"
    }

    private func query(_ origin: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: origin]
    }

    func load(for address: String) -> DeviceCredential? {
        guard let origin = Self.origin(for: address) else { return nil }
        var request = query(origin)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data,
              let credential = try? JSONDecoder().decode(DeviceCredential.self, from: data),
              credential.origin == origin,
              DeviceCredential.isWellFormed(credential.token) else { return nil }
        return credential
    }

    @discardableResult
    func save(_ registration: DeviceRegistration, for address: String) throws -> DeviceCredential {
        guard let origin = Self.origin(for: address) else {
            throw AriaError.serverError("기기 토큰은 HTTPS 서버나 집 안 서버 주소에만 저장할 수 있어요.")
        }
        guard DeviceCredential.isWellFormed(registration.token) else { throw AriaError.invalidResponse }
        let credential = DeviceCredential(origin: origin, token: registration.token,
                                          deviceId: registration.deviceId, userId: registration.userId,
                                          deviceName: registration.deviceName ?? "", expiresAt: registration.expiresAt)
        let data = try JSONEncoder().encode(credential)
        // AfterFirstUnlock: 잠금 상태의 백그라운드 알림 새로고침도 토큰을 읽을 수 있어야 한다.
        // ThisDeviceOnly: 백업·새 기기 이전으로 토큰이 다른 기기에 복사되지 않게 한다 (토큰 = 이 기기의 신분).
        let attributes: [String: Any] = [kSecValueData as String: data,
                                         kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        var status = SecItemUpdate(query(origin) as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(query(origin).merging(attributes) { _, new in new } as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw AriaError.serverError("기기 토큰을 안전하게 저장하지 못했어요.") }
        NotificationCenter.default.post(name: .ariaConnectionChanged, object: nil)
        return credential
    }

    func remove(for address: String) throws {
        guard let origin = Self.origin(for: address) else { return }
        let status = SecItemDelete(query(origin) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw AriaError.serverError("기기 토큰을 삭제하지 못했어요.")
        }
        NotificationCenter.default.post(name: .ariaConnectionChanged, object: nil)
    }

    /// 등록 화면의 기본 기기 이름. 예: "iPhone (iPhone17,1)".
    static func defaultDeviceName() -> String {
        var info = utsname()
        uname(&info)
        let machine = withUnsafeBytes(of: &info.machine) { bytes in
            String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
        }
        let identifier = ProcessInfo.processInfo.environment["SIMULATOR_MODEL_IDENTIFIER"] ?? machine
        #if canImport(UIKit)
        let family = UIDevice.current.model
        #else
        let family = "Device"
        #endif
        return identifier.isEmpty ? family : "\(family) (\(identifier))"
    }
}
