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

    @Test func scheduleClockKeepsKoreanWallTimeAndUTCConsistent() throws {
        let local = try #require(ScheduleClock.parse("2026-10-03T09:30:00"))
        let utc = try #require(ScheduleClock.parse("2026-10-03T00:30:00Z"))
        #expect(local == utc)
        #expect(ScheduleClock.string(local) == "2026-10-03T09:30:00")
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
