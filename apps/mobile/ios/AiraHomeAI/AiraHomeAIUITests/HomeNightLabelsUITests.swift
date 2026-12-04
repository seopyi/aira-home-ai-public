import XCTest

/// 밤 화면의 "내일"에는 실제 날짜가 붙는다. 새벽에 안 잤으면 그 날짜가 달력 오늘이 된다.
final class HomeNightLabelsUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"

    @MainActor
    func testNightScreenNamesTheNextDayByDate() async throws {
        do {
            let (_, response) = try await URLSession.shared.data(from: URL(string: address + "/health")!)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        } catch {
            throw XCTSkip("Start a disposable backend on port 8767.")
        }
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", "night-labels-" + UUID().uuidString,
                               "-aria_home_mode", "night"]
        app.launch()

        let wake = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@ AND label CONTAINS %@", "내일(", "기상")).firstMatch
        XCTAssertTrue(wake.waitForExistence(timeout: 10))
        let next = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH %@ AND label CONTAINS %@", "내일(", "챙길 것")).firstMatch
        XCTAssertTrue(next.waitForExistence(timeout: 8))
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = "night"
        shot.lifetime = .keepAlways
        add(shot)
    }
}
