import XCTest

final class ConnectedLifelogUITests: XCTestCase {
    private let address = "http://127.0.0.1:18776"

    private func api(_ path: String, body: [String: Any]? = nil) async throws -> Any {
        var request = URLRequest(url: URL(string: address + path)!)
        if let body {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (200..<300).contains((response as? HTTPURLResponse)?.statusCode ?? 0) else { throw URLError(.badServerResponse) }
        return try JSONSerialization.jsonObject(with: data)
    }

    @MainActor
    private func send(_ text: String, in app: XCUIApplication) {
        app.buttons["ARIA"].tap()
        let input = app.assistantInput
        XCTAssertTrue(input.waitForExistence(timeout: 8))
        for _ in 0..<6 where !input.isHittable { app.swipeDown() }
        input.tap(); input.typeText(text)
        app.buttons["assistant-send"].tap()
    }

    @MainActor
    func testChatWakeAndCorrectionRefreshPracticeAndCondition() async throws {
        do { _ = try await api("/health") } catch { throw XCTSkip("Start a disposable backend on port 18776.") }
        continueAfterFailure = false
        let owner = "linked-ui-" + UUID().uuidString
        let date = DateFormatter()
        date.timeZone = TimeZone(identifier: "Asia/Seoul"); date.dateFormat = "yyyy-MM-dd"
        let day = date.string(from: Date())
        _ = try await api("/api/goals", body: ["user_id": owner, "title": "기상", "source_ref": "daily-check:wake"])
        _ = try await api("/api/sleep/start", body: ["user_id": owner, "recorded_at": day + "T03:00:00"])
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner]
        app.launch()
        // Open both screens first to exercise refresh of retained tab state.
        app.openMore("more-goals")
        XCTAssertTrue(app.staticTexts["오늘 챙길 것"].waitForExistence(timeout: 8))
        app.openMore("more-insight")
        XCTAssertTrue(app.staticTexts["오늘 상태"].waitForExistence(timeout: 8))
        send("9시 기상", in: app)
        // 컨디션 결과는 설정 → 더 보기 → 오늘 상태로 옮겼다.
        app.openMore("more-status")
        let title = app.staticTexts["condition-result-title"]
        XCTAssertTrue(title.waitForExistence(timeout: 10))
        let updated = expectation(for: NSPredicate(format: "label == %@", "컨디션 85 · 수면 기록 기반 추정"), evaluatedWith: title)
        await fulfillment(of: [updated], timeout: 10)
        app.openMore("more-goals")
        XCTAssertTrue(app.staticTexts["09:00 기상 · 오늘 실천 완료"].waitForExistence(timeout: 8))
        app.openMore("more-insight")
        XCTAssertTrue(app.staticTexts["insight-wake-time"].waitForExistence(timeout: 8))
        XCTAssertTrue(app.staticTexts["insight-wake-time"].label.hasPrefix("09:00 기상"))
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = "채팅 기상이 인사이트에 반영됨"; attachment.lifetime = .keepAlways; add(attachment)
        send("아니 8시 30분으로 수정해줘", in: app)
        app.openMore("more-status")
        let corrected = expectation(for: NSPredicate(format: "label == %@", "컨디션 78 · 수면 기록 기반 추정"), evaluatedWith: title)
        await fulfillment(of: [corrected], timeout: 10)
        app.openMore("more-goals")
        XCTAssertTrue(app.staticTexts["08:30 기상 · 오늘 실천 완료"].waitForExistence(timeout: 8))
        let rows = try await api("/api/goals?user_id=" + owner) as! [[String: Any]]
        let summary = rows[0]["practice_summary"] as! [String: Any]
        XCTAssertEqual(summary["total_days"] as? Int, 1)
        XCTAssertEqual(summary["today_performed_at"] as? String, day + "T08:30:00")
    }
}
