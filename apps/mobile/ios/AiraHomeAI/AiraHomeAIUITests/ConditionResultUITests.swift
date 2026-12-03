import XCTest

final class ConditionResultUITests: XCTestCase {
    override func setUpWithError() throws { continueAfterFailure = false }
    private let address = "http://127.0.0.1:18772"

    @MainActor
    func testShortSleepShowsAutomaticScoreAndFortyMinutesShortfall() async throws {
        let user = try await prepare(minutes: 380)
        // A saved manual score must never replace the automatic score.
        try await send("/api/health/condition", body: ["user_id": user, "score": 7])
        let app = launch(user)
        let title = app.staticTexts["condition-result-title"]
        XCTAssertTrue(title.waitForExistence(timeout: 10))
        XCTAssertEqual(title.label, "컨디션 90 · 수면 기록 기반 추정")
        XCTAssertEqual(app.staticTexts["condition-sleep-duration"].label, "6시간 20분 잤어요.")
        let deficit = app.staticTexts["condition-sleep-deficit"]
        XCTAssertEqual(deficit.label, "7시간 기준보다 40분 부족해요.")
        revealResult(deficit, in: app)
        XCTAssertFalse(app.staticTexts["7/10"].exists)
        attachScreenshot("Home sleep shortfall")
    }

    @MainActor
    func testSevenHoursShowsMetReferenceAtLargeTextSize() async throws {
        let user = try await prepare(minutes: 420)
        let app = launch(user, largeText: true)
        let title = app.staticTexts["condition-result-title"]
        XCTAssertTrue(title.waitForExistence(timeout: 10))
        XCTAssertEqual(title.label, "컨디션 100 · 수면 기록 기반 추정")
        XCTAssertEqual(app.staticTexts["condition-sleep-duration"].label, "7시간 잤어요.")
        let deficit = app.staticTexts["condition-sleep-deficit"]
        XCTAssertEqual(deficit.label, "7시간 기준을 채웠어요.")
        revealResult(deficit, in: app)
        XCTAssertGreaterThanOrEqual(title.frame.minX, 0)
        XCTAssertLessThanOrEqual(title.frame.maxX, app.frame.maxX)
        XCTAssertLessThanOrEqual(title.frame.maxY, app.staticTexts["condition-sleep-duration"].frame.minY)
        attachScreenshot("Home sleep result large text")
    }

    @MainActor
    func testWakeWithoutBedtimeDoesNotInventSleepOrSevenHourShortfall() async throws {
        let user = try await prepare(minutes: nil)
        try await send("/api/sleep/end", body: ["user_id": user])
        let app = launch(user)
        let title = app.staticTexts["condition-result-title"]
        XCTAssertTrue(title.waitForExistence(timeout: 10))
        XCTAssertEqual(title.label, "컨디션 — · 수면 기록 필요")
        XCTAssertFalse(app.staticTexts["condition-sleep-duration"].exists)
        XCTAssertEqual(app.staticTexts["condition-sleep-deficit"].label, "취침과 기상을 기록해 주세요.")
    }

    private func prepare(minutes: Int?) async throws -> String {
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Start a disposable ARIA backend on port 18772.") }
        let user = "condition-ui-" + UUID().uuidString
        if let minutes {
            let formatter = ISO8601DateFormatter()
            formatter.timeZone = TimeZone(identifier: "Asia/Seoul")
            let wake = Date().addingTimeInterval(-5)
            try await send("/api/sleep/start", body: ["user_id": user, "recorded_at": formatter.string(from: wake.addingTimeInterval(Double(-minutes * 60)))])
            try await send("/api/sleep/end", body: ["user_id": user, "recorded_at": formatter.string(from: wake)])
        }
        return user
    }

    private func send(_ path: String, body: [String: Any]) async throws {
        var request = URLRequest(url: URL(string: address + path)!)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (_, response) = try await URLSession.shared.data(for: request)
        XCTAssertTrue((200..<300).contains((response as? HTTPURLResponse)?.statusCode ?? 0))
    }

    @MainActor
    private func launch(_ user: String, largeText: Bool = false) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", user, "-aria_start_screen", "6"]
        if largeText { app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryXXXL"] }
        app.launch()
        return app
    }

    @MainActor
    private func revealResult(_ result: XCUIElement, in app: XCUIApplication) {
        let tabBarTop = app.buttons["ARIA"].frame.minY
        for _ in 0..<4 where result.frame.maxY > tabBarTop - 8 { app.swipeUp() }
        XCTAssertTrue(result.isHittable)
        XCTAssertLessThanOrEqual(result.frame.maxY, tabBarTop - 8, "결과 전문이 하단 탭바에 가려지면 안 됩니다.")
    }

    @MainActor
    private func attachScreenshot(_ name: String) {
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = name
        screenshot.lifetime = .keepAlways
        add(screenshot)
    }
}
