//
//  AiraHomeAITests.swift
//  AiraHomeAITests
//
//  Created by LeeHoseop on 4/11/26.
//

import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct AiraHomeAITests {

    @Test func homeModeDecodesServerAuthority() throws {
        let state = try JSONDecoder().decode(HomeModeState.self, from: Data(#"{"mode":"away","home_audio_enabled":false}"#.utf8))
        #expect(state.mode == "away")
        #expect(!state.homeAudioEnabled)
    }

    @Test func goalSettingsPreserveVoiceDeliveryAndPendingCheck() throws {
        let row: [String: Any] = ["id":"goal-1", "title":"8주 집중", "reminder_enabled":1, "reminder_interval_days":7, "preferred_time":"20:30", "reminder_delivery_mode":"home_voice", "pending_checkin_at":"2026-10-04T20:30:00"]
        let item = try #require(GoalItem(row: row))
        #expect(item.reminderEnabled)
        #expect(item.reminderIntervalDays == 7)
        #expect(item.reminderDeliveryMode == "home_voice")
        #expect(item.pendingCheckinAt != nil)
    }

    @Test func goalReminderClockUsesKoreanTime() throws {
        #expect(GoalReminderClock.string(GoalReminderClock.date("20:30")) == "20:30")
        let utc = try #require(ScheduleClock.parse("2026-10-04T11:30:00Z"))
        #expect(GoalReminderClock.string(utc) == "20:30")
    }

    @Test func serverURLNormalization() {
        #expect(AppSettings.normalize("192.168.0.10:8000") == "http://192.168.0.10:8000/")
        #expect(AppSettings.normalize("https://aria.example.com") == "https://aria.example.com/")
        #expect(AppSettings.normalize("   ") == AppSettings.defaultServerUrl)
        #expect(AppSettings.isValidServerURL("192.168.0.10:8000"))
        #expect(!AppSettings.isValidServerURL("http:///missing-host"))
    }

    @Test func localhostDetection() {
        #expect(AppSettings.isLocalhost("localhost:8000"))
        #expect(AppSettings.isLocalhost("http://127.0.0.1:8000"))
        #expect(!AppSettings.isLocalhost("http://192.168.0.10:8000"))
    }

    @Test func localizedErrorsStayUserReadable() {
        #expect(AriaError.invalidURL.errorDescription == "잘못된 서버 주소예요.")
        #expect(AriaError.httpError(503).errorDescription == "서버 오류: HTTP 503")
    }

    @Test func todayStatusDecodesTypedHealthFields() throws {
        let json = """
        {
          "date": "2026-09-28",
          "water_cups": 5,
          "condition": {"total": 82, "label": "좋음", "advice": "유지해요"},
          "self_reported_condition": {"score": 7, "note": "조금 피곤함", "recorded_at": "2026-09-28T09:00:00"},
          "last_sleep": {"id": "sleep-1", "sleep_at": "2026-09-27T23:00:00", "wake_at": "2026-09-28T07:20:00", "duration_minutes": 500},
          "latest_weight": {"id": "weight-1", "weight_kg": 68.2, "recorded_at": "2026-09-28T08:00:00"}
        }
        """

        let decoded = try JSONDecoder().decode(TodayStatusResponse.self, from: Data(json.utf8))

        #expect(decoded.waterCups == 5)
        #expect(decoded.condition?.total == 82)
        #expect(decoded.selfReportedCondition?.score == 7)
        #expect(decoded.lastSleep?.durationMinutes == 500)
        #expect(decoded.latestWeight?.weightKg == 68.2)
    }

    @Test func personalStatusFormattingIsCompact() {
        #expect(PersonalStatusViewModel.weightText(68.0) == "68")
        #expect(PersonalStatusViewModel.weightText(68.2) == "68.2")
        #expect(PersonalStatusViewModel.durationText(500) == "8시간 20분")
        #expect(PersonalStatusViewModel.durationText(nil) == "기록 없음")
    }

    @Test func olderHealthRefreshCannotOverwriteNewerCollectedRecords() async {
        var firstResponse: CheckedContinuation<TodayStatusResponse, Never>?
        var calls = 0
        let model = PersonalStatusViewModel(loadToday: {
            calls += 1
            if calls == 1 { return await withCheckedContinuation { firstResponse = $0 } }
            return Self.healthSnapshot(waterMl: 1000)
        }, loadSleep: { ActiveSleepResponse(active: false, session: nil) })

        let oldRefresh = Task { await model.refreshAndWait() }
        while firstResponse == nil { await Task.yield() }
        await model.refreshAndWait()
        #expect(model.snapshot?.waterMl == 1000)
        firstResponse?.resume(returning: Self.healthSnapshot(waterMl: 500))
        await oldRefresh.value
        #expect(model.snapshot?.waterMl == 1000)
        #expect(!model.isLoading)
    }

    @Test func partialHealthRefreshFailurePreservesRecordsAndBlocksUnverifiedSleepWrites() async {
        var offline = false
        let model = PersonalStatusViewModel(loadToday: { Self.healthSnapshot(waterMl: 1000) }, loadSleep: {
            if offline { throw URLError(.notConnectedToInternet) }
            return ActiveSleepResponse(active: true, session: nil)
        })
        await model.refreshAndWait()
        #expect(model.sleepStateIsCurrent)
        #expect(model.isSleeping)
        offline = true
        await model.refreshAndWait()
        #expect(model.snapshot?.waterMl == 1000)
        #expect(model.isSleeping)
        #expect(!model.sleepStateIsCurrent)
        #expect(model.errorMessage?.contains("수면 상태") == true)
        #expect(await model.toggleSleep() == false)
        offline = false
        await model.refreshAndWait()
        #expect(model.sleepStateIsCurrent)
        #expect(model.errorMessage == nil)
    }

    private static func healthSnapshot(waterMl: Int) -> TodayStatusResponse {
        TodayStatusResponse(date: "2026-11-03", condition: nil, selfReportedCondition: nil,
                            waterCups: 0, waterMl: waterMl, legacyWaterCups: 0,
                            lastSleep: nil, latestWeight: nil)
    }

    @Test func scheduleClockKeepsKoreanWallTimeAndUTCConsistent() throws {
        let local = try #require(ScheduleClock.parse("2026-10-03T09:30:00"))
        let utc = try #require(ScheduleClock.parse("2026-10-03T00:30:00Z"))
        #expect(local == utc)
        #expect(ScheduleClock.string(local) == "2026-10-03T09:30:00")
    }

    @Test func timelineShowsWakeWithoutBedtimeAndKeepsPastDayIsolated() throws {
        let day = try #require(ScheduleClock.parse("2026-10-03T12:00:00"))
        let summary: [String: Any] = ["lifelog_entries": [
            ["title": "기상", "recorded_at": "2026-10-03T05:20:00"],
            ["title": "취침", "recorded_at": "2026-10-03T23:50:00"],
            ["title": "기상", "recorded_at": "2026-10-04T08:00:00"]
        ], "tasks": [["title": "오늘 할 일"]]]
        let stops = DayDataTools.stops(events: [], summary: summary, selectedDate: day)
        #expect(stops.map(\.title) == ["기상", "취침"])
        #expect(stops.map(\.time) == ["05:20", "23:50"])
        #expect(stops[0].meta == "생활 기록")
        #expect(stops[0].minute == 5 * 60 + 20)
        #expect(stops[1].minute == 23 * 60 + 50)
    }

    @Test func timelineWakeDisplaysKnownSleepDuration() throws {
        let day = try #require(ScheduleClock.parse("2026-10-03T12:00:00"))
        let summary: [String: Any] = ["lifelog_entries": [[
            "title": "기상", "recorded_at": "2026-10-03T08:35:00", "duration_minutes": 560
        ]]]
        let stops = DayDataTools.stops(events: [], summary: summary, selectedDate: day)
        #expect(stops.count == 1)
        #expect(stops[0].meta == "수면 9시간 20분")
    }

    @Test func timelineGroupsSimultaneousRecordsAndKeepsStableIDs() throws {
        let day = try #require(ScheduleClock.parse("2026-10-03T12:00:00"))
        let events: [[String: Any]] = [
            ["id": "first", "title": "운동", "start_at": "2026-10-03T08:35:00"],
            ["id": "second", "title": "정리", "start_at": "2026-10-03T08:35:00"],
            ["id": "all-day", "title": "하루 동안 챙길 일", "is_all_day": 1, "start_at": "2026-10-03T00:00:00"]
        ]
        let summary: [String: Any] = ["lifelog_entries": [["id": "wake", "title": "기상", "recorded_at": "2026-10-03T08:35:00"]]]
        let stops = DayDataTools.stops(events: events, summary: summary, selectedDate: day)
        #expect(stops.map(\.id) == DayDataTools.stops(events: events, summary: summary, selectedDate: day).map(\.id))
        let rows = DayDataTools.rows(stops: stops, selectedDate: day, now: day)
        #expect(rows.filter { !$0.isNow }.count == 1)
        #expect(rows[0].entries.count == 3)
        #expect(stops.last?.minute == nil)
        #expect(stops.last?.time == "종일")
        let nextDay = try #require(ScheduleClock.parse("2026-10-04T12:00:00"))
        #expect(!DayDataTools.rows(stops: stops, selectedDate: day, now: nextDay).contains { $0.isNow })
    }

    @Test func timelineConvertsUTCAndSeparatesUntimedTasks() throws {
        #expect(DayDataTools.shortTime("2026-10-03T00:30:00Z") == "09:30")
        let today = Date()
        let stops = DayDataTools.stops(events: [], summary: ["tasks": [["id": "task", "title": "정리하기"]]], selectedDate: today)
        #expect(stops.count == 1)
        #expect(stops[0].minute == nil)
        #expect(stops[0].time == "시간 미정")
    }

    @Test func externalConnectionKeysStayOnTheirOwnHTTPSOrigin() {
        let credentials = ServerAccessCredentials(origin: "https://aria.example.com:443", clientId: "test-id", clientSecret: "test-secret")
        var correct = URLRequest(url: URL(string: "https://aria.example.com/api/events")!)
        credentials.authorize(&correct)
        #expect(correct.value(forHTTPHeaderField: "CF-Access-Client-Id") == "test-id")
        #expect(correct.value(forHTTPHeaderField: "CF-Access-Client-Secret") == "test-secret")
        for address in ["http://aria.example.com/api/events", "https://other.example.com/api/events", "https://aria.example.com:8443/api/events"] {
            var wrong = URLRequest(url: URL(string: address)!)
            credentials.authorize(&wrong)
            #expect(wrong.value(forHTTPHeaderField: "CF-Access-Client-Secret") == nil)
        }
    }

}
