import XCTest

final class DailyQuoteUITests: XCTestCase {
    override func setUpWithError() throws { continueAfterFailure = false }

    @MainActor
    func testHomeQuoteSourceAndRelaunchKeepSameSentence() async throws {
        try await checkQuote(largeText: false)
    }

    @MainActor
    func testQuoteFitsAtLargeTextSize() async throws {
        try await checkQuote(largeText: true)
    }

    @MainActor
    private func checkQuote(largeText: Bool) async throws {
        let address = "http://127.0.0.1:8769"
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Start a disposable ARIA backend on port 8769.") }
        let user = "quote-ui-" + UUID().uuidString
        let url = URL(string: address + "/api/quotes/today?user_id=" + user)!
        let (data, _) = try await URLSession.shared.data(from: url)
        let expected = try XCTUnwrap((JSONSerialization.jsonObject(with: data) as? [String: Any])?["quote"] as? [String: Any])
        let text = try XCTUnwrap(expected["text"] as? String)
        let author = try XCTUnwrap(expected["author"] as? String)
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", user, "-aria_start_screen", "6"]
        if largeText { app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryXXXL"] }
        app.launch()
        let quote = app.staticTexts["daily-quote-text"]
        XCTAssertTrue(quote.waitForExistence(timeout: 10))
        XCTAssertEqual(quote.label, text)
        XCTAssertGreaterThan(quote.frame.width, 0)
        XCTAssertGreaterThanOrEqual(quote.frame.minX, 0)
        XCTAssertLessThanOrEqual(quote.frame.maxX, app.frame.maxX)
        XCTAssertFalse(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "안녕,")).firstMatch.exists)
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = largeText ? "Daily quote large text" : "Daily quote home"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let source = app.buttons["daily-quote-source"]
        for _ in 0..<3 where !source.isHittable { app.swipeUp() }
        source.tap()
        XCTAssertTrue(app.navigationBars["문장의 출처"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts[author].exists)
        XCTAssertTrue(app.staticTexts["대조한 영역문"].exists)
        app.buttons["닫기"].tap()
        app.terminate()
        app.launch()
        XCTAssertTrue(quote.waitForExistence(timeout: 10))
        XCTAssertEqual(quote.label, text)
    }
}
