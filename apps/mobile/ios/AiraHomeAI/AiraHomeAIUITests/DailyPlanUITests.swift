import XCTest

final class DailyPlanUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"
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

    @MainActor func testTomorrowPlanningAndTodaysCheckTime() async throws {
        do { _ = try await api("/health") } catch { throw XCTSkip("Start a disposable backend on port 8767.") }
        continueAfterFailure = false
        let owner = "ios-day-plan-" + UUID().uuidString
        let today = (try await api("/api/today?user_id=" + owner) as! [String: Any])["date"] as! String
        let row = try await api("/api/day-plan/items", body: ["user_id": owner, "date": today, "title": "오늘 책 반납"]) as! [String: Any]
        let identity = row["id"] as! String
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner]
        app.launch(); app.openMore("more-goals")
        let check = app.buttons["day-plan-check-" + identity]
        XCTAssertTrue(check.waitForExistence(timeout: 10)); check.tap()
        let time = app.staticTexts.containing(NSPredicate(format: "label ENDSWITH %@", " 체크")).firstMatch
        XCTAssertTrue(time.waitForExistence(timeout: 8))
        let checkedScreenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        checkedScreenshot.name = "오늘 할 일 - 체크한 시각"; checkedScreenshot.lifetime = .keepAlways; add(checkedScreenshot)
        let checked = (try await api("/api/day-plan?date=" + today + "&user_id=" + owner) as! [String: Any])["items"] as! [[String: Any]]
        XCTAssertNotNil(checked[0]["completed_at"] as? String)
        app.buttons["내일"].tap()
        let field = app.textFields["day-plan-draft"].exists ? app.textFields["day-plan-draft"] : app.textViews["day-plan-draft"]
        XCTAssertTrue(field.waitForExistence(timeout: 5)); field.tap(); field.typeText("과제 제출")
        let addButton = app.buttons["day-plan-add"]
        XCTAssertTrue(addButton.isHittable); addButton.tap()
        XCTAssertTrue(app.staticTexts["과제 제출"].waitForExistence(timeout: 8))
        let tomorrowCheck = app.buttons["과제 제출 했어요"]
        XCTAssertFalse(tomorrowCheck.isEnabled)
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = "내일 할 일과 체크 시각"; attachment.lifetime = .keepAlways; add(attachment)
    }
}
