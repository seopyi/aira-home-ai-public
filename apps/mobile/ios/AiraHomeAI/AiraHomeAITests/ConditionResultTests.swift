import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct ConditionResultTests {
    @Test func shortSleepShowsOnlyDurationAndExactDeficit() throws {
        let condition = try decode(total: "90", minutes: "380", deficit: "40")
        #expect(condition.resultTitle == "컨디션 90 · 수면 기록 기반 추정")
        #expect(condition.durationResult == "6시간 20분 잤어요.")
        #expect(condition.deficitResult == "7시간 기준보다 40분 부족해요.")
        let shorter = try decode(total: "73", minutes: "310", deficit: "110")
        #expect(shorter.deficitResult == "7시간 기준보다 1시간 50분 부족해요.")
    }

    @Test func exactSevenHoursAndLongerNeverShowNegativeOrZeroShortfall() throws {
        for minutes in [420, 460, 570] {
            let condition = try decode(total: "100", minutes: "\(minutes)", deficit: "0")
            #expect(condition.estimatedTotal == 100)
            #expect(condition.deficitResult == "7시간 기준을 채웠어요.")
        }
    }

    @Test func unknownSleepDoesNotBecomeSevenHoursShortOrZeroPoints() throws {
        let condition = try decode(total: "null", minutes: "null", deficit: "null")
        #expect(condition.estimatedTotal == nil)
        #expect(condition.durationResult == nil)
        #expect(condition.resultTitle == "컨디션 — · 수면 기록 필요")
        #expect(condition.deficitResult == "취침과 기상을 기록해 주세요.")
    }

    @Test func legacyMixedScoreAndInconsistentServerFieldsDoNotMasqueradeAsSleepEstimate() throws {
        let legacy = try JSONDecoder().decode(ConditionSummary.self, from: Data(#"{"total":40,"label":"주의","advice":"옛 점수"}"#.utf8))
        #expect(legacy.estimatedTotal == nil)
        #expect(legacy.durationResult == nil)
        let inconsistent = try decode(total: "90", minutes: "380", deficit: "null")
        #expect(inconsistent.estimatedTotal == nil)
    }

    private func decode(total: String, minutes: String, deficit: String) throws -> ConditionSummary {
        let json = """
        {"total":\(total),"label":"서버 라벨","advice":"최근 7일 중 6일의 기록으로 계산했어요.",
        "basis":"sleep_duration_v1","reference_minutes":420,"sleep_minutes":\(minutes),"deficit_minutes":\(deficit)}
        """
        return try JSONDecoder().decode(ConditionSummary.self, from: Data(json.utf8))
    }
}
