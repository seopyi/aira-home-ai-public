import XCTest

extension XCUIApplication {
    /// 탭에는 ARIA · 메모 · 캘린더만 있다. 타임라인·인사이트·꾸준히·오늘 상태는 설정 → 더 보기에서 연다.
    /// identifier: more-timeline, more-insight, more-goals, more-status
    @MainActor
    func openMore(_ identifier: String, file: StaticString = #filePath, line: UInt = #line) {
        let home = buttons["ARIA"]
        XCTAssertTrue(home.waitForExistence(timeout: 10), file: file, line: line)
        home.tap()
        let settings = buttons["open-settings"]
        XCTAssertTrue(settings.waitForExistence(timeout: 8), file: file, line: line)
        settings.tap()
        let row = buttons[identifier]
        XCTAssertTrue(row.waitForExistence(timeout: 8), file: file, line: line)
        row.tap()
    }

    /// 요소가 위쪽 머리줄과 아래 탭바 사이에 완전히 들어올 때까지 조금씩 민다.
    /// 탭바에 걸친 채로 누르면 요소 대신 탭이 눌린다.
    @MainActor
    func scrollIntoContentArea(_ element: XCUIElement, top: CGFloat = 145) {
        let tab = buttons["ARIA"]
        let bottom = (tab.exists ? tab.frame.minY : frame.height - 90) - 12
        for _ in 0..<14 {
            let box = element.exists ? element.frame : .zero
            if !box.isEmpty && box.minY >= top && box.maxY <= bottom { return }
            let goDown = !box.isEmpty && box.minY < top
            let start = coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
            let end = coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: goDown ? 0.68 : 0.32))
            start.press(forDuration: 0.05, thenDragTo: end)
        }
    }

    /// 홈 아래 입력창. 여러 줄 입력은 기기에 따라 textView나 textField로 잡힌다.
    @MainActor
    var assistantInput: XCUIElement {
        descendants(matching: .any).matching(identifier: "assistant-input").firstMatch
    }
}
