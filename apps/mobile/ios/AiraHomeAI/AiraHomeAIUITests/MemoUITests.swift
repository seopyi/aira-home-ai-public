import XCTest

final class MemoUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"

    @MainActor
    func testAddsAndChecksDailyTaskAndShoppingItem() async throws {
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        } catch {
            throw XCTSkip("Start a disposable backend on port 8767.")
        }
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", "memo-ui-" + UUID().uuidString]
        app.launch()

        let tab = app.buttons["메모"]
        XCTAssertTrue(tab.waitForExistence(timeout: 8))
        tab.tap()
        add("책 반납", to: app)
        let task = app.buttons.matching(NSPredicate(format: "label == %@", "책 반납 완료")).firstMatch
        XCTAssertTrue(task.waitForExistence(timeout: 8))
        task.tap()
        let checked = XCTNSPredicateExpectation(predicate: NSPredicate(format: "value ENDSWITH %@", " 체크"), object: task)
        await fulfillment(of: [checked], timeout: 8)

        app.segmentedControls["memo-section"].buttons["장보기"].tap()
        add("우유 1팩", to: app)
        let milk = app.buttons.matching(NSPredicate(format: "label == %@", "우유 1팩 구매 완료")).firstMatch
        XCTAssertTrue(milk.waitForExistence(timeout: 8))
        milk.tap()
        XCTAssertTrue(app.staticTexts["장보기 목록이 비었어요."].waitForExistence(timeout: 8))
        let purchased = app.buttons["구매 완료"]
        XCTAssertTrue(purchased.waitForExistence(timeout: 8))
        purchased.tap()
        let undo = app.buttons.matching(NSPredicate(format: "label == %@", "우유 1팩 구매 완료 취소")).firstMatch
        XCTAssertTrue(undo.waitForExistence(timeout: 8))
        undo.tap()
        XCTAssertTrue(milk.waitForExistence(timeout: 8))
    }

    @MainActor
    private func add(_ text: String, to app: XCUIApplication) {
        let field = app.textFields["memo-draft"].exists ? app.textFields["memo-draft"] : app.textViews["memo-draft"]
        XCTAssertTrue(field.waitForExistence(timeout: 8))
        field.tap()
        field.typeText(text)
        let add = app.buttons["memo-add"]
        XCTAssertTrue(add.isHittable)
        add.tap()
    }
}
