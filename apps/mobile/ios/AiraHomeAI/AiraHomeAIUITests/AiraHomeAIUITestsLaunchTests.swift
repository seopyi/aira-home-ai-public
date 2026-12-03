//
//  AiraHomeAIUITestsLaunchTests.swift
//  AiraHomeAIUITests
//
//  Created by LeeHoseop on 4/11/26.
//

import XCTest

final class AiraHomeAIUITestsLaunchTests: XCTestCase {

    override class var runsForEachTargetApplicationUIConfiguration: Bool {
        true
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    override func tearDown() async throws {
        // 가로 구성으로도 실행되므로, 뒤따르는 테스트가 가로 화면에서 돌지 않게 세로로 되돌린다.
        await MainActor.run { XCUIDevice.shared.orientation = .portrait }
    }

    @MainActor
    func testLaunch() throws {
        let app = XCUIApplication()
        app.launch()

        // Insert steps here to perform after app launch but before taking a screenshot,
        // such as logging into a test account or navigating somewhere in the app
        // XCUIAutomation Documentation
        // https://developer.apple.com/documentation/xcuiautomation

        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = "Launch Screen"
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
