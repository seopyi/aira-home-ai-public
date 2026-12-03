import SwiftUI
import Combine

/// 새 홈에 자리가 없는 기존 기능을 모아 둔 화면 (설정 → 더 보기 → 오늘 상태).
/// 오늘의 문장, 컨디션·물·몸무게·수면, 집/외출 모드, 최근 대화.
struct TodayStatusView: View {
    @ObservedObject var vm: AriaViewModel
    var isActive = true
    var onOpenInsight: () -> Void
    var onSettings: () -> Void
    @Environment(\.scenePhase) private var scenePhase
    private let refreshTimer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    private var rememberedCount: Int {
        let waiting = vm.pendingCaptures.count + vm.receipts.count
        guard let snapshot = vm.homeSnapshot else { return waiting }
        return snapshot.eventCount + snapshot.taskCount + snapshot.alarmCount + waiting
    }

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    Text("오늘 상태")
                        .font(.system(size: 28, weight: .light)).tracking(-0.4)
                        .foregroundStyle(AriaTheme.textPrimary)
                        .accessibilityAddTraits(.isHeader)
                        .padding(.horizontal, AriaTheme.pageInset)

                    HomeDailyQuoteSection(
                        response: vm.dailyQuote,
                        error: vm.dailyQuoteError,
                        rememberedCount: rememberedCount,
                        statusLine: vm.homeStatusMessage,
                        onRetry: { vm.refreshDailyQuote(force: true) }
                    )
                    .padding(.horizontal, 28)
                    .padding(.top, 16)

                    if let snapshot = vm.homeSnapshot {
                        HomeVitalsStrip(snapshot: snapshot, action: onOpenInsight)
                            .padding(.horizontal, AriaTheme.pageInset)
                            .padding(.top, 16)
                    }

                    HomeModeCard(isActive: isActive)
                        .padding(.horizontal, AriaTheme.pageInset)
                        .padding(.top, 14)

                    HomeConversationSection(vm: vm)
                        .padding(.horizontal, AriaTheme.pageInset)
                        .padding(.top, 26)

                    Spacer().frame(height: 28)
                }
            }
        }
        .safeAreaInset(edge: .top, spacing: 0) {
            AriaHeaderBar(onSettings: onSettings).background(AriaTheme.bg).ariaInset(active: isActive)
        }
        .onAppear { refresh(force: true) }
        .onChange(of: isActive) { _, active in if active { refresh(force: true) } }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { refresh(force: true) } }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            if isActive { vm.refreshTodayLine(force: true) }
        }
        .onReceive(refreshTimer) { _ in
            guard scenePhase == .active, isActive else { return }
            vm.refreshTodayLine()
            vm.refreshDailyQuote()
            if !vm.isSending { vm.loadChatHistory() }
        }
    }

    private func refresh(force: Bool) {
        guard isActive else { return }
        vm.refreshTodayLine(force: force)
        vm.refreshDailyQuote()
        vm.loadChatHistory()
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
