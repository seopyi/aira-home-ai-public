import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct DailyQuoteTests {
    @Test func dailyQuoteKeepsUserAndDecodesSourceMetadata() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [DailyQuoteProtocol.self]
        let session = makeServerSession(configuration: configuration)
        defer { session.invalidateAndCancel() }
        let api = AriaAPI(baseUrl: "https://aria.example/", userId: "사용자 A", session: session)
        let result = try await api.dailyQuote()
        let quote = try #require(result.quote)
        #expect(result.status == "available")
        #expect(quote.author == "노자(전승)")
        #expect(quote.work == "도덕경")
        #expect(quote.sourceURL.absoluteString == "https://www.gutenberg.org/ebooks/216")
        #expect(quote.translationNote == "직접 번역")
    }

    @Test func exhaustedCatalogHasNoFallbackQuote() throws {
        let data = Data(#"{"date":"2026-10-21","status":"exhausted","quote":null}"#.utf8)
        let result = try JSONDecoder().decode(DailyQuoteResponse.self, from: data)
        #expect(result.status == "exhausted")
        #expect(result.quote == nil)
    }

    @Test func quoteChangesAtKoreanMidnightRegardlessOfDeviceTimezone() throws {
        let formatter = ISO8601DateFormatter()
        let before = try #require(formatter.date(from: "2026-10-21T14:59:59Z"))
        let after = try #require(formatter.date(from: "2026-10-21T15:00:00Z"))
        #expect(DailyQuoteResponse.koreaDate(at: before) == "2026-10-21")
        #expect(DailyQuoteResponse.koreaDate(at: after) == "2026-10-22")
    }
}

private final class DailyQuoteProtocol: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let components = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)!
        guard components.path == "/api/quotes/today",
              request.httpMethod == "GET",
              components.queryItems?.first(where: { $0.name == "user_id" })?.value == "사용자 A" else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL))
            return
        }
        let body = #"{"date":"2026-10-21","status":"available","quote":{"id":"laozi-64","text":"천 리 길도 한 걸음에서 시작된다.","author":"노자(전승)","work":"도덕경","reference":"64장","source_url":"https://www.gutenberg.org/ebooks/216","original_text":"the journey of a thousand li commenced with a single step.","translation_note":"직접 번역"}}"#
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
