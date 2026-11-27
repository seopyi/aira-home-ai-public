import SwiftUI

struct ConversationTurn: Identifiable {
    let first: ChatMessage
    var reply: ChatMessage?

    var id: UUID { first.id }
    var title: String { first.isUser ? first.content : "ARIA가 전한 내용" }
    var preview: String { first.isUser ? (reply?.content ?? "답변이 기록되지 않았어요.") : first.content }

    static func recent(in messages: [ChatMessage]) -> [ConversationTurn] {
        var turns: [ConversationTurn] = []
        for message in messages {
            if message.role == "assistant", let last = turns.last,
               last.first.isUser, last.reply == nil,
               last.first.dayKey == message.dayKey,
               let questionTime = ScheduleClock.parse(last.first.createdAt),
               let answerTime = ScheduleClock.parse(message.createdAt),
               (0...300).contains(answerTime.timeIntervalSince(questionTime)) {
                turns[turns.count - 1].reply = message
            } else {
                turns.append(ConversationTurn(first: message))
            }
        }
        return Array(turns.suffix(3).reversed())
    }
}

struct HomeConversationSection: View {
    @ObservedObject var vm: AriaViewModel
    @State private var historySelection: HistorySelection?

    private struct HistorySelection: Identifiable {
        let id = UUID()
        var messageID: UUID?
    }

    private var recentTurns: [ConversationTurn] { ConversationTurn.recent(in: vm.chatHistory) }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text("최근 대화")
                    .font(AriaTheme.label())
                    .foregroundStyle(AriaTheme.gold)
                Spacer()
                if !vm.chatHistory.isEmpty {
                    Button {
                        historySelection = HistorySelection()
                    } label: {
                        HStack(spacing: 5) {
                            Text("모두 보기")
                            Image(systemName: "chevron.right").font(.system(size: 9, weight: .semibold))
                        }
                        .font(.system(size: 12))
                        .foregroundStyle(AriaTheme.textSecondary)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("open-conversation-history")
                }
            }
            .overlay(alignment: .bottom) { Rectangle().fill(AriaTheme.hairline).frame(height: 1) }

            if vm.chatHistory.isEmpty {
                EmptyState(
                    icon: "bubble.left.and.bubble.right",
                    title: "최근 대화가 없어요",
                    subtitle: "ARIA에게 남긴 이야기와 답변을 여기서 다시 볼 수 있어요."
                )
                .padding(.vertical, 18)
            } else {
                VStack(spacing: 0) {
                    ForEach(recentTurns) { turn in
                        if turn.id != recentTurns.first?.id {
                            Rectangle().fill(AriaTheme.hairline).frame(height: 1)
                        }
                        Button {
                            historySelection = HistorySelection(messageID: turn.id)
                        } label: {
                            ConversationPreviewRow(turn: turn)
                        }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("conversation-preview-" + turn.id.uuidString)
                    }
                }
                .padding(.horizontal, 16)
                .ariaSurface()
            }
        }
        .sheet(item: $historySelection) { selection in
            ConversationHistoryView(vm: vm, initialMessageID: selection.messageID)
                .presentationDragIndicator(.visible)
        }
    }
}

private struct ConversationPreviewRow: View {
    let turn: ConversationTurn

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: turn.first.isUser ? "bubble.left" : "sparkle")
                    .foregroundStyle(AriaTheme.mint)
                    .accessibilityHidden(true)
                Text(turn.first.isUser ? "나와 ARIA" : "ARIA")
                Spacer(minLength: 8)
                Text(turn.first.dateAndTime.isEmpty ? "날짜 미상" : turn.first.dateAndTime)
                    .monospacedDigit()
            }
            .font(.system(size: 10))
            .foregroundStyle(AriaTheme.textDim)

            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 5) {
                    Text(turn.title.split(whereSeparator: \.isWhitespace).joined(separator: " "))
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(AriaTheme.textPrimary)
                        .lineLimit(1)
                    Text(turn.preview.split(whereSeparator: \.isWhitespace).joined(separator: " "))
                        .font(.system(size: 13))
                        .foregroundStyle(AriaTheme.textSecondary)
                        .lineSpacing(3)
                        .lineLimit(2)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "chevron.right")
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(AriaTheme.textDim)
                    .padding(.top, 4)
            }
        }
        .padding(.vertical, 16)
        .contentShape(Rectangle())
    }
}

private struct ConversationHistoryView: View {
    @ObservedObject var vm: AriaViewModel
    let initialMessageID: UUID?
    @State private var didPosition = false
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    // The history API is bounded to 60 messages. Lay them out
                    // before positioning so long replies cannot shift the target.
                    VStack(spacing: 18) {
                        Text("최근 3일 동안 나눈 대화")
                            .font(.caption)
                            .foregroundStyle(AriaTheme.textDim)
                            .padding(.top, 8)
                        ForEach(Array(vm.chatHistory.enumerated()), id: \.element.id) { index, message in
                            if index == 0 || vm.chatHistory[index - 1].dayKey != message.dayKey {
                                Text(message.dayKey.isEmpty ? "날짜 미상" : GoalReminderClock.dayLabel(message.dayKey))
                                    .font(.caption)
                                    .foregroundStyle(AriaTheme.textSecondary)
                                    .padding(.vertical, 8)
                            }
                            ConversationMessageView(message: message)
                                .id(message.id)
                        }
                    }
                    .padding(.horizontal, AriaTheme.pageInset)
                    .padding(.bottom, 28)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height in
                        guard !didPosition, height > 0,
                              let target = initialMessageID ?? vm.chatHistory.last?.id else { return }
                        didPosition = true
                        proxy.scrollTo(target, anchor: initialMessageID == nil ? .bottom : .top)
                    }
                }
                .accessibilityIdentifier("conversation-history-scroll")
                .defaultScrollAnchor(initialMessageID == nil ? .bottom : .top)
            }
            .background(AriaTheme.bg)
            .navigationTitle("대화 기록")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("닫기") { dismiss() }.foregroundStyle(AriaTheme.mint)
                }
            }
        }
        .preferredColorScheme(.dark)
    }
}

private struct ConversationMessageView: View {
    let message: ChatMessage

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            if message.isUser { Spacer(minLength: 36) }
            VStack(alignment: message.isUser ? .trailing : .leading, spacing: 6) {
                HStack(spacing: 8) {
                    Text(message.isUser ? "나" : "ARIA")
                        .font(.caption.weight(.medium))
                    if !message.shortTime.isEmpty {
                        Text(message.shortTime).font(.caption2).monospacedDigit()
                    }
                }
                .foregroundStyle(AriaTheme.textDim)
                Text(message.content)
                    .font(.body)
                    .foregroundStyle(AriaTheme.textPrimary)
                    .lineSpacing(5)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(14)
                    .background(message.isUser ? AriaTheme.mintDim : AriaTheme.surface,
                                in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            }
            if !message.isUser { Spacer(minLength: 24) }
        }
        .frame(maxWidth: .infinity, alignment: message.isUser ? .trailing : .leading)
        .accessibilityElement(children: .contain)
    }
}
