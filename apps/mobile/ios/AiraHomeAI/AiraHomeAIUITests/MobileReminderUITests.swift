import XCTest

final class MobileReminderUITests: XCTestCase {
    private let address = "http://127.0.0.1:8767"

    private func api(_ path: String, method: String = "GET", body: [String: Any]? = nil) async throws -> [String: Any] {
        var request = URLRequest(url: URL(string: address + path)!)
        request.httpMethod = method
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let code = (response as? HTTPURLResponse)?.statusCode, (200..<300).contains(code) else { throw URLError(.badServerResponse) }
        return try JSONSerialization.jsonObject(with: data) as! [String: Any]
    }

    @MainActor
    private func reveal(_ element: XCUIElement, app: XCUIApplication) {
        for _ in 0..<8 {
            if element.exists {
                let frame = element.frame
                if !frame.isEmpty && frame.minY >= 145 && frame.maxY < app.frame.height - 100 { return }
                if !frame.isEmpty && frame.maxY < 145 { app.swipeDown(); continue }
            }
            app.swipeUp()
        }
    }

    @MainActor
    func testAwayReservationAndBackgroundNotificationThenHome() async throws {
        do { _ = try await api("/health") }
        catch { throw XCTSkip("Start a disposable backend on port 8767.") }
        continueAfterFailure = false
        _ = try await api("/api/home-mode", method: "PATCH", body: ["mode": "home"])
        let formatter = DateFormatter()
        formatter.timeZone = TimeZone(identifier: "Asia/Seoul")
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        let created = try await api("/api/alarms", method: "POST", body: [
            "title": "헬스장 준비", "trigger_at": formatter.string(from: Date().addingTimeInterval(300)),
            "delivery_mode": "auto"
        ])
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", address + "/", "-aria_user_id", "default", "-aria_start_screen", "6"]
        app.launch()
        let away = app.buttons["home-mode-away"]
        XCTAssertTrue(away.waitForExistence(timeout: 8))
        let loaded = expectation(for: NSPredicate(format: "enabled == true"), evaluatedWith: away)
        await fulfillment(of: [loaded], timeout: 8)
        reveal(away, app: app); away.tap()
        XCTAssertTrue(app.staticTexts["외출 중에는 휴대폰 알림으로 알려줘요. 귀가하면 ‘집에 있어요’를 눌러 주세요."].waitForExistence(timeout: 8))
        let enable = app.buttons["알림 켜기"]
        if enable.waitForExistence(timeout: 3) {
            reveal(enable, app: app); enable.tap()
            let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
            let allow = springboard.alerts.buttons["Allow"]
            if allow.waitForExistence(timeout: 3) { allow.tap() }
            else if springboard.alerts.buttons["허용"].exists { springboard.alerts.buttons["허용"].tap() }
        }
        let status = app.staticTexts["mobile-reminder-status"]
        let reserved = NSPredicate(format: "label CONTAINS %@", "개 예약됨")
        let reservation = expectation(for: reserved, evaluatedWith: status)
        await fulfillment(of: [reservation], timeout: 10)
        let test = app.buttons["test-mobile-reminder"]
        reveal(test, app: app); test.tap()
        XCUIDevice.shared.press(.home)
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let banner = springboard.staticTexts["ARIA 알림 테스트"].firstMatch
        XCTAssertTrue(banner.waitForExistence(timeout: 10))
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "외출 모드 백그라운드 휴대폰 알림"; screenshot.lifetime = .keepAlways; add(screenshot)
        banner.tap()
        XCTAssertTrue(app.scrollViews["timeline-scroll"].waitForExistence(timeout: 8))
        app.openMore("more-status")
        let home = app.buttons["home-mode-home"]
        reveal(home, app: app); home.tap()
        let cancelled = expectation(for: NSPredicate(format: "label CONTAINS %@", "집 모드"), evaluatedWith: status)
        await fulfillment(of: [cancelled], timeout: 10)
        _ = try await api("/api/alarms/\(created["id"] as! String)", method: "DELETE")
    }
}
