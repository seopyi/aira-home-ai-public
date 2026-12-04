import XCTest

/// 메모 탭: 키보드가 올라오면 탭바가 내려가고, ARIA가 못 나눈 글은 입력칸으로 돌아와 직접 고른다.
final class MemoChoiceUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"

    @MainActor
    func testKeyboardHidesTabBarAndUnplacedMemoComesBackToChoose() async throws {
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        } catch {
            throw XCTSkip("Start a disposable backend on port 8767.")
        }
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", "memo-choice-" + UUID().uuidString]
        app.launch()

        let tab = app.buttons["메모"]
        XCTAssertTrue(tab.waitForExistence(timeout: 8))
        tab.tap()
        let field = app.textFields["memo-draft"].exists ? app.textFields["memo-draft"] : app.textViews["memo-draft"]
        XCTAssertTrue(field.waitForExistence(timeout: 8))
        field.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 8))
        XCTAssertTrue(waitUntilGone(tab), "키보드가 올라오면 탭바가 내려가야 한다")
        field.typeText("아아아앙")
        save(app, "1-keyboard-up")

        app.buttons["memo-send"].tap()
        let ask = app.staticTexts["ARIA가 담을 곳을 정하지 못했어요. 골라 주세요."]
        XCTAssertTrue(ask.waitForExistence(timeout: 15))
        XCTAssertEqual(field.value as? String, "아아아앙")
        XCTAssertTrue(tab.waitForExistence(timeout: 8), "키보드가 내려가면 탭바가 돌아와야 한다")
        XCTAssertFalse(app.buttons["open-pending-inputs"].exists, "못 나눈 글이 처리 대기에 쌓이면 안 된다")
        save(app, "2-choose")

        app.buttons["memo-add-shopping"].tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label == %@", "아아아앙 구매 완료")).firstMatch.waitForExistence(timeout: 8))

        field.tap()
        field.typeText("닭가슴살 주문")
        app.buttons["memo-send"].tap()
        let chicken = app.buttons.matching(NSPredicate(format: "label == %@", "닭가슴살 구매 완료")).firstMatch
        XCTAssertTrue(chicken.waitForExistence(timeout: 15))
        save(app, "3-shopping")
    }

    private func waitUntilGone(_ element: XCUIElement) -> Bool {
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: element)
        return XCTWaiter().wait(for: [gone], timeout: 5) == .completed
    }

    @MainActor
    private func save(_ app: XCUIApplication, _ name: String) {
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }
}
