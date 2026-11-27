import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct ConversationHistoryTests {
    private func message(_ role: String, _ text: String, at: String = "2026-11-06T10:00:00+09:00") -> ChatMessage {
        ChatMessage(id: UUID(), role: role, content: text, createdAt: at)
    }

    @Test func previewShowsNewestThreeExchangesWithoutSeparatingAnswers() {
        let messages = (1...4).flatMap { number in
            [message("user", "질문 \(number)"), message("assistant", "답변 \(number)")]
        }
        let preview = ConversationTurn.recent(in: messages)
        #expect(preview.map(\.title) == ["질문 4", "질문 3", "질문 2"])
        #expect(preview.map(\.preview) == ["답변 4", "답변 3", "답변 2"])
        #expect(preview.first?.id == messages[6].id)
        #expect(messages.count == 8)
    }

    @Test func standaloneBriefingsAndUnansweredQuestionsStaySeparate() {
        let messages = [
            message("user", "이전 질문", at: "2026-11-05T22:00:00+09:00"),
            message("assistant", "아침 브리핑", at: "2026-11-06T07:00:00+09:00"),
            message("user", "첫 질문"), message("user", "다음 질문"), message("assistant", "다음 답변")
        ]
        let preview = ConversationTurn.recent(in: messages)
        #expect(preview.map(\.title) == ["다음 질문", "첫 질문", "ARIA가 전한 내용"])
        #expect(preview[0].preview == "다음 답변")
        #expect(preview[1].reply == nil)
        #expect(preview[2].preview == "아침 브리핑")
        let delayed = ConversationTurn.recent(in: [
            message("user", "질문"), message("assistant", "나중에 온 알림", at: "2026-11-06T11:00:00+09:00")
        ])
        #expect(delayed.count == 2)
    }

    @Test func pollingReusesIdentitiesWithoutDroppingRepeatedMessages() {
        let row: [String: Any] = ["role": "user", "content": "네", "created_at": "2026-11-06T10:00:00+09:00"]
        let first = ChatMessage.decodeHistory([row, row], reusing: [])
        let reply: [String: Any] = ["role": "assistant", "content": "알겠어요.", "created_at": "2026-11-06T10:00:01+09:00"]
        let refreshed = ChatMessage.decodeHistory([row, row, reply], reusing: first)
        #expect(first.count == 2)
        #expect(first[0].id != first[1].id)
        #expect(Array(refreshed.prefix(2).map(\.id)) == first.map(\.id))
        #expect(refreshed.count == 3)
        #expect(ChatMessage.decodeHistory([["role": "system", "content": "숨긴 정보"], ["role": "user", "content": "  \n"]], reusing: []).isEmpty)
    }

    @Test func previewDateMatchesKoreanClockAcrossUTCMidnight() {
        let value = message("assistant", "브리핑", at: "2026-11-05T23:30:00Z")
        #expect(value.dayKey == "2026-11-06")
        #expect(value.dateAndTime == "2026.11.06 · 08:30")
    }
}
