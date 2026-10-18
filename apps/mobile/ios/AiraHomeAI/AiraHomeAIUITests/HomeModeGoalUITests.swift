import XCTest

final class HomeModeGoalUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"

    private func api(_ path: String, method: String = "GET", body: [String: Any]? = nil) async throws -> Any {
        var request = URLRequest(url: URL(string: address + path)!)
        request.httpMethod = method
        request.timeoutInterval = 10
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let status = (response as? HTTPURLResponse)?.statusCode, (200..<300).contains(status) else { throw URLError(.badServerResponse) }
        return try JSONSerialization.jsonObject(with: data)
    }

    @MainActor
    private func reveal(_ element: XCUIElement, app: XCUIApplication) {
        for _ in 0..<5 where !element.isHittable { app.swipeUp() }
    }

    @MainActor
    func testHomeAwayAndGoalReminderSettings() async throws {
        do { _ = try await api("/health") }
        catch { throw XCTSkip("Start a disposable backend on port 8767.") }
        continueAfterFailure = false
        let owner = "ios-home-mode-" + UUID().uuidString.prefix(8)
        let created = try await api("/api/goals", method: "POST", body: ["user_id": owner, "title": "8주 백엔드 집중", "description": "설계와 테스트, 운영 기록으로 완료를 검증한다.", "reminder_delivery_mode": "home_voice", "reminder_interval_days": 3]) as! [String: Any]
        let id = created["id"] as! String
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner]
        app.launch()
        let away = app.buttons["home-mode-away"]
        XCTAssertTrue(away.waitForExistence(timeout: 8)); reveal(away, app: app); away.tap()
        XCTAssertTrue(app.staticTexts["집에서는 말하지 않아요. 귀가하면 ‘집에 있어요’를 눌러 주세요."].waitForExistence(timeout: 8))
        let awayState = try await api("/api/home-mode?user_id=\(owner)") as! [String: Any]
        XCTAssertEqual(awayState["mode"] as? String, "away")
        app.terminate(); app.launch()
        XCTAssertTrue(app.staticTexts["집에서는 말하지 않아요. 귀가하면 ‘집에 있어요’를 눌러 주세요."].waitForExistence(timeout: 8))
        reveal(app.buttons["home-mode-home"], app: app)
        app.buttons["home-mode-home"].tap()
        XCTAssertTrue(app.staticTexts["집 음성 안내가 켜져 있어요. 목표 확인은 목표별로 설정해요."].waitForExistence(timeout: 8))

        app.buttons["목표"].tap()
        let details = app.buttons["goal-details-\(id)"]
        XCTAssertTrue(details.waitForExistence(timeout: 8)); reveal(details, app: app); details.tap()
        let enabled = app.switches["goal-reminder-enabled"]
        XCTAssertTrue(enabled.waitForExistence(timeout: 5))
        enabled.switches.firstMatch.tap()
        XCTAssertEqual(enabled.value as? String, "1")
        let interval = app.steppers["goal-reminder-interval"]
        XCTAssertTrue(interval.waitForExistence(timeout: 5))
        for _ in 0..<4 { interval.buttons.element(boundBy: 1).tap() }
        let save = app.buttons["save-goal-reminder"]
        reveal(save, app: app); save.tap()
        XCTAssertTrue(app.staticTexts["설정을 저장했어요"].waitForExistence(timeout: 8))
        let configured = try await api("/api/goals?user_id=\(owner)&status=") as! [[String: Any]]
        XCTAssertEqual(configured.first?["reminder_enabled"] as? Int, 1)
        XCTAssertEqual(configured.first?["reminder_interval_days"] as? Int, 7)
        XCTAssertEqual(configured.first?["reminder_delivery_mode"] as? String, "home_voice")
        XCTAssertNotNil(configured.first?["next_reminder_at"] as? String)

        let rest = app.buttons["오늘은 쉬었어요"]
        reveal(rest, app: app); rest.tap()
        XCTAssertTrue(app.staticTexts["오늘은 쉬었어요."].waitForExistence(timeout: 8))
        let history = try await api("/api/goals/\(id)/checkins?user_id=\(owner)") as! [[String: Any]]
        XCTAssertEqual(history.first?["event_type"] as? String, "rest")
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "목표 진행 확인 설정과 실제 기록"; screenshot.lifetime = .keepAlways; add(screenshot)
    }
}
