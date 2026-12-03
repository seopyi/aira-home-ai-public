import XCTest

final class LifestylePlanUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"
    private let owner = "ios-lifestyle-plan"

    private func rows(user: String? = nil) async throws -> [[String: Any]] {
        let url = URL(string: address + "/api/goals?user_id=" + (user ?? owner) + "&status=&include_archived=true")!
        let (data, response) = try await URLSession.shared.data(from: url)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return try JSONSerialization.jsonObject(with: data) as! [[String: Any]]
    }

    @MainActor
    private func reveal(_ element: XCUIElement, app: XCUIApplication) {
        for _ in 0..<12 {
            if element.exists {
                let frame = element.frame
                if !frame.isEmpty && frame.minY >= 140 && frame.maxY < app.frame.height - 100 { return }
                if !frame.isEmpty && frame.maxY < 140 { app.swipeDown(); continue }
            }
            app.swipeUp()
        }
    }

    @MainActor
    func testActualPlanDetailsEditingAndOldArchive() async throws {
        let initial: [[String: Any]]
        do { initial = try await rows() }
        catch { throw XCTSkip("Start the disposable plan backend with ios-lifestyle-plan fixtures.") }
        guard initial.count == 18 else { throw XCTSkip("Requires the 17 practices and one archived legacy fixture.") }
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", owner]
        app.launch()
        app.openMore("more-goals")
        let plan = app.buttons["lifestyle-plan-details"]
        XCTAssertTrue(plan.waitForExistence(timeout: 10))
        XCTAssertTrue(plan.label.contains("10월 24일 한 달 목표"))
        for row in initial where row["status"] as? String == "active" {
            XCTAssertFalse(app.buttons["goal-details-" + (row["id"] as! String)].exists)
        }
        let root = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        root.name = "꾸준히 - 한 달 목표 폴더 하나"; root.lifetime = .keepAlways; add(root)
        reveal(plan, app: app); plan.tap()
        let folderBar = app.navigationBars.matching(NSPredicate(format: "identifier CONTAINS %@", "한 달 목표")).firstMatch
        XCTAssertTrue(folderBar.waitForExistence(timeout: 5))
        XCTAssertTrue(folderBar.identifier.contains("10월 24일 한 달 목표"))
        XCTAssertTrue(app.buttons["plan-open-all"].waitForExistence(timeout: 5)); app.buttons["plan-open-all"].tap()
        let food = app.buttons["식단"]
        XCTAssertTrue(food.waitForExistence(timeout: 5)); food.tap()
        let breakfast = app.buttons["lifestyle-entry-breakfast"]
        XCTAssertTrue(breakfast.waitForExistence(timeout: 5)); reveal(breakfast, app: app); breakfast.tap()
        XCTAssertTrue(app.navigationBars["내가 쌓은 날들"].waitForExistence(timeout: 5))
        let menu = app.staticTexts["practice-description-part-1"]
        XCTAssertTrue(menu.waitForExistence(timeout: 5))
        XCTAssertTrue(menu.label.contains("그릭요거트 200g"))
        app.buttons["practice-open-settings"].tap()
        let editor = app.textViews["practice-description-editor"]
        XCTAssertTrue(editor.waitForExistence(timeout: 5)); reveal(editor, app: app)
        editor.tap(); editor.typeText("상세 수정 확인. ")
        let save = app.buttons["save-practice-settings"]
        XCTAssertTrue(save.waitForExistence(timeout: 5)); save.tap()
        XCTAssertTrue(app.staticTexts["설정을 저장했어요"].waitForExistence(timeout: 8))
        let edited = try await rows().first { $0["title"] as? String == "아침 식사" }
        XCTAssertTrue((edited?["description"] as? String)?.contains("상세 수정 확인") == true)
        app.navigationBars["이름 · 알림 설정"].buttons["닫기"].tap()
        app.navigationBars["내가 쌓은 날들"].buttons["닫기"].tap()
        let movement = app.buttons["운동·회복"]
        reveal(movement, app: app); movement.tap()
        let exercise = app.buttons["lifestyle-entry-exercise"]
        reveal(exercise, app: app); exercise.tap()
        XCTAssertTrue(app.navigationBars["내가 쌓은 날들"].waitForExistence(timeout: 5))
        let sets = app.staticTexts["practice-description-part-2"]
        for _ in 0..<5 where !sets.exists { app.swipeUp() }
        XCTAssertTrue(sets.waitForExistence(timeout: 5))
        XCTAssertTrue(sets.label.contains("체스트프레스 3×8~12"))
        let image = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        image.name = "생활 계획 운동 세트와 상세"; image.lifetime = .keepAlways; add(image)
        app.navigationBars["내가 쌓은 날들"].buttons["닫기"].tap()
        folderBar.buttons["닫기"].tap()
        let stored = app.buttons["보관한 이전 실천 · 1"]
        reveal(stored, app: app); stored.tap()
        let old = try XCTUnwrap(initial.first { $0["status"] as? String == "archived" }?["id"] as? String)
        let details = app.buttons["goal-details-" + old]
        reveal(details, app: app); details.tap()
        XCTAssertTrue(app.staticTexts["보관된 이전 계획 · 알림 꺼짐"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["practice-description-part-0"].label.contains("기존 백엔드 상세 보존"))
        let finalRows = try await rows()
        XCTAssertEqual(finalRows.first { $0["id"] as? String == old }?["status"] as? String, "archived")
    }

    @MainActor
    func testTodayCheckAndAddingAPracticeStayInsideTheFolder() async throws {
        do { _ = try await rows() } catch { throw XCTSkip("Start the disposable folder backend.") }
        let user = "ios-plan-today-" + UUID().uuidString.prefix(8)
        let formatter = DateFormatter(); formatter.timeZone = TimeZone(identifier: "Asia/Seoul"); formatter.dateFormat = "yyyy-MM-dd"
        let day = formatter.string(from: Date())
        for (suffix, title, time, status) in [("study", "공부", "09:30", "active"), ("lunch", "점심 식사", "12:00", "active"), ("exercise", "운동", "20:00", "active"), ("care", "샤워·보습", "21:10", "paused"), ("bed", "취침", "23:00", "archived")] {
            let item = try await send("/api/goals", method: "POST", body: ["user_id": user, "title": title, "source": "api", "source_ref": "lifestyle-reset-today:" + suffix,
                                                                         "starts_on": day, "ends_on": "2099-12-31", "preferred_time": time, "reminder_weekdays": Array(0...6)])
            if status != "active" { _ = try await send("/api/goals/" + (item["id"] as! String) + "?user_id=" + user, method: "PATCH", body: ["status": status]) }
        }
        let initial = try await rows(user: user)
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", user]
        app.launch(); app.openMore("more-goals")
        let folder = app.buttons["lifestyle-plan-details"]
        XCTAssertTrue(folder.waitForExistence(timeout: 10)); folder.tap()
        let study = app.buttons["lifestyle-entry-study"]
        let lunch = app.buttons["lifestyle-entry-lunch"]
        let exercise = app.buttons["lifestyle-entry-exercise"]
        XCTAssertTrue(study.waitForExistence(timeout: 5)); XCTAssertTrue(lunch.exists); XCTAssertTrue(exercise.exists)
        XCTAssertLessThan(study.frame.minY, lunch.frame.minY); XCTAssertLessThan(lunch.frame.minY, exercise.frame.minY)
        XCTAssertFalse(app.buttons["lifestyle-entry-care"].exists); XCTAssertFalse(app.buttons["lifestyle-entry-bed"].exists)
        let identity = try XCTUnwrap(initial.first { ($0["source_ref"] as? String)?.hasSuffix(":study") == true }?["id"] as? String)
        let check = app.buttons["plan-checkin-" + identity]
        check.tap()
        XCTAssertTrue(app.staticTexts["오늘 실천 완료"].waitForExistence(timeout: 8))
        let recorded = try await rows(user: user).first { $0["id"] as? String == identity }
        XCTAssertEqual((recorded?["practice_summary"] as? [String: Any])?["today_status"] as? String, "practice")
        let today = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        today.name = "목표 폴더 - 시간순 오늘 체크"; today.lifetime = .keepAlways; add(today)
        app.segmentedControls["plan-sections"].buttons["전체 계획"].tap()
        XCTAssertTrue(app.buttons["lifestyle-entry-care"].waitForExistence(timeout: 5))
        let archived = app.buttons["lifestyle-entry-bed"]
        reveal(archived, app: app); XCTAssertTrue(archived.exists)
        app.buttons["목표 안에 실천 추가"].tap()
        XCTAssertTrue(app.buttons["도서관 가기"].waitForExistence(timeout: 5)); app.buttons["도서관 가기"].tap()
        app.buttons["save-practice-toolbar"].tap()
        let folderBar = app.navigationBars.matching(NSPredicate(format: "identifier CONTAINS %@", "한 달 목표")).firstMatch
        XCTAssertTrue(folderBar.waitForExistence(timeout: 8))
        let updated = try await rows(user: user)
        XCTAssertEqual(updated.count, 6)
        let added = try XCTUnwrap(updated.first { $0["title"] as? String == "도서관 가기" })
        XCTAssertTrue((added["source_ref"] as? String)?.hasPrefix("lifestyle-reset-today:") == true)
        XCTAssertEqual(added["starts_on"] as? String, initial[0]["starts_on"] as? String)
        folderBar.buttons["닫기"].tap()
        XCTAssertTrue(folder.waitForExistence(timeout: 5))
        XCTAssertEqual(app.buttons.matching(identifier: "lifestyle-plan-details").count, 1)
        XCTAssertFalse(app.buttons["goal-details-" + (added["id"] as! String)].exists)
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "보관한 이전 실천")).firstMatch.exists)
    }

    private func send(_ path: String, method: String, body: [String: Any]) async throws -> [String: Any] {
        var request = URLRequest(url: URL(string: address + path)!)
        request.httpMethod = method; request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await URLSession.shared.data(for: request)
        XCTAssertTrue((200..<300).contains((response as? HTTPURLResponse)?.statusCode ?? 0))
        return try JSONSerialization.jsonObject(with: data) as! [String: Any]
    }
}
