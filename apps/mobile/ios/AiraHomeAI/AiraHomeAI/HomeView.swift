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
                        isSending: vm.isSending,
                        onSettings: { showSettings = true }
                    )
                        .padding(.top, 8)

                    HomeDailyQuoteSection(
                        response: vm.dailyQuote,
                        error: vm.dailyQuoteError,
                        rememberedCount: rememberedCount,
                        statusLine: vm.homeStatusMessage,
                        onRetry: { vm.refreshDailyQuote(force: true) }
                    )
                    .padding(.horizontal, 28)
                    .padding(.top, 20)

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

                    HomeComposer(
                        text: $vm.composerDraft,
                        isSending: vm.isSending,
                        isActive: isActive,
                        onSend: sendComposer,
                        onCapture: onCapture
                    )
                    .padding(.horizontal, AriaTheme.pageInset)
                    .padding(.top, 14)

                    if let snapshot = vm.homeSnapshot {
                        HomeVitalsStrip(snapshot: snapshot, action: onOpenInsight)
                            .padding(.horizontal, AriaTheme.pageInset)
                            .padding(.top, 16)
                    }

                    HomeModeCard(isActive: isActive)
                        .padding(.horizontal, AriaTheme.pageInset)
                        .padding(.top, 14)

                    HomeKeptSection(items: keptItems, onOpenSchedule: onOpenSchedule)
                        .padding(.horizontal, AriaTheme.pageInset)
                        .padding(.top, 18)

                    HomeConversationSection(vm: vm)
                        .padding(.horizontal, AriaTheme.pageInset)
                        .padding(.top, 26)

                    Spacer().frame(height: 28)
                }
            }
        }
        .sheet(isPresented: $showSettings) {
            SettingsView(onAskSite: vm.isSending ? nil : {
                showSettings = false
                _ = vm.send("My website 지금 현황 알려줘")
            })
        }
        .onAppear {
            vm.refreshTodayLine(force: true)
            vm.refreshDailyQuote()
            vm.loadChatHistory()
        }
        .task(id: settings.connectionScope) {
            if isActive { vm.refreshDailyQuote() }
        }
        .onChange(of: isActive) { _, active in
            if active { vm.refreshTodayLine(force: true); vm.refreshDailyQuote(); vm.loadChatHistory() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaConnectionChanged)) { _ in
            vm.refreshTodayLine(force: true)
            vm.refreshDailyQuote(force: true)
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            vm.refreshTodayLine(force: true)
        }
        .onReceive(refreshTimer) { _ in
            guard scenePhase == .active, isActive else { return }
            vm.refreshTodayLine()
            vm.refreshDailyQuote()
            if !vm.isSending { vm.loadChatHistory() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && isActive {
                vm.refreshTodayLine(force: true)
                vm.refreshDailyQuote()
                vm.loadChatHistory()
            }
        }
    }

    private func sendComposer() {
        let text = vm.composerDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        if vm.send(text) { vm.composerDraft = "" }
    }
}

private struct HomeEditorialHeader: View {
    let connectionState: AriaConnectionState
    let isSending: Bool
    let onSettings: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            AriaWordmark()
            Spacer()
            HStack(spacing: 5) {
                ZStack {
                    Circle().fill(statusColor.opacity(0.1)).frame(width: 24, height: 24)
                    Circle().fill(statusColor).frame(width: 7, height: 7)
                        .shadow(color: statusColor.opacity(isSending ? 0.9 : 0.5), radius: 7)
                }.accessibilityHidden(true)
                Text(isSending ? "응답 중" : connectionState.label)
                    .font(AriaTheme.caption())
                    .foregroundStyle(AriaTheme.textSecondary)
            }
            Button(action: onSettings) {
                Image(systemName: "gearshape")
                    .font(.system(size: 16, weight: .regular))
                    .foregroundStyle(AriaTheme.textSecondary)
                    .frame(width: 44, height: 44)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("설정")
            .accessibilityIdentifier("open-settings")
        }
        .padding(.leading, AriaTheme.pageInset)
        .padding(.trailing, 14)
    }

    private var statusColor: Color {
        switch connectionState {
        case .checking: return AriaTheme.gold
        case .connected: return AriaTheme.mint
        case .offline, .authenticationRequired: return AriaTheme.rose
        }
    }
}

private struct HomeVitalsStrip: View {
    let snapshot: TodayHomeSnapshot
    let action: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            Button(action: action) {
                HStack(spacing: 0) {
                    HomeVitalMetric(
                        icon: "bolt.heart",
                        value: snapshot.conditionScore.map { "\($0)" } ?? "—",
                        unit: "컨디션",
                        tint: AriaTheme.mint
                    )
                    HomeVitalDivider()
                    HomeVitalMetric(
                        icon: "drop",
                        value: snapshot.waterMl.map { "\($0)" } ?? "\(snapshot.waterCups)",
                        unit: snapshot.waterMl == nil ? "물 · 잔" : "물 · mL",
                        tint: Color.cyan
                    )
                    HomeVitalDivider()
                    HomeVitalMetric(
                        icon: "scalemass",
                        value: snapshot.latestWeightKg.map(PersonalStatusViewModel.weightText) ?? "—",
                        unit: "몸무게",
                        tint: AriaTheme.gold
                    )
                    HomeVitalDivider()
                    HomeVitalMetric(
                        icon: "bed.double",
                        value: shortSleep,
                        unit: "수면",
                        tint: AriaTheme.purple
                    )
                }
                .padding(.vertical, 14)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("오늘 상태 열기")

            Rectangle().fill(AriaTheme.hairline).frame(height: 1)
                .padding(.horizontal, 16)
            ConditionResultView(condition: snapshot.condition, compact: true)
                .padding(12)
        }
        .background(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(
                    RoundedRectangle(cornerRadius: 20, style: .continuous)
                        .strokeBorder(AriaTheme.hairline, lineWidth: 1)
                )
        )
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
        VStack(spacing: 7) {
            Image(systemName: icon)
                .font(.system(size: 14, weight: .regular))
                .foregroundColor(tint)
            Text(value)
                .font(AriaTheme.editorial(19, weight: .medium))
                .monospacedDigit()
                .foregroundColor(AriaTheme.textPrimary)
                .lineLimit(1)
                .minimumScaleFactor(0.72)
            Text(unit)
                .font(.system(size: 10))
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
    let isActive: Bool
    let onSend: () -> Void
    let onCapture: () -> Void
    @FocusState private var isFocused: Bool
    @ScaledMetric(relativeTo: .body) private var editorHeight: CGFloat = 44

    var body: some View {
        HStack(alignment: .center, spacing: 4) {
            ZStack(alignment: .topLeading) {
                TextEditor(text: $text)
                    .focused($isFocused)
                    .accessibilityIdentifier("assistant-input")
                    .font(.system(size: 14))
                    .foregroundStyle(AriaTheme.textPrimary)
                    .tint(AriaTheme.mint)
                    .scrollContentBackground(.hidden)
                    .frame(height: editorHeight)
                    .disabled(isSending)
                if text.isEmpty {
                    Text("ARIA에게 한 줄 남기기...")
                        .font(.system(size: 14))
                        .foregroundStyle(AriaTheme.textDim)
                        .padding(.top, 8).padding(.leading, 4)
                        .allowsHitTesting(false)
                }
            }
            Button(action: onCapture) {
                Image(systemName: "square.and.pencil")
                    .font(.system(size: 17))
                    .foregroundStyle(AriaTheme.textSecondary)
                    .frame(width: 44, height: 44)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("빠른 캡처 열기")
            Button {
                isFocused = false
                onSend()
            } label: {
                ZStack {
                    Circle().fill(sendEnabled ? AriaTheme.mint : AriaTheme.surface2)
                        .frame(width: 34, height: 34)
                    if isSending {
                        ProgressView().tint(AriaTheme.mint).scaleEffect(0.8)
                    } else {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(sendEnabled ? AriaTheme.bg : AriaTheme.textDim)
                    }
                }.frame(width: 44, height: 44)
            }
            .buttonStyle(.plain)
            .disabled(!sendEnabled)
            .accessibilityLabel("보내기")
            .accessibilityIdentifier("assistant-send")
        }
        .padding(.leading, 14).padding(.trailing, 6).padding(.vertical, 8)
        .ariaSurface()
        .onChange(of: isActive) { _, active in if !active { isFocused = false } }
    }

    private var sendEnabled: Bool {
        !isSending && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
}

private struct HomeKeptSection: View {
    let items: [HomeKeptItem]
    let onOpenSchedule: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            AriaSectionHeading(title: "오늘 챙길 것")
            if items.isEmpty {
                EmptyState(icon: "tray", title: "아직 정리된 항목이 없어요", subtitle: "서버에 저장된 일정, 알림, 할 일이 생기면 여기에 표시돼요.")
                    .padding(.vertical, 22)
            } else {
                VStack(spacing: 0) {
                    ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                        if index > 0 { Rectangle().fill(AriaTheme.hairline).frame(height: 1).padding(.leading, 20) }
                        if item.kind == .schedule {
                            Button(action: onOpenSchedule) { HomeKeptCard(item: item) }.buttonStyle(.plain)
                        } else {
                            HomeKeptCard(item: item)
                        }
                    }
                }
                .padding(.horizontal, 16)
                .ariaSurface()
            }
        }
    }
}

private struct HomeKeptCard: View {
    let item: HomeKeptItem

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Circle().fill(item.tint).frame(width: 6, height: 6).padding(.top, 6)
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline) {
                    Text(item.title).font(.system(size: 14, weight: .medium)).foregroundStyle(AriaTheme.textPrimary)
                    Spacer(minLength: 8)
                    Text(item.time).font(AriaTheme.mono(11)).foregroundStyle(AriaTheme.textSecondary)
                }
                Text(item.message).font(.system(size: 12)).foregroundStyle(AriaTheme.textSecondary)
                    .lineSpacing(4).fixedSize(horizontal: false, vertical: true)
            }
            if item.kind == .schedule {
                Image(systemName: "chevron.right").font(.system(size: 10)).foregroundStyle(AriaTheme.textDim).padding(.top, 3)
            }
        }
        .padding(.vertical, 14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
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
