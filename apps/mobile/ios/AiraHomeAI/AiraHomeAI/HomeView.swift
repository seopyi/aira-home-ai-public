import SwiftUI
import Combine

struct HomeView: View {
    @ObservedObject var vm: AriaViewModel
    var isActive = true
    @ObservedObject private var settings = AppSettings.shared
    var onOpenSchedule: () -> Void
    var onOpenInsight: () -> Void
    var onCapture: () -> Void
    @State private var showSettings = false
    @Environment(\.scenePhase) private var scenePhase
    private let refreshTimer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    private var keptItems: [HomeKeptItem] {
        var items: [HomeKeptItem] = []

        if let urgent = vm.urgentItem {
            items.append(.init(
                title: "곧 시작",
                time: urgent.timeDescription,
                message: urgent.title.isEmpty ? "가까운 일정이 있어요." : urgent.title,
                tint: AriaTheme.rose,
                kind: .schedule
            ))
        }

        if let snapshot = vm.homeSnapshot {
            items.append(.init(title: "오늘 일정", time: "\(snapshot.eventCount)개", message: snapshot.scheduleLine, tint: AriaTheme.gold, kind: .schedule))
            items.append(.init(title: "알림", time: "\(snapshot.alarmCount)개", message: snapshot.remindersLine, tint: AriaTheme.mint, kind: .schedule))
            items.append(.init(title: "할 일", time: "\(snapshot.taskCount)개", message: snapshot.notesLine, tint: AriaTheme.sage, kind: .task))
        }

        items += vm.pendingCaptures.prefix(2).map {
            HomeKeptItem(title: "처리 대기", time: $0.timeAgo, message: $0.text, tint: AriaTheme.warn, kind: .capture)
        }

        items += vm.receipts.prefix(2).map {
            HomeKeptItem(title: $0.title, time: "방금", message: $0.subtitle, tint: AriaTheme.mint, kind: .receipt)
        }

        return Array(items.prefix(5))
    }

    private var rememberedCount: Int {
        if let snapshot = vm.homeSnapshot {
            return snapshot.eventCount + snapshot.taskCount + snapshot.alarmCount + vm.pendingCaptures.count + vm.receipts.count
        }
        return vm.pendingCaptures.count + vm.receipts.count
    }

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()

            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    HomeEditorialHeader(
                        connectionState: vm.connectionState,
                        onSettings: { showSettings = true }
                    )
                        .padding(.top, 8)

                    OrbStatusSection(
                        status: vm.isSending ? "응답 중" : vm.connectionState.label,
                        active: vm.isSending
                    )
                        .padding(.top, 6)

                    HomeGreeting(
                        displayName: settings.displayName,
                        conversationCount: vm.chatHistory.count,
                        rememberedCount: rememberedCount,
                        statusLine: vm.homeStatusMessage
                    )
                    .padding(.horizontal, 28)
                    .padding(.top, 2)

                    if vm.connectionState == .authenticationRequired {
                        Button("연결 설정 열기") { showSettings = true }
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(AriaTheme.mint)
                            .padding(.horizontal, 28)
                            .padding(.top, 12)
                            .accessibilityIdentifier("open-connection-settings")
                    }
                    if !vm.pendingCaptures.isEmpty {
                        Button("처리 대기 \(vm.pendingCaptures.count)개 확인", action: onCapture)
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(AriaTheme.amber)
                            .padding(.horizontal, 28)
                            .padding(.top, 12)
                            .accessibilityIdentifier("open-pending-inputs")
                    }

                    if let snapshot = vm.homeSnapshot {
                        HomeVitalsStrip(snapshot: snapshot, action: onOpenInsight)
                            .padding(.horizontal, 20)
                            .padding(.top, 16)
                    }

                    HomeComposer(
                        text: $vm.composerDraft,
                        isSending: vm.isSending,
                        onSend: sendComposer,
                        onCapture: onCapture
                    )
                    .padding(.horizontal, 20)
                    .padding(.top, 14)

                    HomeModeCard(isActive: isActive)
                        .padding(.horizontal, 20)
                        .padding(.top, 14)

                    HomeKeptSection(items: keptItems, onOpenSchedule: onOpenSchedule)
                        .padding(.horizontal, 22)
                        .padding(.top, 18)

                    HomeConversationSection(messages: conversationRows)
                        .padding(.horizontal, 28)
                        .padding(.top, 26)

                    Spacer().frame(height: 110)
                }
            }
        }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .onAppear {
            vm.refreshTodayLine(force: true)
            vm.loadChatHistory()
        }
        .onChange(of: isActive) { _, active in
            if active { vm.refreshTodayLine(force: true); vm.loadChatHistory() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaConnectionChanged)) { _ in vm.refreshTodayLine(force: true) }
        .onReceive(refreshTimer) { _ in
            guard scenePhase == .active, isActive else { return }
            vm.refreshTodayLine()
            if !vm.isSending { vm.loadChatHistory() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && isActive {
                vm.refreshTodayLine(force: true)
                vm.loadChatHistory()
            }
        }
    }

    private var conversationRows: [HomeConversationRow] {
        let history = vm.chatHistory.suffix(10).map {
            HomeConversationRow(isUser: $0.isUser, message: $0.content, time: $0.shortTime)
        }
        if !history.isEmpty { return Array(history) }

        if !vm.receipts.isEmpty {
            return vm.receipts.prefix(6).map {
                HomeConversationRow(isUser: $0.title != "ARIA", message: $0.subtitle, time: "방금")
            }
        }
        return []
    }

    private func sendComposer() {
        let text = vm.composerDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        if vm.send(text) { vm.composerDraft = "" }
    }
}

private struct HomeEditorialHeader: View {
    let connectionState: AriaConnectionState
    let onSettings: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Text("A R I A")
                .font(AriaTheme.label())
                .tracking(4)
                .foregroundColor(AriaTheme.gold)
            Spacer()
            HStack(spacing: 7) {
                Circle()
                    .fill(statusColor)
                    .frame(width: 5, height: 5)
                    .shadow(color: statusColor.opacity(0.9), radius: 8)
                Text(connectionState.label)
                    .font(AriaTheme.mono(10))
                    .tracking(1.4)
                    .foregroundColor(AriaTheme.textDim)
            }
            Button(action: onSettings) {
                Image(systemName: "gearshape")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundColor(AriaTheme.textSecondary)
                    .frame(width: 30, height: 30)
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("open-settings")
        }
        .padding(.horizontal, 28)
        .padding(.bottom, 4)
    }

    private var statusColor: Color {
        switch connectionState {
        case .checking: return AriaTheme.gold
        case .connected: return AriaTheme.mint
        case .offline, .authenticationRequired: return AriaTheme.rose
        }
    }
}

private struct OrbStatusSection: View {
    let status: String
    let active: Bool

    var body: some View {
        ZStack(alignment: .bottom) {
            AriaPresenceOrb(diameter: active ? 198 : 190, calm: !active)
                .frame(maxWidth: .infinity)
            Text(status)
                .font(AriaTheme.mono(10))
                .tracking(1.4)
                .foregroundColor(AriaTheme.mint.opacity(0.62))
                .padding(.bottom, 10)
        }
        .frame(height: 210)
    }
}

private struct HomeGreeting: View {
    let displayName: String
    let conversationCount: Int
    let rememberedCount: Int
    let statusLine: String

    var body: some View {
        VStack(spacing: 10) {
            Text("안녕, \(displayName).")
                .font(AriaTheme.editorial(34))
                .foregroundColor(AriaTheme.textPrimary)
            Text(subtitle)
                .font(.system(size: 13))
                .foregroundColor(AriaTheme.textSecondary)
                .multilineTextAlignment(.center)
                .lineSpacing(5)
        }
        .frame(maxWidth: .infinity)
    }

    private var subtitle: String {
        if conversationCount > 0 || rememberedCount > 0 {
            return "최근 대화 \(conversationCount)개를 이어보고 있어.\n오늘 챙길 건 \(rememberedCount)개로 정리했어."
        }
        return statusLine.isEmpty ? "아직 기록된 데이터가 없어." : statusLine
    }
}

private struct HomeVitalsStrip: View {
    let snapshot: TodayHomeSnapshot
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 0) {
                HomeVitalMetric(
                    icon: "bolt.heart.fill",
                    value: snapshot.selfConditionScore.map { "\($0)/10" }
                        ?? snapshot.conditionScore.map { "\($0)" }
                        ?? "—",
                    unit: snapshot.selfConditionScore == nil ? "컨디션" : "체감",
                    tint: AriaTheme.mint
                )
                HomeVitalDivider()
                HomeVitalMetric(
                    icon: "drop.fill",
                    value: "\(snapshot.waterCups)",
                    unit: "물 · 잔",
                    tint: Color.cyan
                )
                HomeVitalDivider()
                HomeVitalMetric(
                    icon: "scalemass.fill",
                    value: snapshot.latestWeightKg.map(PersonalStatusViewModel.weightText) ?? "—",
                    unit: "몸무게",
                    tint: AriaTheme.gold
                )
                HomeVitalDivider()
                HomeVitalMetric(
                    icon: "bed.double.fill",
                    value: shortSleep,
                    unit: "수면",
                    tint: AriaTheme.purple
                )
            }
            .padding(.vertical, 14)
            .background(
                RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .fill(AriaTheme.surface)
                    .overlay(
                        RoundedRectangle(cornerRadius: 20, style: .continuous)
                            .strokeBorder(AriaTheme.hairline, lineWidth: 1)
                    )
            )
        }
        .buttonStyle(.plain)
        .accessibilityLabel("오늘 상태 열기")
    }

    private var shortSleep: String {
        guard let minutes = snapshot.lastSleepMinutes, minutes > 0 else { return "—" }
        let hours = Double(minutes) / 60.0
        return String(format: "%.1fh", hours)
    }
}

private struct HomeVitalMetric: View {
    let icon: String
    let value: String
    let unit: String
    let tint: Color

    var body: some View {
        VStack(spacing: 5) {
            Image(systemName: icon)
                .font(.system(size: 11, weight: .semibold))
                .foregroundColor(tint)
            Text(value)
                .font(AriaTheme.mono(13, weight: .semibold))
                .foregroundColor(AriaTheme.textPrimary)
                .lineLimit(1)
                .minimumScaleFactor(0.72)
            Text(unit)
                .font(.system(size: 8.5, weight: .medium))
                .foregroundColor(AriaTheme.textDim)
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity)
    }
}

private struct HomeVitalDivider: View {
    var body: some View {
        Rectangle()
            .fill(AriaTheme.hairline)
            .frame(width: 1, height: 38)
    }
}

private struct HomeComposer: View {
    @Binding var text: String
    let isSending: Bool
    let onSend: () -> Void
    let onCapture: () -> Void

    private let editorHeight: CGFloat = 66

    var body: some View {
        HStack(alignment: .bottom, spacing: 12) {
            ZStack(alignment: .topLeading) {
                TextEditor(text: $text)
                    .accessibilityIdentifier("assistant-input")
                    .font(.system(size: 13))
                    .foregroundColor(AriaTheme.textPrimary)
                    .tint(AriaTheme.mint)
                    .scrollContentBackground(.hidden)
                    .background(.clear)
                    .frame(height: editorHeight)
                    .disabled(isSending)

                if text.isEmpty {
                    Text("ARIA에게 한 줄 남기기...")
                        .font(.system(size: 13))
                        .foregroundColor(AriaTheme.textDim)
                        .padding(.top, 8)
                        .padding(.leading, 4)
                        .allowsHitTesting(false)
                }
            }

            VStack(spacing: 10) {
                if isSending {
                    ProgressView()
                        .tint(AriaTheme.mint)
                        .scaleEffect(0.8)
                        .frame(width: 26, height: 26)
                }

                Rectangle()
                    .fill(AriaTheme.hairline)
                    .frame(width: 1, height: 16)

                Button(action: onCapture) {
                    Image(systemName: "square.and.pencil")
                        .font(.system(size: 16, weight: .medium))
                        .foregroundColor(AriaTheme.mint)
                        .frame(width: 26, height: 26)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("빠른 캡처 열기")

                Button(action: onSend) {
                    Image(systemName: "arrow.up")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundColor(.black)
                        .frame(width: 26, height: 26)
                        .background(Circle().fill(sendEnabled ? AriaTheme.mint : AriaTheme.textDim))
                }
                .buttonStyle(.plain)
                .disabled(!sendEnabled)
                .accessibilityLabel("보내기")
                .accessibilityIdentifier("assistant-send")
            }
        }
        .padding(.leading, 20)
        .padding(.trailing, 12)
        .padding(.vertical, 10)
        .background(
            RoundedRectangle(cornerRadius: 22, style: .continuous)
                .fill(AriaTheme.bg.opacity(0.88))
                .overlay(RoundedRectangle(cornerRadius: 22, style: .continuous).strokeBorder(AriaTheme.hairline.opacity(1.5), lineWidth: 1))
                .shadow(color: .black.opacity(0.35), radius: 20, x: 0, y: 8)
        )
    }

    private var sendEnabled: Bool {
        !isSending && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}

private struct HomeKeptSection: View {
    let items: [HomeKeptItem]
    let onOpenSchedule: () -> Void

    var body: some View {
        VStack(spacing: 12) {
            if items.isEmpty {
                EmptyState(icon: "tray", title: "아직 정리된 항목이 없어요", subtitle: "서버에 저장된 일정, 알림, 할 일이 생기면 여기에 표시돼요.")
                    .padding(.vertical, 22)
            } else {
                ForEach(items) { item in
                    HomeKeptCard(item: item)
                        .onTapGesture {
                            if item.kind == .schedule { onOpenSchedule() }
                        }
                    }
            }
        }
    }
}

private struct HomeKeptCard: View {
    let item: HomeKeptItem

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            Circle()
                .fill(item.tint)
                .frame(width: 8, height: 8)
                .shadow(color: item.tint.opacity(0.75), radius: 8)
                .padding(.top, 6)
            VStack(alignment: .leading, spacing: 5) {
                HStack(alignment: .firstTextBaseline) {
                    Text(item.title)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundColor(AriaTheme.textPrimary)
                    Spacer()
                    Text(item.time)
                        .font(AriaTheme.mono(10))
                        .tracking(0.8)
                        .foregroundColor(AriaTheme.textDim)
                }
                Text(item.message)
                    .font(.system(size: 13))
                    .foregroundColor(AriaTheme.textSecondary)
                    .lineSpacing(4)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 16)
        .background(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
        )
    }
}

private struct HomeConversationSection: View {
    let messages: [HomeConversationRow]

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Text("최근 대화")
                    .font(AriaTheme.label())
                    .tracking(1.6)
                    .foregroundColor(AriaTheme.textDim)
                Rectangle().fill(AriaTheme.hairline).frame(height: 1)
            }
            if messages.isEmpty {
                EmptyState(
                    icon: "bubble.left.and.bubble.right",
                    title: "최근 대화가 없어요",
                    subtitle: "대화를 시작하면 여기에 표시돼요."
                )
                .padding(.vertical, 18)
            } else {
                ForEach(messages) { msg in
                    ChatBubble(row: msg)
                }
            }
        }
    }
}

private struct ChatBubble: View {
    let row: HomeConversationRow

    var body: some View {
        HStack(alignment: .bottom, spacing: 8) {
            if row.isUser { Spacer(minLength: 48) }

            VStack(alignment: row.isUser ? .trailing : .leading, spacing: 3) {
                Text(row.message)
                    .font(.system(size: 14))
                    .foregroundColor(row.isUser ? .black : AriaTheme.textPrimary)
                    .lineSpacing(4)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(
                        RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .fill(row.isUser ? AriaTheme.mint : AriaTheme.surface)
                    )

                if !row.time.isEmpty {
                    Text(row.time)
                        .font(AriaTheme.mono(9))
                        .foregroundColor(AriaTheme.textDim)
                        .padding(row.isUser ? .trailing : .leading, 4)
                }
            }

            if !row.isUser { Spacer(minLength: 48) }
        }
    }
}

private struct HomeKeptItem: Identifiable {
    enum Kind { case schedule, task, capture, receipt }
    let id = UUID()
    let title: String
    let time: String
    let message: String
    let tint: Color
    let kind: Kind
}

private struct HomeConversationRow: Identifiable {
    let id = UUID()
    let isUser: Bool
    let message: String
    let time: String
}
