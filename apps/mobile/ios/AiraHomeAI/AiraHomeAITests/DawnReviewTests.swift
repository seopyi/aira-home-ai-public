import Foundation
import Testing
@testable import AiraHomeAI

struct DawnReviewTests {
    private func seoul(_ day: Int, _ hour: Int, _ minute: Int = 0) -> Date {
        GoalReminderClock.calendar.date(from: DateComponents(year: 2026, month: 12, day: day, hour: hour, minute: minute))!
    }

    @Test func stillUpAtDawnReviewsThePreviousDay() {
        let review = HomeView.reviewDay(now: seoul(4, 3, 55), wokeToday: false)
        #expect(GoalReminderClock.day(review) == "2026-12-03")
    }

    @Test func wakeRecordOrDaytimeKeepsTheCalendarDay() {
        #expect(GoalReminderClock.day(HomeView.reviewDay(now: seoul(4, 3, 55), wokeToday: true)) == "2026-12-04")
        #expect(GoalReminderClock.day(HomeView.reviewDay(now: seoul(4, 5, 0), wokeToday: false)) == "2026-12-04")
        #expect(GoalReminderClock.day(HomeView.reviewDay(now: seoul(4, 22, 30), wokeToday: false)) == "2026-12-04")
    }

    @Test func memoDraftScopeIsSharedWithTheMemoTab() {
        #expect(MemoDraft.scope("https://aria.example/\nowner") == "https://aria.example/\nowner/memo/draft")
    }
}
