import XCTest

final class PracticeUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"
    private func api(_ path: String, method: String = "GET", body: [String: Any]? = nil) async throws -> Any {
        var request = URLRequest(url: URL(string: address + path)!)
        request.httpMethod = method; request.timeoutInterval = 10
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let status = (response as? HTTPURLResponse)?.statusCode, (200..<300).contains(status) else { throw URLError(.badServerResponse) }
        return try JSONSerialization.jsonObject(with: data)
    }

    @MainActor
    func testSupplementDetailsRepeatedScrolling() async throws {
        do { _ = try await api("/health") } catch { throw XCTSkip("Start a disposable backend on port 8767.") }
        continueAfterFailure = false
        let owner = "ios-supplements-" + UUID().uuidString
        let item = try await api("/api/goals", method: "POST", body: [
            "user_id": owner, "title": "영양제 챙기기", "source_ref": "daily-check:supplements",
            "description": "복용할 영양제를 직접 정해요."
        ]) as! [String: Any]
        let id = item["id"] as! String
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner]
        app.launch(); app.buttons["꾸준히"].tap()
        let details = app.buttons["goal-details-" + id]
        XCTAssertTrue(details.waitForExistence(timeout: 8))
        for _ in 0..<6 where !details.isHittable { app.swipeUp() }
        details.tap()
        XCTAssertTrue(app.navigationBars["내가 쌓은 날들"].waitForExistence(timeout: 5))
        let form = app.scrollViews["practice-detail-form"]
        for _ in 0..<6 { form.swipeUp(); form.swipeDown() }
        XCTAssertEqual(app.state, .runningForeground)
        XCTAssertTrue(app.navigationBars["내가 쌓은 날들"].exists)
        XCTAssertTrue(app.buttons["record-goal-checkin"].isHittable)
        let edit = app.buttons["practice-edit-supplements"]
        for _ in 0..<5 where !edit.isHittable { form.swipeDown() }
        edit.tap()
        for name in ["오메가3", "종합비타민", "유산균"] { app.buttons["supplement-add-" + name].tap() }
        XCTAssertFalse(app.buttons["supplement-add-오메가3"].exists)
        app.buttons["save-supplements"].tap()
        XCTAssertTrue(edit.waitForExistence(timeout: 8))
        XCTAssertTrue(app.staticTexts["오메가3"].exists)
        let rows = try await api("/api/goals?user_id=" + owner) as! [[String: Any]]
        XCTAssertEqual(rows[0]["supplement_names"] as? [String], ["오메가3", "종합비타민", "유산균"])
        XCTAssertEqual(rows[0]["reminder_enabled"] as? Int, 0)
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "영양제 상세 - 추가 목록과 스크롤"; screenshot.lifetime = .keepAlways; add(screenshot)
        app.buttons["닫기"].tap()
        details.tap()
        XCTAssertTrue(app.staticTexts["유산균"].waitForExistence(timeout: 5))
        app.buttons["practice-edit-supplements"].tap()
        app.buttons["오메가3 삭제"].tap()
        app.buttons["save-supplements"].tap()
        XCTAssertTrue(edit.waitForExistence(timeout: 8))
        let updated = try await api("/api/goals?user_id=" + owner) as! [[String: Any]]
        XCTAssertEqual(updated[0]["supplement_names"] as? [String], ["종합비타민", "유산균"])
        for _ in 0..<3 { form.swipeUp(); form.swipeDown() }
        app.buttons["닫기"].tap()
        XCTAssertTrue(details.waitForExistence(timeout: 5))
    }

    @MainActor
    func testNameOnlyRegistrationPracticeNoteAndCalendar() async throws {
        do { _ = try await api("/health") } catch { throw XCTSkip("Start a disposable backend on port 8767.") }
        continueAfterFailure = false
        let owner = "ios-practice-" + UUID().uuidString.prefix(8)
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner]
        app.launch()
        app.buttons["꾸준히"].tap()
        XCTAssertTrue(app.staticTexts["오늘 챙길 것"].waitForExistence(timeout: 8))
        XCTAssertFalse(app.staticTexts["진행률"].exists)
        app.buttons["새 실천 추가"].tap()
        XCTAssertTrue(app.buttons["도서관 가기"].waitForExistence(timeout: 5))
        app.buttons["도서관 가기"].tap()
        app.buttons["save-practice"].tap()
        XCTAssertTrue(app.staticTexts["도서관 가기"].waitForExistence(timeout: 8))
        let items = try await api("/api/goals?user_id=\(owner)") as! [[String: Any]]
        let id = items[0]["id"] as! String
        XCTAssertEqual(items[0]["reminder_enabled"] as? Int, 0)
        let done = app.buttons["practice-done-\(id)"]
        for _ in 0..<5 where !done.isHittable { app.swipeUp() }
        done.tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "오늘 실천 완료 · ")).firstMatch.waitForExistence(timeout: 8))
        // The encouragement and check-time rows move the card after recording.
        // Keep the second tap above the fixed bottom tab bar.
        for _ in 0..<6 where done.frame.maxY >= app.frame.height - 110 || !done.isHittable { app.swipeUp() }
        app.buttons["practice-done-\(id)"].tap()
        let form = app.scrollViews["practice-detail-form"]
        XCTAssertTrue(form.waitForExistence(timeout: 5))
        for _ in 0..<6 where !app.textFields["goal-checkin-note"].isHittable && !app.textViews["goal-checkin-note"].isHittable { form.swipeUp() }
        let note = app.textViews["goal-checkin-note"].exists ? app.textViews["goal-checkin-note"] : app.textFields["goal-checkin-note"]
        XCTAssertTrue(note.isHittable)
        note.tap(); note.typeText("다녀오니 뿌듯했다")
        if app.buttons["입력 마치기"].exists { app.buttons["입력 마치기"].tap() }
        let save = app.buttons["record-goal-checkin"]
        for _ in 0..<4 where !save.isHittable { form.swipeUp() }
        XCTAssertTrue(save.isHittable)
        save.tap()
        let calendar = app.otherElements["practice-calendar"]
        for _ in 0..<5 where !app.staticTexts["실천한 날"].isHittable { form.swipeUp() }
        XCTAssertTrue(calendar.waitForExistence(timeout: 8) || app.staticTexts["실천한 날"].exists)
        let history = try await api("/api/goals/\(id)/checkins?user_id=\(owner)") as! [[String: Any]]
        XCTAssertEqual(history.count, 1)
        XCTAssertEqual(history[0]["note"] as? String, "다녀오니 뿌듯했다")
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = "꾸준히 - 실천 달력과 뿌듯함"; attachment.lifetime = .keepAlways; add(attachment)
        app.buttons["닫기"].tap()
        XCTAssertTrue(app.buttons["practice-done-\(id)"].waitForExistence(timeout: 5))
        let summary = (try await api("/api/goals?user_id=\(owner)") as! [[String: Any]])[0]["practice_summary"] as! [String: Any]
        XCTAssertEqual(summary["month_days"] as? Int, 1)
        XCTAssertEqual(summary["total_days"] as? Int, 1)
    }

    @MainActor
    func testRestThenPracticeAndArchivedHistory() async throws {
        do { _ = try await api("/health") } catch { throw XCTSkip("Start a disposable backend on port 8767.") }
        continueAfterFailure = false
        let owner = "ios-rest-" + UUID().uuidString.prefix(8)
        let item = try await api("/api/goals", method: "POST", body: [
            "user_id": owner, "title": "헬스장 가기", "reminder_enabled": true,
            "reminder_weekdays": Array(0...6), "reminder_delivery_mode": "notification"
        ]) as! [String: Any]
        let id = item["id"] as! String
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner]
        app.launch(); app.buttons["꾸준히"].tap()
        let rest = app.buttons["practice-rest-\(id)"]
        XCTAssertTrue(rest.waitForExistence(timeout: 8))
        app.swipeUp()
        XCTAssertTrue(rest.isHittable); rest.tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "오늘은 쉬기 · ")).firstMatch.waitForExistence(timeout: 8))
        let done = app.buttons["practice-done-\(id)"]
        for _ in 0..<5 where !done.isHittable { app.swipeUp() }
        XCTAssertTrue(done.isHittable); done.tap()
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@", "오늘 실천 완료 · ")).firstMatch.waitForExistence(timeout: 8))
        app.buttons["헬스장 가기 더 보기"].tap()
        app.buttons["실천 보관하기"].tap()
        app.buttons["보관하기"].tap()
        let stored = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "보관한 이전 실천")).firstMatch
        XCTAssertTrue(stored.waitForExistence(timeout: 8)); stored.tap()
        app.swipeUp()
        let details = app.buttons["goal-details-\(id)"]
        XCTAssertTrue(details.waitForExistence(timeout: 5))
        for _ in 0..<5 where !details.isHittable { app.swipeUp() }
        XCTAssertTrue(details.isHittable); details.tap()
        XCTAssertTrue(app.staticTexts["지금까지 1일, 나를 위한 시간을 남겼어요."].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["record-goal-checkin"].exists)
        let rows = try await api("/api/goals?user_id=\(owner)&status=&include_archived=true") as! [[String: Any]]
        XCTAssertEqual(rows[0]["status"] as? String, "archived")
        XCTAssertEqual((rows[0]["practice_summary"] as? [String: Any])?["total_days"] as? Int, 1)
    }
}

