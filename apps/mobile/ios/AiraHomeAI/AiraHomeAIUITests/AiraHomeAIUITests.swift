//
//  AiraHomeAIUITests.swift
//  AiraHomeAIUITests
//
//  Created by LeeHoseop on 4/11/26.
//

import XCTest

final class AiraHomeAIUITests: XCTestCase {

    override func setUpWithError() throws {
        // Put setup code here. This method is called before the invocation of each test method in the class.

        // In UI tests it is usually best to stop immediately when a failure occurs.
        continueAfterFailure = false

        // In UI tests it’s important to set the initial state - such as interface orientation - required for your tests before they run. The setUp method is a good place to do this.
    }

    override func tearDownWithError() throws {
        // Put teardown code here. This method is called after the invocation of each test method in the class.
    }

    @MainActor
    func testGoalsTabOpens() throws {
        let app = XCUIApplication()
        app.launch()

        app.openMore("more-goals")

        XCTAssertTrue(app.staticTexts["오늘 챙길 것"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["내일 할 일은 미리 적고, 했을 때 가볍게 체크해요."].exists)

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Goals tab"
        screenshot.lifetime = .keepAlways
        add(screenshot)
    }

    @MainActor
    func testWakeReportAppearsOnTimelineWithoutBedtime() async throws {
        let address = "http://127.0.0.1:8768"
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Start a disposable ARIA backend on port 8768 for this integration test.") }

        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", "wake-ui-" + UUID().uuidString]
        app.launch()
        let input = app.assistantInput
        XCTAssertTrue(input.waitForExistence(timeout: 8))
        input.tap()
        input.typeText("내가 지금일어났어")
        app.buttons["assistant-send"].tap()
        // 답변은 홈 맨 위 ARIA 한 줄(대화 기록을 여는 버튼)에 나온다.
        let answer = app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "기상으로 타임라인에 기록했어요")).firstMatch
        XCTAssertTrue(answer.waitForExistence(timeout: 10))
        app.openMore("more-timeline")
        XCTAssertTrue(app.staticTexts["기상"].waitForExistence(timeout: 10))
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Wake report on timeline"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        let visible = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isHittable == true"), object: app.staticTexts["기상"])
        XCTAssertEqual(XCTWaiter.wait(for: [visible], timeout: 5), .completed)
        XCTAssertTrue(app.staticTexts["생활 기록"].exists)
        XCTAssertFalse(app.keyboards.firstMatch.exists)
        let clock = app.staticTexts["timeline-time-now-anchor"]
        XCTAssertTrue(clock.exists)
        XCTAssertGreaterThanOrEqual(clock.frame.minX, 0)
        XCTAssertLessThanOrEqual(clock.frame.maxX, app.frame.maxX)
    }

    @MainActor
    func testTimelineDenseEntriesStaySeparate() async throws {
        try await checkDenseTimeline(largeText: false)
    }

    @MainActor
    func testTimelineLargeTextStaysInsideScreen() async throws {
        try await checkDenseTimeline(largeText: true)
    }

    @MainActor
    private func checkDenseTimeline(largeText: Bool) async throws {
        let address = "http://127.0.0.1:8768"
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Start a disposable ARIA backend on port 8768.") }
        let user = try await seedTimeline(address: address)
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", user]
        if largeText { app.launchArguments += ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryXXXL"] }
        app.launch()
        app.openMore("more-timeline")
        let first = app.staticTexts["내일 준비물과 약 챙기기"]
        let second = app.staticTexts["세탁물 정리하고 충전기 연결하기"]
        XCTAssertTrue(first.waitForExistence(timeout: 10))
        XCTAssertTrue(second.exists)
        let scroll = app.scrollViews["timeline-scroll"]
        for _ in 0..<5 where !second.isHittable { scroll.swipeUp() }
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = largeText ? "Large text timeline" : "Dense timeline layout"
        screenshot.lifetime = .keepAlways
        add(screenshot)
        XCTAssertFalse(first.frame.intersects(second.frame), "동시에 기록된 항목의 글자가 겹치면 안 됩니다.")
        XCTAssertTrue(second.isHittable)
        XCTAssertGreaterThanOrEqual(second.frame.minX, 0)
        XCTAssertLessThanOrEqual(second.frame.maxX, app.frame.maxX)
        XCTAssertTrue(app.staticTexts["종일 · 시간 미정"].exists)
    }

    private func seedTimeline(address: String) async throws -> String {
        let user = "timeline-layout-" + UUID().uuidString
        let formatter = DateFormatter()
        formatter.timeZone = TimeZone(identifier: "Asia/Seoul")
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        let at = Date().addingTimeInterval(600)
        let time = formatter.string(from: at)
        func post(_ path: String, _ values: [String: Any]) async throws {
            var body = values
            body["user_id"] = user
            var request = URLRequest(url: URL(string: address + path)!)
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            let (_, response) = try await URLSession.shared.data(for: request)
            XCTAssertTrue((200..<300).contains((response as? HTTPURLResponse)?.statusCode ?? 0))
        }
        for title in ["저녁 운동과 스트레칭 마무리", "오늘 배운 내용 복습하고 정리하기", "내일 아침 일정과 준비물 확인하기"] {
            try await post("/api/events", ["title": title, "start_at": time, "end_at": formatter.string(from: at.addingTimeInterval(1800)), "location": "집에서 오늘 하루 정리"])
        }
        for title in ["내일 준비물과 약 챙기기", "세탁물 정리하고 충전기 연결하기"] {
            try await post("/api/alarms", ["title": title, "trigger_at": time])
        }
        try await post("/api/sleep/end", ["recorded_at": time])
        try await post("/api/tasks", ["title": "정해진 시간 없이 책상 정리하고 쓰레기 분리수거하기"])
        let day = String(time.prefix(10))
        try await post("/api/events", ["title": "하루 동안 챙길 일", "start_at": day + "T00:00:00", "end_at": day + "T23:59:59", "is_all_day": 1])
        return user
    }

    @MainActor
    func testCalendarEventCreateEditDelete() async throws {
        // A separate disposable backend must be running for this test.
        let address = "http://127.0.0.1:8766"
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Start a disposable ARIA backend on port 8766 for this integration test.") }

        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", "ios-ui-validation"]
        app.launch()
        app.buttons["캘린더"].tap()
        app.buttons["calendar-add"].tap()
        // 추가 줄에 적은 제목이 일정 편집 화면으로 넘어간다.
        let draft = app.textFields["calendar-add-draft"]
        XCTAssertTrue(draft.waitForExistence(timeout: 5))
        draft.tap()
        draft.typeText("모바일 연동 검증")
        app.buttons["calendar-add-submit"].tap()
        let title = app.textFields["event-title"]
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        XCTAssertEqual(title.value as? String, "모바일 연동 검증")
        app.buttons["event-save"].tap()

        let row = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "event-")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        for _ in 0..<3 where !row.isHittable { app.swipeUp() }
        row.tap()
        app.buttons["event-edit"].tap()
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        title.tap()
        title.typeText(" 수정")
        app.buttons["event-save"].tap()
        XCTAssertTrue(app.staticTexts["모바일 연동 검증 수정"].waitForExistence(timeout: 10))

        // 수정 뒤에도 줄은 펼쳐진 채로 남는다. 닫혀 있으면 다시 펼친다.
        if !app.buttons["event-delete"].waitForExistence(timeout: 3) { row.tap() }
        app.buttons["event-delete"].tap()
        app.buttons["일정 삭제"].tap()
        XCTAssertTrue(app.buttons["calendar-add"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["event-delete"].waitForExistence(timeout: 3))

        let (data, _) = try await URLSession.shared.data(from: URL(string: address + "/api/events?user_id=ios-ui-validation")!)
        let events = try JSONSerialization.jsonObject(with: data) as? [[String: Any]]
        XCTAssertEqual(events?.count, 0)
    }

    @MainActor
    func testOfflineInputSurvivesAppRestart() throws {
        let app = XCUIApplication()
        let owner = "offline-" + UUID().uuidString
        app.launchArguments = ["-aria_server_url", "http://127.0.0.1:8799/", "-aria_user_id", owner]
        app.launch()
        let input = app.assistantInput
        XCTAssertTrue(input.waitForExistence(timeout: 8))
        input.tap()
        input.typeText("내일 9시 도서관 가기")
        app.buttons["assistant-send"].tap()
        XCTAssertTrue(app.buttons["open-pending-inputs"].waitForExistence(timeout: 8))
        app.terminate()
        app.launch()
        let pending = app.buttons["open-pending-inputs"]
        XCTAssertTrue(pending.waitForExistence(timeout: 8))
        pending.tap()
        XCTAssertTrue(app.staticTexts["내일 9시 도서관 가기"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "retry-pending-")).count, 1)
        app.buttons["닫기"].tap()
    }

    @MainActor
    func testCalendarMonthSurvivesTabSwitch() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", "http://127.0.0.1:8766/", "-aria_user_id", "calendar-navigation"]
        app.launch()
        app.buttons["캘린더"].tap()
        let month = app.staticTexts["calendar-month"]
        XCTAssertTrue(month.waitForExistence(timeout: 5))
        let initial = month.label
        app.buttons["다음 달"].tap()
        let selected = month.label
        XCTAssertNotEqual(initial, selected)
        app.openMore("more-goals")
        app.buttons["캘린더"].tap()
        XCTAssertTrue(month.waitForExistence(timeout: 5))
        XCTAssertEqual(month.label, selected)
    }

    @MainActor
    func testLaunchPerformance() throws {
        // This measures how long it takes to launch your application.
        measure(metrics: [XCTApplicationLaunchMetric()]) {
            XCUIApplication().launch()
        }
    }
}
