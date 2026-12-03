import XCTest

/// 홈(아침·밤) 화면에서 누르는 동작이 서버에 실제로 반영되는지 본다.
final class HomeFlowUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"

    private func api(_ path: String, method: String = "GET", body: [String: Any]? = nil) async throws -> Any {
        var request = URLRequest(url: URL(string: address + path)!)
        request.httpMethod = method
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (200..<300).contains((response as? HTTPURLResponse)?.statusCode ?? 0) else { throw URLError(.badServerResponse) }
        return try JSONSerialization.jsonObject(with: data)
    }

    private func items(_ owner: String, _ day: String) async throws -> [[String: Any]] {
        let plan = try await api("/api/day-plan?user_id=\(owner)&date=\(day)") as! [String: Any]
        return plan["items"] as? [[String: Any]] ?? []
    }

    /// 조건이 맞을 때까지 서버를 다시 읽는다.
    private func waitForItems(_ owner: String, _ day: String, until done: ([[String: Any]]) -> Bool) async throws -> [[String: Any]] {
        var rows: [[String: Any]] = []
        for _ in 0..<16 {
            rows = try await items(owner, day)
            if done(rows) { break }
            try await Task.sleep(for: .milliseconds(500))
        }
        return rows
    }

    private func days() async throws -> (today: String, tomorrow: String) {
        let today = (try await api("/api/today?user_id=probe") as! [String: Any])["date"] as! String
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = TimeZone(identifier: "Asia/Seoul")
        formatter.dateFormat = "yyyy-MM-dd"
        let next = formatter.date(from: today)!.addingTimeInterval(36 * 3600)
        return (today, formatter.string(from: next))
    }

    @MainActor
    func testDayTodoCheckIsSavedOnServer() async throws {
        do { _ = try await api("/health") } catch { throw XCTSkip("Start a disposable backend on port 8767.") }
        continueAfterFailure = false
        let owner = "ios-home-day-" + UUID().uuidString
        let day = try await days()
        let row = try await api("/api/day-plan/items", method: "POST", body: ["user_id": owner, "date": day.today, "title": "책 반납"]) as! [String: Any]
        let id = row["id"] as! String

        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner, "-aria_home_mode", "day"]
        app.launch()
        XCTAssertTrue(app.staticTexts["오늘 흐름"].waitForExistence(timeout: 10))
        let todo = app.buttons["home-todo-plan:" + id]
        XCTAssertTrue(todo.waitForExistence(timeout: 10))
        app.scrollIntoContentArea(todo, top: 120)
        todo.tap()
        let saved = try await waitForItems(owner, day.today) { $0.first?["completed_at"] is String }
        XCTAssertNotNil(saved.first?["completed_at"] as? String)

        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.name = "홈 아침 - 할 일 체크"; shot.lifetime = .keepAlways; add(shot)
    }

    @MainActor
    func testNightMoveMoodTomorrowTodoAndSleep() async throws {
        do { _ = try await api("/health") } catch { throw XCTSkip("Start a disposable backend on port 8767.") }
        continueAfterFailure = false
        let owner = "ios-home-night-" + UUID().uuidString
        let day = try await days()
        let row = try await api("/api/day-plan/items", method: "POST", body: ["user_id": owner, "date": day.today, "title": "과제 제출"]) as! [String: Any]
        let id = row["id"] as! String

        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner, "-aria_home_mode", "night"]
        app.launch()
        XCTAssertTrue(app.staticTexts["오늘 돌아보기"].waitForExistence(timeout: 10))

        // 남은 할 일을 내일로 넘긴다.
        let move = app.buttons["night-move-" + id]
        XCTAssertTrue(move.waitForExistence(timeout: 10))
        move.tap()
        let moved = try await waitForItems(owner, day.tomorrow) { !$0.isEmpty }
        XCTAssertEqual(moved.map { $0["title"] as? String }, ["과제 제출"])
        let left = try await waitForItems(owner, day.today) { $0.isEmpty }
        XCTAssertTrue(left.isEmpty)

        // 오늘 하루 기분을 남긴다.
        let good = app.buttons["night-mood-8"]
        XCTAssertTrue(good.waitForExistence(timeout: 5))
        good.tap()
        let selected = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isSelected == true"), object: good)
        await fulfillment(of: [selected], timeout: 8)

        // 아래 입력창은 내일 할 일로 담는다.
        let draft = app.descendants(matching: .any).matching(identifier: "tomorrow-draft").firstMatch
        XCTAssertTrue(draft.waitForExistence(timeout: 5))
        draft.tap()
        draft.typeText("세탁소 들르기")
        app.buttons["tomorrow-add"].tap()
        let added = try await waitForItems(owner, day.tomorrow) { $0.count == 2 }
        XCTAssertEqual(Set(added.compactMap { $0["title"] as? String }), ["과제 제출", "세탁소 들르기"])
        XCTAssertTrue(app.staticTexts["세탁소 들르기"].waitForExistence(timeout: 8))

        // 취침 기록을 시작한다.
        let sleep = app.buttons["night-sleep"]
        XCTAssertTrue(sleep.waitForExistence(timeout: 5))
        app.scrollIntoContentArea(sleep, top: 120)
        sleep.tap()
        XCTAssertTrue(app.staticTexts["취침 기록 중이에요. 잘 자요."].waitForExistence(timeout: 8))

        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.name = "홈 밤 - 넘기기·기분·취침"; shot.lifetime = .keepAlways; add(shot)
    }
}
