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
    func testLaunchPerformance() throws {
        // This measures how long it takes to launch your application.
        measure(metrics: [XCTApplicationLaunchMetric()]) {
            XCUIApplication().launch()
        }
    }
}
