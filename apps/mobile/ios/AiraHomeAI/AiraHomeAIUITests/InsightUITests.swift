import XCTest

final class InsightUITests: XCTestCase {
    @MainActor
    func testReturningToInsightsReloadsRecordsMadeWhileBackgrounded() async throws {
        continueAfterFailure = false
        let address = "http://127.0.0.1:18769"
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Start a disposable ARIA backend on port 18769.") }
        let user = "resume-insight-ui-" + UUID().uuidString
        let waterPath = "/api/health/water?user_id=" + user
        let first = try await send(address, waterPath, body: ["amount_ml": 500])
        XCTAssertEqual(first["today_ml"] as? Int, 500)
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", user]
        app.launch()
        app.openMore("more-insight")
        XCTAssertTrue(app.staticTexts["500mL"].waitForExistence(timeout: 10))
        XCUIDevice.shared.press(.home)
        let second = try await send(address, waterPath, body: ["amount_ml": 500])
        XCTAssertEqual(second["today_ml"] as? Int, 1000)
        app.activate()
        XCTAssertTrue(app.staticTexts["1000mL"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.staticTexts["500mL"].exists)
    }

    @MainActor
    func testEmptyInsightsAnd500mlWaterEntry() async throws {
        let address = "http://127.0.0.1:18769"
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Start a disposable ARIA backend on port 18769.") }
        let user = "insight-ui-" + UUID().uuidString
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", user]
        app.launch()
        app.openMore("more-insight")
        XCTAssertTrue(app.staticTexts["insight-period"].waitForExistence(timeout: 10))
        let statusDate = app.staticTexts["insight-status-date"]
        XCTAssertTrue(statusDate.waitForExistence(timeout: 5))
        let (todayData, _) = try await URLSession.shared.data(from: URL(string: address + "/api/today?user_id=" + user)!)
        let today = try XCTUnwrap(JSONSerialization.jsonObject(with: todayData) as? [String: Any])
        let dateText = try XCTUnwrap(today["date"] as? String)
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = TimeZone(identifier: "Asia/Seoul")
        formatter.locale = Locale(identifier: "ko_KR")
        formatter.dateFormat = "yyyy-MM-dd"
        let statusDay = try XCTUnwrap(formatter.date(from: dateText))
        formatter.dateFormat = "M월 d일 EEEE"
        XCTAssertEqual(statusDate.label, formatter.string(from: statusDay))
        XCTAssertFalse(app.buttons["컨디션"].exists)
        XCTAssertFalse(app.staticTexts.containing(NSPredicate(format: "label CONTAINS[c] %@", "null")).firstMatch.exists)
        let addWater = app.buttons["+500mL"]
        XCTAssertTrue(addWater.waitForExistence(timeout: 5))
        addWater.tap()
        XCTAssertTrue(app.staticTexts["500mL"].waitForExistence(timeout: 10))
        let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: addWater)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 5), .completed)
        addWater.tap()
        XCTAssertTrue(app.staticTexts["1000mL"].waitForExistence(timeout: 10))
        let top = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        top.name = "Insight today status and 500mL actions"
        top.lifetime = .keepAlways
        add(top)
        app.scrollViews.firstMatch.swipeUp()
        XCTAssertTrue(app.staticTexts["등록된 일정 없음"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["총 1000mL"].exists)
        XCTAssertFalse(app.staticTexts["이번 주"].exists)
        let bottom = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        bottom.name = "Insight empty sleep and date range summary"
        bottom.lifetime = .keepAlways
        add(bottom)
        let (data, _) = try await URLSession.shared.data(from: URL(string: address + "/api/today?user_id=" + user)!)
        let result = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(result["water_ml"] as? Int, 1000)
    }

    @MainActor
    func testRecordedInsightsShowDailySleepAndCompletedEvents() async throws {
        let address = "http://127.0.0.1:18769"
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Start a disposable ARIA backend on port 18769.") }
        let user = "recorded-insight-ui-" + UUID().uuidString
        let formatter = DateFormatter()
        formatter.timeZone = TimeZone(identifier: "Asia/Seoul")
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Asia/Seoul")!
        let wake = calendar.startOfDay(for: Date()).addingTimeInterval(7 * 3600)
        for offset in [0, 1, 3] {
            let time = wake.addingTimeInterval(Double(-offset * 86400))
            _ = try await send(address, "/api/sleep/start", body: ["user_id": user, "recorded_at": formatter.string(from: time.addingTimeInterval(-8 * 3600))])
            _ = try await send(address, "/api/sleep/end", body: ["user_id": user, "recorded_at": formatter.string(from: time)])
        }
        for completed in [false, true] {
            let event = try await send(address, "/api/events", body: ["user_id": user, "title": "검증 일정", "start_at": formatter.string(from: wake), "end_at": formatter.string(from: wake.addingTimeInterval(3600))])
            if completed {
                let id = try XCTUnwrap(event["id"] as? String)
                _ = try await send(address, "/api/events/" + id + "?user_id=" + user, method: "PATCH", body: ["is_completed": 1])
            }
        }
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", user]
        app.launch()
        app.openMore("more-insight")
        XCTAssertTrue(app.staticTexts["insight-period"].waitForExistence(timeout: 10))
        app.scrollViews.firstMatch.swipeUp()
        XCTAssertTrue(app.staticTexts["등록 2개 · 완료 1개"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["평균 8시간"].exists)
        XCTAssertTrue(app.staticTexts["기상 날짜 기준 · 수면 3회 기록"].exists)
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Insight recorded sleep and completed event summary"
        screenshot.lifetime = .keepAlways
        add(screenshot)
    }
    private func send(_ address: String, _ path: String, method: String = "POST", body: [String: Any]) async throws -> [String: Any] {
        var request = URLRequest(url: URL(string: address + path)!)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await URLSession.shared.data(for: request)
        XCTAssertTrue((200..<300).contains((response as? HTTPURLResponse)?.statusCode ?? 0))
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

}
