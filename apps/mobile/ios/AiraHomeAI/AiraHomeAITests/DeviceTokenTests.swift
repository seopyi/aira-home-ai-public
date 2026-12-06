import Foundation
import Testing
@testable import AiraHomeAI

/// 기기 토큰 2단계: 등록 응답 해석, 요청 헤더 부착, 해제 시 키체인 정리.
/// 키체인은 테스트마다 다른 service 이름을 써서 실제 앱 항목과 다른 테스트를 건드리지 않는다.
@MainActor
struct DeviceTokenTests {
    private static let server = "https://device-token.test.example/"
    nonisolated private static let validToken = "aria_dev_" + String(repeating: "A", count: 43)

    private func makeStore() -> DeviceTokenStore {
        DeviceTokenStore(service: "ai.aria.device-token.tests.\(UUID().uuidString)")
    }

    private func makeSession() -> URLSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [DeviceAuthFixtureProtocol.self]
        return URLSession(configuration: configuration)
    }

    private func registration(token: String = validToken) throws -> DeviceRegistration {
        try DeviceRegistration.parse(Data("""
        {"device_id":"dev-1","token":"\(token)","user_id":"default","scopes":["events:read"],\
        "role":"user","device_name":"테스트 아이폰","expires_at":"2027-06-04T00:00:00+09:00"}
        """.utf8))
    }

    // MARK: 등록 응답

    @Test func registrationResponseParsesAndNeverPrintsToken() throws {
        let parsed = try registration()
        #expect(parsed.deviceId == "dev-1")
        #expect(parsed.userId == "default")
        #expect(parsed.scopes == ["events:read"])
        #expect(parsed.expiresAt == "2027-06-04T00:00:00+09:00")

        var dumped = ""
        dump(parsed, to: &dumped)
        for text in [String(describing: parsed), String(reflecting: parsed), dumped] {
            #expect(!text.contains(Self.validToken))
        }
    }

    @Test func registrationRejectsMalformedTokenOrBody() {
        for token in ["", "aria_dev_", "plain-token", "aria_dev_has space", "aria_dev_line\\nbreak"] {
            #expect(throws: AriaError.self) { try registration(token: token) }
        }
        #expect(throws: AriaError.self) { try DeviceRegistration.parse(Data(#"{"detail":"nope"}"#.utf8)) }
    }

    @Test func registerDeviceStoresTokenInKeychain() async throws {
        let store = makeStore()
        defer { try? store.remove(for: Self.server) }
        let api = AriaAPI(baseUrl: Self.server, userId: "default", session: makeSession(), deviceTokens: store)

        let credential = try await api.registerDevice(inviteCode: " ABCD-EFGH-JKMN-PQRS ", deviceName: "테스트 아이폰")

        #expect(credential.origin == "https://device-token.test.example:443")
        #expect(credential.deviceName == "테스트 아이폰")
        #expect(store.load(for: Self.server) == credential)
        #expect(!String(describing: credential).contains(credential.token))
    }

    @Test func registerFailureShowsServerSentenceAndStoresNothing() async throws {
        let store = makeStore()
        let api = AriaAPI(baseUrl: Self.server, userId: "default", session: makeSession(), deviceTokens: store)
        do {
            try await api.registerDevice(inviteCode: "USED-USED-USED-USED", deviceName: "테스트 아이폰")
            Issue.record("400인데 등록이 성공했어요.")
        } catch {
            #expect(error.localizedDescription == DeviceAuthFixtureProtocol.inviteFailure)
        }
        #expect(store.load(for: Self.server) == nil)
    }

    // MARK: 헤더

    @Test func requestsCarryBearerTokenAlongsideCloudflareKeys() async throws {
        let store = makeStore()
        defer { try? store.remove(for: Self.server) }
        try store.save(registration(), for: Self.server)
        try ServerAccessStore.save(for: Self.server, clientId: "cf-id", clientSecret: "cf-secret")
        defer { try? ServerAccessStore.remove(for: Self.server) }

        let echoed = try await AriaAPI(baseUrl: Self.server, userId: "default", session: makeSession(), deviceTokens: store).profile()

        #expect(echoed["authorization"] as? String == "Bearer \(Self.validToken)")
        #expect(echoed["cf_client_id"] as? String == "cf-id")
    }

    @Test func requestsWithoutTokenSendNoAuthorizationHeader() async throws {
        let echoed = try await AriaAPI(baseUrl: Self.server, userId: "default", session: makeSession(), deviceTokens: makeStore()).profile()
        #expect(echoed["authorization"] as? String == "")
    }

    @Test func tokenStaysOnTheServerThatIssuedIt() throws {
        let credential = DeviceCredential(origin: "https://aria.example.com:443", token: Self.validToken,
                                          deviceId: "dev-1", userId: "default", deviceName: "아이폰", expiresAt: nil)
        var correct = URLRequest(url: URL(string: "https://aria.example.com/api/events")!)
        credential.authorize(&correct)
        #expect(correct.value(forHTTPHeaderField: "Authorization") == "Bearer \(Self.validToken)")
        for address in ["http://aria.example.com/api/events", "https://other.example.com/api/events",
                        "https://aria.example.com:8443/api/events"] {
            var wrong = URLRequest(url: URL(string: address)!)
            credential.authorize(&wrong)
            #expect(wrong.value(forHTTPHeaderField: "Authorization") == nil)
        }
        #expect(DeviceTokenStore.origin(for: "http://192.168.0.10:8000/") == "http://192.168.0.10:8000")
        #expect(DeviceTokenStore.origin(for: "http://example.com/") == nil)
    }

    // MARK: 해제

    @Test func unregisterRevokesOnServerAndDeletesKeychainItem() async throws {
        let store = makeStore()
        try store.save(registration(), for: Self.server)
        try await AriaAPI(baseUrl: Self.server, userId: "default", session: makeSession(), deviceTokens: store).unregisterDevice()
        #expect(store.load(for: Self.server) == nil)
    }

    @Test func unregisterTreats401AsAlreadyRevoked() async throws {
        let store = makeStore()
        try store.save(registration(token: DeviceAuthFixtureProtocol.revokedToken), for: Self.server)
        try await AriaAPI(baseUrl: Self.server, userId: "default", session: makeSession(), deviceTokens: store).unregisterDevice()
        #expect(store.load(for: Self.server) == nil)
    }

    @Test func unregisterKeepsTokenWhenServerFails() async throws {
        let store = makeStore()
        defer { try? store.remove(for: Self.server) }
        try store.save(registration(token: DeviceAuthFixtureProtocol.brokenServerToken), for: Self.server)
        await #expect(throws: AriaError.self) {
            try await AriaAPI(baseUrl: Self.server, userId: "default", session: makeSession(), deviceTokens: store).unregisterDevice()
        }
        #expect(store.load(for: Self.server) != nil)
    }
}

/// 서버 흉내: 등록은 초대 코드로, 해제는 토큰 값으로 응답을 고르고, 그 밖의 GET은 받은 헤더를 돌려준다.
private final class DeviceAuthFixtureProtocol: URLProtocol {
    static let inviteFailure = "초대 코드가 맞지 않거나 이미 쓰였거나 만료됐어요."
    static let revokedToken = "aria_dev_revoked"
    static let brokenServerToken = "aria_dev_server-error"

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let path = request.url?.path ?? ""
        let authorization = request.value(forHTTPHeaderField: "Authorization") ?? ""
        let (status, body): (Int, [String: Any])
        switch (request.httpMethod ?? "GET", path) {
        case ("POST", "/api/auth/register"):
            let payload = (try? JSONSerialization.jsonObject(with: Self.body(of: request)) as? [String: Any]) ?? [:]
            if payload["invite_code"] as? String == "ABCD-EFGH-JKMN-PQRS" {
                (status, body) = (201, ["device_id": "dev-1", "token": "aria_dev_" + String(repeating: "B", count: 43),
                                        "user_id": "default", "scopes": ["events:read"], "role": "user",
                                        "device_name": payload["device_name"] ?? "", "expires_at": NSNull()])
            } else {
                (status, body) = (400, ["detail": Self.inviteFailure])
            }
        case ("DELETE", "/api/auth/devices/current"):
            if authorization == "Bearer \(Self.revokedToken)" {
                (status, body) = (401, ["detail": "유효한 기기 토큰이 필요해요."])
            } else if authorization == "Bearer \(Self.brokenServerToken)" {
                (status, body) = (500, [:])
            } else if authorization.hasPrefix("Bearer aria_dev_") {
                (status, body) = (200, ["revoked": "dev-1"])
            } else {
                (status, body) = (401, [:])
            }
        default:
            (status, body) = (200, ["authorization": authorization,
                                    "cf_client_id": request.value(forHTTPHeaderField: "CF-Access-Client-Id") ?? ""])
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1",
                                       headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: try! JSONSerialization.data(withJSONObject: body))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}

    private static func body(of request: URLRequest) -> Data {
        if let body = request.httpBody { return body }
        guard let stream = request.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 1024)
        while stream.hasBytesAvailable {
            let count = stream.read(&buffer, maxLength: buffer.count)
            guard count > 0 else { break }
            data.append(contentsOf: buffer.prefix(count))
        }
        return data
    }
}
