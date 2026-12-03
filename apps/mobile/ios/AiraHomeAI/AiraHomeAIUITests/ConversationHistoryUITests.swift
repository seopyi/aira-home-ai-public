import XCTest

final class ConversationHistoryUITests: XCTestCase {
    override func setUpWithError() throws { continueAfterFailure = false }

    @MainActor
    func testHomePreviewOpensFullConversationAndSurvivesPolling() async throws {
        let address = "http://127.0.0.1:8774"
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.cannotConnectToHost) }
        } catch { throw XCTSkip("Run .venv/bin/python tests/fixtures/conversation_ui_server.py first.") }

        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", "recent-conversation-ui", "-aria_start_screen", "6"]
        app.launch()
        let all = app.buttons["open-conversation-history"]
        XCTAssertTrue(all.waitForExistence(timeout: 10))
        for _ in 0..<6 where !all.isHittable { app.swipeUp() }
        XCTAssertTrue(all.isHittable)
        let previews = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "conversation-preview-"))
        XCTAssertEqual(previews.count, 3)
        let firstID = previews.element(boundBy: 0).identifier
        let oldestID = previews.element(boundBy: 2).identifier
        let compact = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        compact.name = "Compact recent conversation previews"
        compact.lifetime = .keepAlways
        add(compact)

        all.tap()
        XCTAssertTrue(app.navigationBars["대화 기록"].waitForExistence(timeout: 5))
        let scroll = app.scrollViews["conversation-history-scroll"]
        XCTAssertTrue(scroll.exists)
        let latest = scroll.staticTexts["ARIA가 잠시 후 알려드릴게요."]
        XCTAssertTrue(latest.waitForExistence(timeout: 5))
        let latestVisible = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isHittable == true"), object: latest)
        XCTAssertEqual(XCTWaiter.wait(for: [latestVisible], timeout: 5), .completed, "모두 보기는 최신 메시지부터 읽을 수 있어야 합니다.")
        for _ in 0..<6 where !scroll.staticTexts["어제 남긴 첫 이야기"].isHittable { scroll.swipeDown() }
        XCTAssertTrue(scroll.staticTexts["어제 남긴 첫 이야기"].isHittable)
        let full = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        full.name = "Conversation history with full original messages"
        full.lifetime = .keepAlways
        add(full)
        app.buttons["닫기"].tap()
        XCTAssertTrue(app.buttons[firstID].waitForExistence(timeout: 5))
        app.buttons[oldestID].tap()
        XCTAssertTrue(app.navigationBars["대화 기록"].waitForExistence(timeout: 5))
        let selected = app.scrollViews["conversation-history-scroll"].staticTexts["오늘 할 일을 정리해 줘"]
        let selectedVisible = XCTNSPredicateExpectation(predicate: NSPredicate(format: "isHittable == true"), object: selected)
        XCTAssertEqual(XCTWaiter.wait(for: [selectedVisible], timeout: 5), .completed)
        let opened = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        opened.name = "Selected recent conversation"
        opened.lifetime = .keepAlways
        add(opened)
    }
}
