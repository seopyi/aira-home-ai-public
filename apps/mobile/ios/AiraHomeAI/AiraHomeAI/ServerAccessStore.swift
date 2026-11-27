import Foundation
import Security

extension Notification.Name { static let ariaConnectionChanged = Notification.Name("aria.connectionChanged") }

struct ServerAccessCredentials: Codable {
    let origin: String
    let clientId: String
    let clientSecret: String

    static func origin(for address: String) -> String? {
        guard let url = URL(string: address), url.scheme?.lowercased() == "https",
              let host = url.host?.lowercased(), !host.isEmpty,
              (1...65535).contains(url.port ?? 443),
              url.user == nil, url.password == nil else { return nil }
        return "https://\(host):\(url.port ?? 443)"
    }

    func authorize(_ request: inout URLRequest) {
        guard let address = request.url?.absoluteString,
              Self.origin(for: address) == origin else { return }
        request.setValue(clientId, forHTTPHeaderField: "CF-Access-Client-Id")
        request.setValue(clientSecret, forHTTPHeaderField: "CF-Access-Client-Secret")
    }
}

struct ServerConnectionFile: Decodable {
    let origin: String
    let clientId: String
    let clientSecret: String

    enum CodingKeys: String, CodingKey {
        case origin
        case clientId = "client_id"
        case clientSecret = "client_secret"
    }

    func validatedAddress() throws -> String {
        guard let components = URLComponents(string: origin),
              components.path.isEmpty || components.path == "/",
              components.query == nil, components.fragment == nil,
              ServerAccessCredentials.origin(for: origin) != nil else {
            throw AriaError.serverError("연결 파일의 HTTPS 서버 주소를 확인해 주세요.")
        }
        try ServerAccessStore.validate(clientId: clientId, clientSecret: clientSecret)
        return AppSettings.normalize(origin)
    }
}

enum ServerAccessStore {
    private static let service = "ai.aria.server-access"

    private static func query(_ origin: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service, kSecAttrAccount as String: origin]
    }

    static func load(for address: String) -> ServerAccessCredentials? {
        guard let origin = ServerAccessCredentials.origin(for: address) else { return nil }
        var request = query(origin)
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data else { return nil }
        return try? JSONDecoder().decode(ServerAccessCredentials.self, from: data)
    }

    static func save(for address: String, clientId: String, clientSecret: String) throws {
        try validate(clientId: clientId, clientSecret: clientSecret)
        guard let origin = ServerAccessCredentials.origin(for: address) else {
            throw AriaError.serverError("외부 연결 키는 HTTPS 서버 주소에만 저장할 수 있어요.")
        }
        let credentials = ServerAccessCredentials(origin: origin, clientId: clientId, clientSecret: clientSecret)
        let data = try JSONEncoder().encode(credentials)
        let attributes: [String: Any] = [kSecValueData as String: data,
                                        kSecAttrAccessible as String: kSecAttrAccessibleWhenUnlockedThisDeviceOnly]
        var status = SecItemUpdate(query(origin) as CFDictionary, attributes as CFDictionary)
        if status == errSecItemNotFound {
            status = SecItemAdd(query(origin).merging(attributes) { _, new in new } as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw AriaError.serverError("연결 키를 안전하게 저장하지 못했어요.") }
        NotificationCenter.default.post(name: .ariaConnectionChanged, object: nil)
    }

    static func validate(clientId: String, clientSecret: String) throws {
        for value in [clientId, clientSecret] {
            guard !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                  value.utf8.count <= 4096,
                  value.utf8.allSatisfy({ (0x21...0x7e).contains($0) }) else {
                throw AriaError.serverError("Client ID와 Secret을 빠짐없이 확인해 주세요.")
            }
        }
    }

    static func remove(for address: String) throws {
        guard let origin = ServerAccessCredentials.origin(for: address) else { return }
        let status = SecItemDelete(query(origin) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw AriaError.serverError("연결 키를 삭제하지 못했어요.")
        }
        NotificationCenter.default.post(name: .ariaConnectionChanged, object: nil)
    }
}

// API endpoints have fixed URLs. Reject redirects so connection keys never
// follow an Access login redirect or a redirect to a different server.
private final class ServerRedirectDelegate: NSObject, URLSessionTaskDelegate {
    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask,
                               willPerformHTTPRedirection response: HTTPURLResponse,
                               newRequest request: URLRequest,
                               completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

func makeServerSession(configuration: URLSessionConfiguration) -> URLSession {
    URLSession(configuration: configuration, delegate: ServerRedirectDelegate(), delegateQueue: nil)
}
