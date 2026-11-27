import XCTest

final class ConnectedSitesUITests: XCTestCase {
    private let address = "http://127.0.0.1:8768"

    private func setMode(_ mode: String) async throws {
        let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/test/site-mode?mode=" + mode)!)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
    }

    @MainActor
    func testSiteSummaryDetailsAndOfflineState() async throws {
        do { try await setMode("live") }
        catch { throw XCTSkip("Start the disposable sites fixture backend on port 8768.") }
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", "sites-ui-validation"]
        app.launch()
        let settings = app.buttons["open-settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 8)); settings.tap()
        let sites = app.buttons["settings-open-sites"]
        for _ in 0..<6 where !sites.isHittable { app.swipeUp() }
        XCTAssertTrue(sites.isHittable); sites.tap()
        let site = app.buttons["open-site-my-website"]
        XCTAssertTrue(site.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["일부 확인 필요"].exists)
        attach("내 사이트 요약")
        site.tap()
        XCTAssertTrue(app.staticTexts["앱 연동 확인 세미나"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["관심 행사"].exists)
        XCTAssertTrue(app.staticTexts["앞으로 30일"].exists)
        attach("사이트 상세와 예정 행사")
        try await setMode("error")
        app.buttons["refresh-site-detail"].tap()
        XCTAssertTrue(app.staticTexts["갱신하지 못했어요. 화면은 마지막 조회 결과예요."].waitForExistence(timeout: 8))
        XCTAssertTrue(app.staticTexts["앱 연동 확인 세미나"].exists)
        try await setMode("offline")
        app.buttons["refresh-site-detail"].tap()
        XCTAssertTrue(app.staticTexts["수집기 오프라인"].waitForExistence(timeout: 8))
        XCTAssertFalse(app.staticTexts["앱 연동 확인 세미나"].exists)
        attach("수집기 오프라인 상태")
        try await setMode("live")
    }

    @MainActor
    private func attach(_ name: String) {
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = name
        screenshot.lifetime = .keepAlways
        add(screenshot)
    }
}
