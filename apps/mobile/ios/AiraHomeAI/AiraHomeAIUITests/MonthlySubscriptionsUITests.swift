import XCTest

final class MonthlySubscriptionsUITests: XCTestCase {
    @MainActor
    func testRecordsStayUnderCalendarAndPersistAcrossRelaunch() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", "http://127.0.0.1:1/", "-aria_user_id", "subscriptions-ui-" + UUID().uuidString]
        app.launch()

        let calendar = app.buttons["캘린더"]
        XCTAssertTrue(calendar.waitForExistence(timeout: 8))
        XCTAssertFalse(app.buttons["월정액"].exists)
        openSubscriptions(in: app)
        let emptyState = app.staticTexts["아직 등록한 월정액이 없어요."]
        XCTAssertTrue(emptyState.waitForExistence(timeout: 5))
        let total = app.staticTexts["monthly-subscription-total"]

        add(in: app, name: "Video plan", amount: "17000", day: "15")
        add(in: app, name: "Music plan", amount: "8000")
        XCTAssertEqual(total.label, "25,000원")
        XCTAssertTrue(app.staticTexts["17,000원 · 매월 15일"].exists)

        app.terminate()
        app.launch()
        openSubscriptions(in: app)
        XCTAssertTrue(total.waitForExistence(timeout: 5))
        XCTAssertEqual(total.label, "25,000원")

        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Monthly subscriptions list"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        let music = app.staticTexts["Music plan"]
        XCTAssertTrue(music.exists)
        music.tap()
        let name = app.textFields["monthly-subscription-name"]
        XCTAssertTrue(name.waitForExistence(timeout: 5))
        name.tap()
        name.typeText(" Plus")
        app.buttons["monthly-subscription-save"].tap()
        XCTAssertTrue(app.staticTexts["Music plan Plus"].waitForExistence(timeout: 5))
        XCTAssertEqual(total.label, "25,000원")

        app.staticTexts["Music plan Plus"].tap()
        app.buttons["월정액 삭제"].tap()
        app.alerts.buttons["삭제"].tap()
        XCTAssertTrue(total.waitForExistence(timeout: 5))
        XCTAssertEqual(total.label, "17,000원")
        XCTAssertFalse(app.staticTexts["Music plan Plus"].exists)
    }

    @MainActor
    private func openSubscriptions(in app: XCUIApplication) {
        // 월정액은 설정 → 더 보기로 옮겼다.
        let settings = app.buttons["open-settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 8))
        settings.tap()
        let open = app.buttons["open-monthly-subscriptions"]
        XCTAssertTrue(open.waitForExistence(timeout: 5))
        open.tap()
    }

    @MainActor
    private func add(in app: XCUIApplication, name: String, amount: String, day: String? = nil) {
        app.buttons["add-monthly-subscription"].tap()
        let title = app.textFields["monthly-subscription-name"]
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        title.tap()
        title.typeText(name)
        let price = app.textFields["monthly-subscription-amount"]
        price.tap()
        price.typeText(amount)
        if let day {
            let field = app.textFields["monthly-subscription-day"]
            field.tap()
            field.typeText(day)
        }
        // 아래에 깔린 설정 화면에도 "저장"이 있어 식별자로 고른다.
        app.buttons["monthly-subscription-save"].tap()
        XCTAssertTrue(app.staticTexts[name].waitForExistence(timeout: 5))
    }
}
