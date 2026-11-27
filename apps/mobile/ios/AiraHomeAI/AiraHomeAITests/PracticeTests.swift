import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct PracticeTests {
    @Test func wakeLabelUsesActualWakeRatherThanTheLaterSubmissionTime() throws {
        let item = try #require(GoalItem(row: [
            "id": "wake", "title": "기상", "source_ref": "daily-check:wake",
            "practice_summary": ["today": "2026-11-06", "month": "2026-11", "month_days": 1, "total_days": 1,
                "today_status": "practice", "today_checked_at": "2026-11-06T12:00:00", "today_performed_at": "2026-11-06T09:00:00",
                "days": [], "encouragement": "기록했어요."]
        ]))
        #expect(item.summary?.todayCheckedAt == "2026-11-06T12:00:00")
        #expect(item.checkinLabel == "09:00 기상 · 오늘 실천 완료")
        #expect(!item.checkinLabel.contains("12:00"))
        let status = try JSONDecoder().decode(TodayStatusResponse.self, from: Data("""
        {"date":"2026-11-06","water_cups":0,"wake_at":"2026-11-06T09:00:00","condition":null}
        """.utf8))
        #expect(status.wakeAt == "2026-11-06T09:00:00")
        #expect(status.lastSleep == nil)
        #expect(status.condition == nil)
    }

    @Test func supplementNamesUseStableIdentityAndOlderGoalsStayEmpty() throws {
        let legacy = try #require(GoalItem(row: ["id": "legacy", "title": "도서관 가기"]))
        #expect(legacy.supplementNames.isEmpty)
        #expect(!legacy.isSupplementCheck)
        let renamed = try #require(GoalItem(row: ["id": "supplements", "title": "아침에 챙길 것", "source_ref": "daily-check:supplements", "supplement_names": ["오메가3", "종합비타민", "유산균"]]))
        #expect(renamed.isSupplementCheck)
        #expect(renamed.supplementNames == ["오메가3", "종합비타민", "유산균"])
        let named = try #require(GoalItem(row: ["id": "custom", "title": "내 영양제"]))
        #expect(named.isSupplementCheck)
    }

    @Test func conversationDayUsesKoreanMidnightRatherThanUTCDay() {
        let before = ChatMessage(id: UUID(), role: "user", content: "어제", createdAt: "2026-11-04T14:59:00Z")
        let after = ChatMessage(id: UUID(), role: "assistant", content: "오늘", createdAt: "2026-11-04T15:01:00Z")
        #expect(before.dayKey == "2026-11-04")
        #expect(after.dayKey == "2026-11-05")
        #expect(after.shortTime == "00:01")
    }
    @Test func calendarAndTimelineExcludePracticeAlarmsButKeepNormalReminders() {
        let summary: [String: Any] = ["alarms": [
            ["id": "practice", "title": "꾸준히: 영양제", "alarm_type": "goal_nudge"],
            ["id": "normal", "title": "약속 알림", "alarm_type": "reminder"],
            ["id": "legacy", "title": "기존 알림"]
        ]]
        #expect(ScheduleDisplayData.alarms(summary).compactMap { $0["id"] as? String } == ["normal", "legacy"])
        let stops = DayDataTools.stops(events: [], summary: summary, selectedDate: Date())
        #expect(stops.map(\.title) == ["약속 알림", "기존 알림"])
        let onlyPractice = ["alarms": [["alarm_type": "goal_nudge", "title": "생활 체크"]]]
        #expect(DayDataTools.stops(events: [], summary: onlyPractice, selectedDate: Date()).isEmpty)
        #expect(ScheduleDisplayData.alarms(onlyPractice).isEmpty)
    }

    @Test func checklistTimeUsesKoreaAndSeparatesLateChecks() throws {
        let same = DayPlanItem(id: "one", title: "책 반납", plannedFor: "2026-11-06", completedAt: "2026-11-06T05:20:00Z")
        #expect(same.checkLabel == "14:20 체크")
        let late = DayPlanItem(id: "two", title: "과제", plannedFor: "2026-11-05", completedAt: "2026-11-06T05:20:00Z")
        #expect(late.checkLabel == "11월 6일 14:20 체크")
    }
    @Test func notificationRouteSurvivesUntilTheFirstViewAppearsAndIsConsumedOnce() {
        let route = PracticeNotificationRoute()
        #expect(route.take() == nil)
        route.open(error: "다시 기록해 주세요")
        #expect(route.take()?.error == "다시 기록해 주세요")
        #expect(route.take() == nil)
    }
    @Test func practiceSummaryUsesRecordedDaysAndKeepsRestSeparate() throws {
        let row: [String: Any] = [
            "id": "practice", "title": "도서관 가기",
            "reminder_weekdays": [0, 2, 4],
            "practice_summary": [
                "today": "2026-10-21", "month": "2026-10",
                "month_days": 1, "total_days": 7,
                "last_practiced_on": "2026-10-20", "today_status": "rest",
                "today_note": NSNull(),
                "days": [
                    ["date": "2026-10-20", "status": "practice", "note": "뿌듯했다"],
                    ["date": "2026-10-21", "status": "rest", "note": NSNull()]
                ],
                "encouragement": "쌓아온 날들은 그대로예요."
            ]
        ]
        let item = try #require(GoalItem(row: row))
        let summary = try #require(item.summary)
        #expect(summary.monthDays == 1)
        #expect(summary.totalDays == 7)
        #expect(summary.days.count == 2)
        #expect(item.restedToday)
        #expect(!item.practicedToday)
        #expect(item.reminderWeekdays == [0, 2, 4])
    }

    @Test func reminderDraftSupportsDailyWeekdayAndInactivityRhythms() throws {
        var draft = GoalReminderDraft()
        #expect(!draft.enabled)
        #expect(draft.weekdays == Array(0...6))
        draft.rhythm = "weekdays"
        #expect(draft.weekdays == Array(0...4))
        draft.rhythm = "occasional"
        #expect(draft.weekdays.isEmpty)
        draft.enabled = true; draft.rhythm = "custom"; draft.selectedDays = []
        #expect(!draft.isValid)
        draft.selectedDays = [4, 0, 2]
        #expect(draft.weekdays == [0, 2, 4])
        #expect(draft.isValid)
    }

    @Test func koreanDayChangesAtKoreanMidnightForNotificationActions() throws {
        let before = try #require(ScheduleClock.parse("2026-10-21T14:59:59Z"))
        let after = try #require(ScheduleClock.parse("2026-10-21T15:00:00Z"))
        #expect(GoalReminderClock.day(before) == "2026-10-21")
        #expect(GoalReminderClock.day(after) == "2026-10-22")
    }

    @Test func olderRowsDoNotInventCountsAndStoredGoalsRemainReadable() throws {
        let item = try #require(GoalItem(row: ["id": "legacy", "title": "예전 기록", "status": "completed", "progress_percent": 100]))
        #expect(item.summary == nil)
        #expect(item.isStored)
        #expect(!item.practicedToday)
    }
}
