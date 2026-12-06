import XCTest

/// 바탕화면 메모 → [일정으로 등록] → 확인 화면 → 등록을 실제 서버와 끝까지 확인한다.
///
/// 일회용 백엔드가 있을 때만 돈다. 메모를 먼저 넣어 두고 넘긴다:
/// ```
/// curl -s -X PUT http://127.0.0.1:8771/api/notes/memo -H 'Content-Type: application/json' \
///   -d '{"user_id":"simtest","body":"모레 3시 병원\n우유 사기","base_version":0}'
/// TEST_RUNNER_ARIA_TEST_SERVER=http://127.0.0.1:8771 TEST_RUNNER_ARIA_TEST_USER=simtest xcodebuild test ...
/// ```
final class MemoScheduleUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testRegisterDatedMemoLinesFromDeskNotes() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let server = environment["ARIA_TEST_SERVER"], !server.isEmpty else {
            throw XCTSkip("Set ARIA_TEST_SERVER (disposable backend with a seeded memo) to run this integration test.")
        }
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", server + "/", "-aria_user_id", environment["ARIA_TEST_USER"] ?? "simtest"]
        app.launch()

        let home = app.buttons["ARIA"]
        XCTAssertTrue(home.waitForExistence(timeout: 10))
        home.tap()
        let settings = app.buttons["open-settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 8))
        settings.tap()
        let notes = app.buttons["open-desk-notes"]
        XCTAssertTrue(notes.waitForExistence(timeout: 8))
        for _ in 0..<6 where !notes.isHittable { app.scrollViews.firstMatch.swipeUp(velocity: .slow) }
        notes.tap()

        let schedule = app.buttons["desk-note-schedule"]
        XCTAssertTrue(schedule.waitForExistence(timeout: 10))
        XCTAssertTrue(NSPredicate(format: "isEnabled == true").evaluate(with: schedule))
        attach("Desk notes")
        schedule.tap()

        let apply = app.buttons["memo-schedule-apply"]
        XCTAssertTrue(apply.waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "병원")).firstMatch.waitForExistence(timeout: 5))
        attach("Candidates")
        apply.tap()

        let status = app.staticTexts["desk-note-status"]
        XCTAssertTrue(status.waitForExistence(timeout: 10))
        let done = NSPredicate(format: "label CONTAINS %@", "등록했어요")
        expectation(for: done, evaluatedWith: status)
        waitForExpectations(timeout: 10)
        attach("Registered")

        // 같은 메모로 다시 열면 이미 등록한 줄로 보인다.
        schedule.tap()
        XCTAssertTrue(app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "이미 등록함")).firstMatch.waitForExistence(timeout: 10))
        attach("Already registered")
    }

    @MainActor
    private func attach(_ name: String) {
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }
}
