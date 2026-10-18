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

        let goalsTab = app.buttons["목표"]
        XCTAssertTrue(goalsTab.waitForExistence(timeout: 5))
        goalsTab.tap()

        XCTAssertTrue(app.staticTexts["내가 정한 목표"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["밀어붙이지 않고, 부탁한 만큼만 함께 챙겨요."].exists)

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Goals tab"
        screenshot.lifetime = .keepAlways
        add(screenshot)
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
        app.buttons["일정 추가"].tap()
        let title = app.textFields["event-title"]
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        title.tap()
        title.typeText("모바일 연동 검증")
        app.buttons["event-save"].tap()

        let row = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "event-")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        for _ in 0..<3 where !row.isHittable { app.swipeUp() }
        row.tap()
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        title.tap()
        title.typeText(" 수정")
        app.buttons["event-save"].tap()
        XCTAssertTrue(app.staticTexts["모바일 연동 검증 수정"].waitForExistence(timeout: 10))

        row.tap()
        app.buttons["일정 삭제"].tap()
        app.buttons["삭제"].tap()
        XCTAssertTrue(app.buttons["일정 추가"].waitForExistence(timeout: 10))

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
        let input = app.textViews["assistant-input"]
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
        app.buttons["목표"].tap()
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
