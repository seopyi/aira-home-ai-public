import SwiftUI

struct HomeView: View {
    @ObservedObject var vm: AriaViewModel
    var onOpenSchedule: () -> Void
    var onCapture: () -> Void
    @State private var showSettings = false
    @State private var showBriefing = false
    @State private var showConversations = false
    @State private var chatInput = ""
    @FocusState private var chatFocused: Bool

    var body: some View {
        ZStack(alignment: .bottom) {
            AriaTheme.bg.ignoresSafeArea()

            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 10) {
                    AriaTopBar(trailingIcon: "gearshape", trailingAction: { showSettings = true })

                    // Orb + status
                    OrbStatusSection(message: vm.homeStatusMessage)

                    // 지금 긴박한 것
                    if let urgent = vm.urgentItem {
                        UrgentCard(item: urgent)
                            .padding(.horizontal, 20)
                    }

                    // 오늘 요약
                    if let snap = vm.homeSnapshot {
                        BriefingCard(snapshot: snap, onTapBriefing: { showBriefing = true })
                            .padding(.horizontal, 20)
                            .padding(.top, 2)

                        VStack(alignment: .leading, spacing: 10) {
                            SectionHead(title: "오늘", actionTitle: "전체 보기", action: onOpenSchedule)
                            TodayCard(snapshot: snap, onOpenSchedule: onOpenSchedule)
                        }
                        .padding(.horizontal, 20)
                        .padding(.top, 10)
                    }

                    if let snap = vm.homeSnapshot, !snap.tasks.isEmpty {
                        VStack(alignment: .leading, spacing: 10) {
                            SectionHead(title: "할 일", actionTitle: "전체 보기", action: onOpenSchedule)
                            HomeTaskList(tasks: snap.tasks, onComplete: vm.completeTask)
                        }
                        .padding(.horizontal, 20)
                        .padding(.top, 4)
                    }

                    // 최근 ARIA 답변 (스트리밍 중이면 실시간, 아니면 최근 기록)
                    if vm.isSending || !vm.receipts.isEmpty {
                        let displayText = vm.isSending && !vm.streamingText.isEmpty
                            ? vm.streamingText
                            : vm.receipts.first?.subtitle ?? ""
                        if !displayText.isEmpty {
                            AriaReplyBubble(
                                text: displayText,
                                isStreaming: vm.isSending,
                                onShowAll: { showConversations = true }
                            )
                            .padding(.horizontal, 20)
                            .padding(.top, 4)
                        }
                    }

                    Spacer().frame(height: 120)
                }
                .padding(.top, 0)
            }

            // 채팅 입력바
            AriaChatBar(
                text: $chatInput,
                isSending: vm.isSending,
                isFocused: $chatFocused,
                onSend: {
                    let t = chatInput.trimmingCharacters(in: .whitespaces)
                    guard !t.isEmpty else { return }
                    vm.send(t)
                    chatInput = ""
                    chatFocused = false
                }
            )
        }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .sheet(isPresented: $showBriefing) { BriefingView() }
        .sheet(isPresented: $showConversations) {
            ConversationsView(vm: vm)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
        .onAppear { vm.refreshTodayLine() }
    }
}

// MARK: - Orb + status

private struct OrbStatusSection: View {
    let message: String

    var body: some View {
        VStack(spacing: 0) {
            ZStack(alignment: .bottom) {
                AriaPresenceOrb(diameter: 180, calm: true)
                .frame(maxWidth: .infinity)

                Text("대기 중")
                    .font(.system(size: 10, weight: .medium, design: .monospaced))
                    .tracking(1.4)
                    .foregroundColor(AriaTheme.mint.opacity(0.55))
                    .padding(.bottom, 10)
            }
            .frame(height: 200)
        }
    }
}

// MARK: - Urgent card

private struct UrgentCard: View {
    let item: UrgentItem

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 6) {
                Circle()
                    .fill(AriaTheme.urgent)
                    .frame(width: 6, height: 6)
                Text("지금")
                    .font(AriaTheme.label())
                    .foregroundColor(AriaTheme.urgent)
                    .tracking(1.0)
            }
            .padding(.bottom, 12)

            Text(item.title)
                .font(.system(size: 24, weight: .semibold, design: .rounded))
                .foregroundColor(AriaTheme.textPrimary)

            Text(item.timeDescription)
                .font(AriaTheme.body())
                .foregroundColor(AriaTheme.textSecondary)
                .padding(.top, 4)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.urgent.opacity(0.08))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(AriaTheme.urgent.opacity(0.2), lineWidth: 1)
                )
        )
    }
}

// MARK: - Briefing

private struct BriefingCard: View {
    let snapshot: TodayHomeSnapshot
    let onTapBriefing: () -> Void

    var body: some View {
        Button(action: onTapBriefing) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 8) {
                    Circle()
                        .fill(AriaTheme.mint.opacity(0.9))
                        .frame(width: 6, height: 6)
                        .shadow(color: AriaTheme.mint.opacity(0.7), radius: 6)
                    Text("오늘의 브리핑")
                        .font(AriaTheme.label())
                        .tracking(1.0)
                        .foregroundColor(AriaTheme.mint.opacity(0.75))
                    Spacer()
                    Text("전체 보기")
                        .font(AriaTheme.caption())
                        .foregroundColor(AriaTheme.mint.opacity(0.60))
                }

                Text("오늘 일정 \(snapshot.eventCount)개, 알림 \(snapshot.alarmCount)개 예정.\n할 일 \(snapshot.taskCount)개 남아있어요. 흐름을 확인해보세요.")
                    .font(.system(size: 13, weight: .regular))
                    .foregroundColor(AriaTheme.textSecondary)
                    .lineSpacing(5)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [AriaTheme.mint.opacity(0.08), Color(red: 0.0, green: 0.47, blue: 0.43).opacity(0.04)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .strokeBorder(AriaTheme.mint.opacity(0.15), lineWidth: 1)
                    )
            )
        }
        .buttonStyle(.plain)
    }
}

// MARK: - ARIA reply bubble

private struct AriaReplyBubble: View {
    let text: String
    let isStreaming: Bool
    let onShowAll: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                if isStreaming {
                    ProgressView().tint(AriaTheme.purple).scaleEffect(0.6)
                } else {
                    Circle()
                        .fill(AriaTheme.purple.opacity(0.8))
                        .frame(width: 5, height: 5)
                }
                Text("ARIA")
                    .font(AriaTheme.label())
                    .tracking(1.0)
                    .foregroundColor(AriaTheme.purple.opacity(0.70))
                Spacer()
                if !isStreaming {
                    Button("대화 기록", action: onShowAll)
                        .font(AriaTheme.caption())
                        .foregroundColor(AriaTheme.mint.opacity(0.60))
                }
            }
            Text(text + (isStreaming ? "▌" : ""))
                .font(.system(size: 13))
                .foregroundColor(AriaTheme.textPrimary)
                .lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
                .animation(.easeOut(duration: 0.05), value: text)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.purple.opacity(0.06))
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(AriaTheme.purple.opacity(0.14), lineWidth: 1))
        )
    }
}

// MARK: - Chat bar

private struct AriaChatBar: View {
    @Binding var text: String
    let isSending: Bool
    var isFocused: FocusState<Bool>.Binding
    let onSend: () -> Void

    var body: some View {
        HStack(spacing: 10) {
            TextField("ARIA에게 물어보세요...", text: $text)
                .font(.system(size: 14))
                .foregroundColor(AriaTheme.textPrimary)
                .padding(.horizontal, 14)
                .padding(.vertical, 11)
                .background(
                    RoundedRectangle(cornerRadius: 22, style: .continuous)
                        .fill(AriaTheme.surface)
                        .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
                )
                .focused(isFocused)
                .submitLabel(.send)
                .onSubmit { onSend() }

            Button(action: onSend) {
                ZStack {
                    Circle()
                        .fill(text.trimmingCharacters(in: .whitespaces).isEmpty ? AriaTheme.surface : AriaTheme.mint)
                        .frame(width: 38, height: 38)
                    if isSending {
                        ProgressView().tint(AriaTheme.bg).scaleEffect(0.7)
                    } else {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundColor(text.trimmingCharacters(in: .whitespaces).isEmpty ? AriaTheme.textDim : AriaTheme.bg)
                    }
                }
            }
            .buttonStyle(.plain)
            .disabled(isSending || text.trimmingCharacters(in: .whitespaces).isEmpty)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(
            Rectangle()
                .fill(AriaTheme.bg.opacity(0.97))
                .ignoresSafeArea(edges: .bottom)
                .overlay(Rectangle().fill(AriaTheme.hairline).frame(height: 1), alignment: .top)
        )
    }
}

private struct SectionHead: View {
    let title: String
    let actionTitle: String
    let action: () -> Void

    var body: some View {
        HStack {
            AriaSectionHeader(title: title)
            Spacer()
            Button(actionTitle, action: action)
                .font(AriaTheme.caption())
                .foregroundColor(AriaTheme.mint.opacity(0.70))
        }
    }
}

// MARK: - Today card

private struct TodayCard: View {
    let snapshot: TodayHomeSnapshot
    let onOpenSchedule: () -> Void

    var body: some View {
        VStack(spacing: 10) {
            TodayRow(icon: "calendar", iconColor: AriaTheme.mint, label: "일정", value: snapshot.scheduleLine, badge: snapshot.eventCount > 0 ? "D-0" : nil)
            TodayRow(icon: "bell", iconColor: AriaTheme.amber, label: "알림", value: snapshot.remindersLine, badge: snapshot.alarmCount > 0 ? "+\(snapshot.alarmCount)" : nil)
            TodayRow(icon: "checkmark.circle", iconColor: AriaTheme.purple, label: "할 일", value: snapshot.notesLine, badge: snapshot.taskCount > 0 ? "\(snapshot.taskCount)" : nil)
        }
    }
}

private struct TodayRow: View {
    let icon: String
    let iconColor: Color
    let label: String
    let value: String
    let badge: String?

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 16, weight: .medium))
                .foregroundColor(iconColor)
                .frame(width: 36, height: 36)
                .background(
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(iconColor.opacity(0.12))
                )

            VStack(alignment: .leading, spacing: 3) {
                Text(label)
                    .font(AriaTheme.label())
                    .foregroundColor(AriaTheme.textDim)
                    .tracking(0.8)
                Text(value)
                    .font(AriaTheme.body())
                    .foregroundColor(AriaTheme.textPrimary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .lineSpacing(2)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            if let badge {
                Text(badge)
                    .font(.system(size: 10, weight: .medium, design: .monospaced))
                    .foregroundColor(iconColor.opacity(0.95))
                    .padding(.horizontal, 9)
                    .padding(.vertical, 3)
                    .background(Capsule().fill(iconColor.opacity(0.10)))
                    .overlay(Capsule().strokeBorder(iconColor.opacity(0.18), lineWidth: 1))
            }
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
        )
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Tasks

private struct HomeTaskList: View {
    let tasks: [[String: Any]]
    let onComplete: ([String: Any]) -> Void

    var body: some View {
        VStack(spacing: 8) {
            ForEach(Array(tasks.prefix(3).enumerated()), id: \.offset) { _, task in
                HomeTaskRow(task: task, onComplete: { onComplete(task) })
            }
        }
    }
}

private struct HomeTaskRow: View {
    let task: [String: Any]
    let onComplete: () -> Void
    @State private var done = false

    var title: String {
        let raw = task["title"] as? String ?? "할 일"
        return raw.replacingOccurrences(of: "[캡처] ", with: "")
    }

    var body: some View {
        HStack(spacing: 12) {
            Button(action: {
                withAnimation(.easeOut(duration: 0.18)) { done = true }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { onComplete() }
            }) {
                ZStack {
                    Circle()
                        .strokeBorder(AriaTheme.textDim.opacity(0.7), lineWidth: done ? 0 : 1.5)
                        .frame(width: 20, height: 20)
                    if done {
                        Circle()
                            .fill(AriaTheme.mint.opacity(0.85))
                            .frame(width: 20, height: 20)
                        Image(systemName: "checkmark")
                            .font(.system(size: 10, weight: .bold))
                            .foregroundColor(AriaTheme.bg)
                    }
                }
            }
            .buttonStyle(.plain)

            Text(title)
                .font(.system(size: 13.5))
                .foregroundColor(done ? AriaTheme.textDim : AriaTheme.textPrimary.opacity(0.88))
                .strikethrough(done, color: AriaTheme.textDim)
                .lineLimit(1)

            Spacer()
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
        )
    }
}
