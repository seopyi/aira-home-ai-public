import XCTest

/// 기기 토큰 등록·해제를 실제 서버와 끝까지 확인하는 통합 테스트.
///
/// 일회용 백엔드와 초대 코드가 있을 때만 돈다. 맥에서 코드를 발급해 넘긴다:
/// ```
/// curl -s -X POST http://127.0.0.1:8765/server/admin/auth/invites \
///   -H 'Content-Type: application/json' -d '{"user_id":"default","preset":"iphone"}'
/// TEST_RUNNER_ARIA_TEST_SERVER=http://<맥 LAN IP>:8765 TEST_RUNNER_ARIA_INVITE_CODE=<code> xcodebuild test ...
/// ```
/// 127.0.0.1로 붙으면 서버가 "이 Mac 직접 요청"으로 보고 인증 기록을 남기지 않으므로 LAN IP를 쓴다.
final class DeviceAuthUITests: XCTestCase {
    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    func testRegisterWithInviteCodeThenUnregister() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let server = environment["ARIA_TEST_SERVER"], let invite = environment["ARIA_INVITE_CODE"],
              !server.isEmpty, !invite.isEmpty else {
            throw XCTSkip("Set ARIA_TEST_SERVER and ARIA_INVITE_CODE (disposable backend) to run this integration test.")
        }
        let app = XCUIApplication()
        app.launchArguments = ["-aria_server_url", server + "/", "-aria_user_id", "default"]
        app.launch()
        openSettings(app)

        // 이전 실행에서 남은 등록이 있으면 먼저 해제한다.
        let unregister = app.buttons["device-auth-unregister"]
        if unregister.waitForExistence(timeout: 3) {
            reveal(unregister, in: app)
            unregister.tap()
        }

        let code = app.textFields["device-auth-invite-code"]
        XCTAssertTrue(code.waitForExistence(timeout: 8))
        reveal(code, in: app)

        // 틀린 코드: 서버 문장이 그대로 보인다.
        code.tap()
        code.typeText("AAAA-AAAA-AAAA-AAAA")
        tapRegister(app)
        let failure = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "초대 코드가 맞지 않거나")).firstMatch
        XCTAssertTrue(failure.waitForExistence(timeout: 10))

        // 맞는 코드: 등록되고 토큰 대신 기기 이름만 보인다.
        reveal(code, in: app)
        // 커서를 오른쪽 끝에 두고 지워야 이전 코드가 남지 않는다.
        code.coordinate(withNormalizedOffset: CGVector(dx: 0.97, dy: 0.5)).tap()
        code.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 24) + invite)
        XCTAssertEqual(code.value as? String, invite)
        tapRegister(app)
        let registered = app.staticTexts["device-auth-registered"]
        XCTAssertTrue(registered.waitForExistence(timeout: 10))
        XCTAssertFalse(registered.label.contains("aria_dev_"))
        let screenshot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        screenshot.name = "Device registered"
        screenshot.lifetime = .keepAlways
        add(screenshot)

        // 다시 켜서 홈 새로고침 요청들이 토큰을 달고 나가게 한다.
        app.terminate()
        app.launch()
        sleep(5)
        openSettings(app)

        let unregisterAgain = app.buttons["device-auth-unregister"]
        XCTAssertTrue(unregisterAgain.waitForExistence(timeout: 8))
        reveal(unregisterAgain, in: app)
        unregisterAgain.tap()
        XCTAssertTrue(app.textFields["device-auth-invite-code"].waitForExistence(timeout: 10))
    }

    @MainActor
    private func openSettings(_ app: XCUIApplication) {
        let home = app.buttons["ARIA"]
        XCTAssertTrue(home.waitForExistence(timeout: 10))
        home.tap()
        let settings = app.buttons["open-settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 8))
        settings.tap()
    }

    @MainActor
    private func tapRegister(_ app: XCUIApplication) {
        let button = app.buttons["device-auth-register"]
        reveal(button, in: app)
        button.tap()
    }

    @MainActor
    private func reveal(_ element: XCUIElement, in app: XCUIApplication) {
        for _ in 0..<6 where !element.isHittable {
            app.scrollViews.firstMatch.swipeUp(velocity: .slow)
        }
    }
}
