import Foundation
import Testing
@testable import AiraHomeAI

struct MemoScheduleTests {
    /// 서버 GET /api/notes/memo/schedule 응답 모양 그대로.
    static let previewJSON = """
    {"key": "memo", "version": 3, "candidates": [
      {"line": 2, "text": "내일 3시 병원", "kind": "event", "title": "병원",
       "start_at": "2026-12-08T15:00:00", "end_at": "2026-12-08T16:00:00", "due_at": "2026-12-08T15:00:00",
       "has_time": true, "status": "new", "linked": null,
       "conflicts": [{"id": "e1", "title": "치과", "start_at": "2026-12-08T15:30:00"}], "duplicate": true},
      {"line": 4, "text": "내일까지 보고서 제출", "kind": "task", "title": "보고서 제출",
       "start_at": "2026-12-08T09:00:00", "end_at": "2026-12-08T10:00:00", "due_at": "2026-12-08T09:00:00",
       "has_time": false, "status": "linked", "linked": {"kind": "task", "id": "t1", "title": "보고서 제출"},
       "conflicts": [], "duplicate": false},
      {"line": 5, "text": "모레 4시 미용실", "kind": "event", "title": "미용실",
       "start_at": "2026-12-09T16:00:00", "end_at": "2026-12-09T17:00:00", "due_at": "2026-12-09T16:00:00",
       "has_time": true, "status": "changed",
       "linked": {"kind": "event", "id": "e9", "title": "미용실", "line_text": "모레 3시 미용실"},
       "conflicts": [], "duplicate": false},
      {"line": 7, "text": "병원 예약 전화하기", "kind": "task", "title": "병원 예약 전화하기",
       "start_at": null, "end_at": null, "due_at": null, "has_time": false, "status": "new", "linked": null,
       "conflicts": [], "duplicate": false}
    ]}
    """

    static func drafts() throws -> [MemoScheduleDraft] {
        let preview = try JSONDecoder().decode(MemoSchedulePreview.self, from: Data(previewJSON.utf8))
        return preview.candidates.map { MemoScheduleDraft($0) }
    }

    @Test func newAndChangedLinesStartSelectedButRegisteredOnesDoNot() throws {
        let drafts = try Self.drafts()
        #expect(drafts.map(\.selected) == [true, false, true, true])
        #expect(drafts[1].alreadyLinked)
        #expect(drafts[0].warnings == ["같은 날 같은 제목 일정이 이미 있어요.", "시간이 겹쳐요: 치과"])
    }

    @Test func eventPayloadKeepsTheServersLocalClock() throws {
        let payload = try Self.drafts()[0].payload()
        #expect(payload["kind"] as? String == "event")
        #expect(payload["text"] as? String == "내일 3시 병원")
        #expect(payload["start_at"] as? String == "2026-12-08T15:00:00")
        #expect(payload["end_at"] as? String == "2026-12-08T16:00:00")
        #expect(payload["replace"] == nil)
    }

    @Test func changedLineSendsTheOldTextToUpdateInPlace() throws {
        let payload = try Self.drafts()[2].payload()
        #expect(payload["replace"] as? String == "모레 3시 미용실")
    }

    @Test func taskWithoutDueSendsNoDate() throws {
        var draft = try Self.drafts()[3]
        #expect(draft.kind == .task && !draft.hasDue)
        #expect(draft.payload()["due_at"] == nil)
        draft.hasDue = true
        #expect(draft.payload()["due_at"] is String)
    }

    @Test func editsAreValidatedBeforeSending() throws {
        var draft = try Self.drafts()[0]
        draft.title = "치과 검진 "
        #expect(draft.payload()["title"] as? String == "치과 검진")
        draft.end = draft.start
        #expect(!draft.canSubmit)
        draft.kind = .task
        #expect(draft.canSubmit)
        #expect(draft.payload()["start_at"] == nil)
        draft.title = "  "
        #expect(!draft.canSubmit)
    }

    @Test func applyResultReadsAsOneLine() throws {
        let json = #"{"created": [{"text": "a", "kind": "event", "id": "1", "title": "a"}], "updated": [], "skipped": [{"text": "b", "reason": "이미 등록한 줄이에요."}]}"#
        let result = try JSONDecoder().decode(MemoScheduleApplyResult.self, from: Data(json.utf8))
        #expect(result.summary == "1개 등록했어요. 1개는 이미 있거나 메모가 바뀌어 건너뛰었어요.")
    }
}
