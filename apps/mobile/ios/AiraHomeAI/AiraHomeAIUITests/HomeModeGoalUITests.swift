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
        for _ in 0..<8 {
            if element.exists {
                let frame = element.frame
                if !frame.isEmpty && frame.minY >= 145 && frame.maxY < app.frame.height - 70 { return }
                if !frame.isEmpty && frame.maxY < 145 { app.swipeDown(); continue }
            }
            app.swipeUp()
        }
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
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner, "-aria_start_screen", "6"]
        app.launch()
        let away = app.buttons["home-mode-away"]
        XCTAssertTrue(away.waitForExistence(timeout: 8)); reveal(away, app: app); away.tap()
        XCTAssertTrue(app.staticTexts["외출 중에는 휴대폰 알림으로 알려줘요. 귀가하면 ‘집에 있어요’를 눌러 주세요."].waitForExistence(timeout: 8))
        let awayState = try await api("/api/home-mode?user_id=\(owner)") as! [String: Any]
        XCTAssertEqual(awayState["mode"] as? String, "away")
        app.terminate(); app.launch()
        XCTAssertTrue(app.staticTexts["외출 중에는 휴대폰 알림으로 알려줘요. 귀가하면 ‘집에 있어요’를 눌러 주세요."].waitForExistence(timeout: 8))
        reveal(app.buttons["home-mode-home"], app: app)
        app.buttons["home-mode-home"].tap()
        XCTAssertTrue(app.staticTexts["자동 알림은 집에서 음성으로 안내해요. 주말에도 선택한 모드를 따라요."].waitForExistence(timeout: 8))

        app.openMore("more-goals")
        let details = app.buttons["goal-details-\(id)"]
        XCTAssertTrue(details.waitForExistence(timeout: 8)); app.scrollIntoContentArea(details); details.tap()
        XCTAssertTrue(app.navigationBars["내가 쌓은 날들"].waitForExistence(timeout: 5))
        app.buttons["practice-open-settings"].tap()
        XCTAssertTrue(app.navigationBars["이름 · 알림 설정"].waitForExistence(timeout: 5))
        let form = app.collectionViews["practice-settings-form"]
        XCTAssertTrue(form.waitForExistence(timeout: 5))
        let enabled = app.switches["goal-reminder-enabled"]
        XCTAssertTrue(enabled.waitForExistence(timeout: 5))
        let knob = enabled.switches.firstMatch
        if knob.exists { knob.tap() }
        else { enabled.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap() }
        XCTAssertEqual(enabled.value as? String, "1")
        // The interval control belongs to the inactivity reminder rhythm.
        app.buttons["practice-rhythm"].tap()
        app.buttons["며칠 기록이 없을 때"].tap()
        let interval = app.steppers["goal-reminder-interval"]
        for _ in 0..<10 where !interval.exists { form.swipeUp() }
        form.swipeUp()
        XCTAssertTrue(interval.waitForExistence(timeout: 5))
        for _ in 0..<4 { interval.buttons.element(boundBy: 1).tap() }
        let save = app.buttons["save-goal-reminder"]
        for _ in 0..<10 where !save.exists { form.swipeUp() }
        form.swipeUp()
        save.tap()
        let confirmation = app.staticTexts["설정을 저장했어요"]
        for _ in 0..<6 where !confirmation.exists { form.swipeDown() }
        XCTAssertTrue(confirmation.waitForExistence(timeout: 8))
        let configured = try await api("/api/goals?user_id=\(owner)&status=") as! [[String: Any]]
        XCTAssertEqual(configured.first?["reminder_enabled"] as? Int, 1)
        XCTAssertEqual(configured.first?["reminder_interval_days"] as? Int, 7)
        XCTAssertEqual(configured.first?["reminder_delivery_mode"] as? String, "home_voice")
        XCTAssertNotNil(configured.first?["next_reminder_at"] as? String)

        app.navigationBars["이름 · 알림 설정"].buttons["닫기"].tap()
        app.navigationBars["내가 쌓은 날들"].buttons["닫기"].tap()
        let rest = app.buttons["practice-rest-\(id)"]
        XCTAssertTrue(rest.waitForExistence(timeout: 5)); rest.tap()
        XCTAssertTrue(app.staticTexts["오늘은 쉬어가는 날"].waitForExistence(timeout: 8))
        let history = try await api("/api/goals/\(id)/checkins?user_id=\(owner)") as! [[String: Any]]
        XCTAssertEqual(history.first?["event_type"] as? String, "rest")
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "목표 진행 확인 설정과 실제 기록"; screenshot.lifetime = .keepAlways; add(screenshot)
    }
}
