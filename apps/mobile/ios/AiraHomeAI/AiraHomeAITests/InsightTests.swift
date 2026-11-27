import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct InsightTests {
    @Test func statusDateIncludesTheWeekdayForTheServersKoreanDate() {
        #expect(InsightDataTools.dateLabel("2026-10-23", includeWeekday: true) == "10월 23일 금요일")
        #expect(InsightDataTools.dateLabel("2026-10-26", includeWeekday: true) == "10월 26일 월요일")
        #expect(InsightDataTools.dateLabel("2026-11-22", includeWeekday: true) == "11월 22일 일요일")
    }

    @Test func nullValuesNeverBecomeVisibleStrings() {
        #expect(InsightDataTools.string(NSNull()) == nil)
        #expect(InsightDataTools.string("null") == nil)
        #expect(InsightDataTools.string(" <null> ") == nil)
        #expect(InsightDataTools.string(42) == nil)
        #expect(InsightDataTools.conditionLabel(["condition": ["label": NSNull()]]) == "기록 수집 중")
        #expect(InsightDataTools.signalBlocks(["signals": [["message": NSNull()]]]).isEmpty)
    }

    @Test func summaryDecodesMissingSleepWithoutInventingAnAverage() throws {
        let summary = try decode(average: "null", total: 0, completed: 0)
        #expect(summary.sleep.averageMinutes == nil)
        #expect(summary.sleep.daily.first?.minutes == nil)
        #expect(summary.periodLabel == "10월 15일 — 10월 21일")
        #expect(summary.eventValue == "등록된 일정 없음")
        #expect(summary.water.totalMl == 1000)
        #expect(summary.water.legacyCups == 2)
    }

    @Test func summaryShowsEventCountsRatherThanBusyLabels() throws {
        let summary = try decode(average: "480", total: 3, completed: 2)
        #expect(summary.sleep.averageMinutes == 480)
        #expect(summary.eventValue == "등록 3개 · 완료 2개")
    }

    @Test func planningSuggestionsUseTheServersActualKindField() {
        let signals = InsightDataTools.signalBlocks(["signals": [
            ["kind": "schedule_conflict", "message": "일정이 겹쳐요."],
            ["kind": "wake_alarm_missing", "message": "기상 시간을 확인해 주세요."]
        ]])
        #expect(signals.map(\.label) == ["일정 겹침", "내일 기상"])
    }

    private func decode(average: String, total: Int, completed: Int) throws -> InsightSummaryResponse {
        let json = """
        {"start_date":"2026-10-15","end_date":"2026-10-21","days":7,
        "sleep":{"average_minutes":\(average),"records":0,"wake_only_records":1,"daily":[{"date":"2026-10-15","minutes":null}]},
        "events":{"total":\(total),"completed":\(completed)},"exercise":{"records":0,"minutes":0},
        "water":{"total_ml":1000,"legacy_cups":2,"daily_average_ml":143}}
        """
        return try JSONDecoder().decode(InsightSummaryResponse.self, from: Data(json.utf8))
    }
}
