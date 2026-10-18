import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct MobileStabilityTests {
    @Test func streamRequiresCompletionAndRejectsBadData() throws {
        var stream = AssistantStreamDecoder()
        #expect(try stream.consume(#"data:{"delta":"앞부분"}"#) == "앞부분")
        #expect(throws: AriaError.self) { try stream.finish() }
        #expect(try stream.consume("data: [DONE]") == nil)
        try stream.finish()
        var broken = AssistantStreamDecoder()
        #expect(throws: AriaError.self) { try broken.consume("data: not-json") }
        #expect(throws: AriaError.self) { try broken.consume(#"data: {"error":"실패"}"#) }
        #expect(throws: AriaError.self) { try broken.consume(#"data: {"delta":"확인 필요","intent":"request_unknown"}"#) }
    }

    @Test func pendingInputSurvivesRestartAndIsolatesServerAndUser() throws {
        let name = "aria-test-" + UUID().uuidString
        let defaults = try #require(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let store = PendingInputStore(defaults: defaults)
        let item = CaptureItem(text: "내일 9시 도서관", createdAt: Date(), channel: .conversation)
        store.save([item], scope: "https://aria.example/\nowner")
        let restarted = PendingInputStore(defaults: defaults)
        let restored = try #require(restarted.load(scope: "https://aria.example/\nowner").first)
        #expect(restored.id == item.id)
        #expect(restored.channel == .conversation)
        #expect(restored.text == item.text)
        #expect(restarted.load(scope: "https://aria.example/\nother").isEmpty)
        #expect(restarted.load(scope: "https://other.example/\nowner").isEmpty)
    }

    @Test func connectionFileOnlyAcceptsSafeHTTPSOriginAndKeys() throws {
        let valid = try JSONDecoder().decode(ServerConnectionFile.self, from: Data(#"{"origin":"https://aria.example","client_id":"test-id","client_secret":"test-secret"}"#.utf8))
        #expect(try valid.validatedAddress() == "https://aria.example/")
        for origin in ["http://aria.example", "https://user:pass@aria.example", "https://aria.example/path", "https://aria.example?secret=x"] {
            let file = ServerConnectionFile(origin: origin, clientId: "test-id", clientSecret: "test-secret")
            #expect(throws: AriaError.self) { try file.validatedAddress() }
        }
        #expect(throws: AriaError.self) { try ServerAccessStore.validate(clientId: "", clientSecret: "test") }
        #expect(throws: AriaError.self) { try ServerAccessStore.validate(clientId: "test\r\ninjected", clientSecret: "test") }
        #expect(AppSettings.normalize("aria.hoseop.dev") == "https://aria.hoseop.dev/")
        #expect(!AppSettings.isValidServerURL("https://user:pass@aria.example"))
    }

    @Test func APIKeepsSelectedOwnerAndEncodesTaskPath() async throws {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [EchoRequestProtocol.self]
        let session = makeServerSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let api = AriaAPI(baseUrl: "https://aria.example/", userId: "another owner", session: session)
        let result = try await api.completeTask("task/한글")
        #expect(result["user"] as? String == "another owner")
        #expect(result["method"] as? String == "PATCH")
        #expect((result["path"] as? String)?.contains("task%2F") == true)
        let capture = try await api.capture(text: "도서관", requestId: "stable-id")
        #expect(capture["request_id"] as? String == "stable-id")
        #expect(capture["user_id"] as? String == "another owner")
    }

    @Test func connectionKeysPersistInKeychainAndCanBeRemoved() throws {
        let address = "https://keychain-" + UUID().uuidString.lowercased() + ".example/"
        try ServerAccessStore.save(for: address, clientId: "test-only-id", clientSecret: "test-only-secret")
        defer { try? ServerAccessStore.remove(for: address) }
        let loaded = try #require(ServerAccessStore.load(for: address))
        #expect(loaded.clientId == "test-only-id")
        #expect(loaded.clientSecret == "test-only-secret")
        #expect(ServerAccessStore.load(for: "http://" + URL(string: address)!.host! + "/") == nil)
        try ServerAccessStore.remove(for: address)
        #expect(ServerAccessStore.load(for: address) == nil)
    }
}

private final class EchoRequestProtocol: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let components = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)!
        var data = request.httpBody ?? Data()
        if let stream = request.httpBodyStream {
            stream.open()
            defer { stream.close() }
            var buffer = [UInt8](repeating: 0, count: 1024)
            while stream.hasBytesAvailable {
                let count = stream.read(&buffer, maxLength: buffer.count)
                guard count > 0 else { break }
                data.append(contentsOf: buffer.prefix(count))
            }
        }
        var body = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
        body["user"] = components.queryItems?.first(where: { $0.name == "user_id" })?.value ?? ""
        body["method"] = request.httpMethod
        body["path"] = components.percentEncodedPath
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: try! JSONSerialization.data(withJSONObject: body))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
