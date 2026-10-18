import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct ConnectedSitesTests {
    @Test func sitesAPIUsesCentralServerAndDecodesPartialCollectionState() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [SitesFixtureProtocol.self]
        let session = makeServerSession(configuration: configuration)
        defer { session.invalidateAndCancel() }
        let api = AriaAPI(baseUrl: "https://sites.example/", userId: "test-owner", session: session)
        let response = try await api.connectedSites()
        let site = try #require(response.sites.first)
        #expect(site.statusLabel == "일부 확인 필요")
        #expect(site.counts?.sourcesHealthy == 1)
        #expect(site.counts?.sourcesTotal == 2)
        #expect(site.events.first?.officialURL?.absoluteString == "https://example.org/event")
        #expect(site.sources.first?.itemCount == nil)
    }

    @Test func offlineCountsRemainUnknownAndUnsafeEventLinksAreNotOpened() throws {
        let data = Data(#"{"sites":[{"id":"my-website","name":"My website","status":"offline","message":"수집기 오프라인","checked_at":"2026-10-18T09:00:00+09:00","source_updated_at":null,"counts":null,"sources":[],"events":[],"signals":[]}]}"#.utf8)
        let site = try #require(JSONDecoder().decode(ConnectedSitesResponse.self, from: data).sites.first)
        #expect(site.counts == nil)
        #expect(site.events.isEmpty)
        #expect(site.statusLabel == "수집기 오프라인")
        let event = SiteEvent(id: "test", name: "행사", source: "", category: "", dateLabel: "", place: "", price: "", uncertainty: "", officialUrl: "javascript:alert(1)")
        #expect(event.officialURL == nil)
    }
}

private final class SitesFixtureProtocol: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let valid = request.url?.path == "/api/sites" && request.httpMethod == "GET"
        let data = Data(#"{"sites":[{"id":"my-website","name":"My website","status":"partial","message":"확인이 필요한 출처가 있어요.","checked_at":"2026-10-18T09:00:00+09:00","source_updated_at":null,"counts":{"sources_total":2,"sources_healthy":1,"events_total":1,"upcoming_events":1,"signals_total":0},"sources":[{"id":"source-1","name":"출처","state":"설정 필요","last_checked":null,"item_count":null}],"events":[{"id":"event-1","name":"행사","source":"","category":"","date_label":"2026.10.20","place":"온라인","price":"비용 미확인","uncertainty":"","official_url":"https://example.org/event"}],"signals":[]}]}"#.utf8)
        let response = HTTPURLResponse(url: request.url!, statusCode: valid ? 200 : 404, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data)
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
