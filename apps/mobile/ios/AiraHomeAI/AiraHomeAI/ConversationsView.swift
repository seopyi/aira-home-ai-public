import SwiftUI

struct ConversationsView: View {
    @ObservedObject var vm: AriaViewModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ZStack(alignment: .topTrailing) {
            AriaTheme.bg.ignoresSafeArea()

            if vm.chatHistory.isEmpty {
                emptyState
            } else {
                chatList
            }

            Button(action: { dismiss() }) {
                Image(systemName: "xmark.circle.fill")
                    .font(.system(size: 22))
                    .foregroundColor(AriaTheme.textDim)
                    .padding(20)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("닫기")
        }
        .onAppear { vm.loadChatHistory() }
    }

    private var emptyState: some View {
        VStack(spacing: 12) {
            Image(systemName: "bubble.left.and.bubble.right")
                .font(.system(size: 36, weight: .thin))
                .foregroundColor(AriaTheme.textDim)
            Text("아직 대화 기록이 없어요.")
                .font(AriaTheme.body())
                .foregroundColor(AriaTheme.textSecondary)
            Text("홈에서 ARIA에게 말을 걸면 여기에 쌓여요.")
                .font(AriaTheme.caption())
                .foregroundColor(AriaTheme.textDim)
                .multilineTextAlignment(.center)
        }
        .padding(.horizontal, 40)
    }

    private var chatList: some View {
        ScrollViewReader { proxy in
            ScrollView(showsIndicators: false) {
                LazyVStack(spacing: 0) {
                    // 날짜 구분선 + 메시지 버블
                    ForEach(Array(groupedByDay.enumerated()), id: \.offset) { _, group in
                        DaySection(date: group.date, messages: group.messages)
                    }
                }
                .padding(.top, 16)
                .padding(.bottom, 24)
                .id("bottom")
            }
            .onAppear {
                proxy.scrollTo("bottom", anchor: .bottom)
            }
        }
    }

    private var groupedByDay: [DayGroup] {
        var result: [DayGroup] = []
        var currentDate = ""
        var currentMessages: [ChatMessage] = []

        for msg in vm.chatHistory {
            let day = String(msg.createdAt.prefix(10))
            if day != currentDate {
                if !currentMessages.isEmpty {
                    result.append(DayGroup(date: currentDate, messages: currentMessages))
                }
                currentDate = day
                currentMessages = [msg]
            } else {
                currentMessages.append(msg)
            }
        }
        if !currentMessages.isEmpty {
            result.append(DayGroup(date: currentDate, messages: currentMessages))
        }
        return result
    }
}

private struct DayGroup {
    let date: String
    let messages: [ChatMessage]
}

private struct DaySection: View {
    let date: String
    let messages: [ChatMessage]

    var displayDate: String {
        guard date.count >= 10 else { return date }
        let parts = date.split(separator: "-")
        guard parts.count == 3, let m = Int(parts[1]), let d = Int(parts[2]) else { return date }
        return "\(m)월 \(d)일"
    }

    var body: some View {
        VStack(spacing: 0) {
            Text(displayDate)
                .font(.system(size: 11, weight: .medium, design: .monospaced))
                .tracking(0.8)
                .foregroundColor(AriaTheme.textDim)
                .padding(.vertical, 12)

            ForEach(messages) { msg in
                ChatBubble(message: msg)
                    .padding(.horizontal, 16)
                    .padding(.bottom, 6)
            }
        }
    }
}

private struct ChatBubble: View {
    let message: ChatMessage

    var body: some View {
        HStack(alignment: .bottom, spacing: 8) {
            if message.isUser { Spacer(minLength: 48) }

            VStack(alignment: message.isUser ? .trailing : .leading, spacing: 3) {
                if !message.isUser {
                    Text("ARIA")
                        .font(.system(size: 10, weight: .semibold, design: .monospaced))
                        .tracking(1.0)
                        .foregroundColor(AriaTheme.purple.opacity(0.65))
                }

                Text(message.content)
                    .font(.system(size: 14))
                    .foregroundColor(message.isUser ? AriaTheme.bg : AriaTheme.textPrimary)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(bubbleBg)

                if !message.shortTime.isEmpty {
                    Text(message.shortTime)
                        .font(.system(size: 10))
                        .foregroundColor(AriaTheme.textDim)
                }
            }

            if !message.isUser { Spacer(minLength: 48) }
        }
    }

    @ViewBuilder
    private var bubbleBg: some View {
        if message.isUser {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.mint)
        } else {
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(AriaTheme.hairline, lineWidth: 1)
                )
        }
    }
}
