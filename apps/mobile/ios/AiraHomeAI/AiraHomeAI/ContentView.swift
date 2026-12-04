import SwiftUI

struct ContentView: View {
    @StateObject private var ariaVm = AriaViewModel()
    @ObservedObject private var settings = AppSettings.shared
    @Environment(\.scenePhase) private var scenePhase
    @State private var selectedTab = ContentView.startScreen
    @State private var showCapture = false
    @State private var showBriefing = false
    @State private var showSettings = false
    @State private var goalNotificationError: String?
    @State private var keyboardShown = false

    var body: some View {
        ZStack(alignment: .bottom) {
            ZStack {
                RetainedTabPanel(isActive: selectedTab == AriaScreen.home) {
                    HomeView(
                        vm: ariaVm, isActive: selectedTab == AriaScreen.home,
                        onOpenSchedule: { selectedTab = AriaScreen.calendar },
                        onCapture: { showCapture = true },
                        onSettings: { showSettings = true }
                    )
                }
                RetainedTabPanel(isActive: selectedTab == AriaScreen.memo) {
                    MemoView(ariaVm: ariaVm, isActive: selectedTab == AriaScreen.memo,
                             onCapture: { showCapture = true }, onSettings: { showSettings = true })
                }
                RetainedTabPanel(isActive: selectedTab == AriaScreen.calendar) {
                    ScheduleView(ariaVm: ariaVm, isActive: selectedTab == AriaScreen.calendar, onSettings: { showSettings = true })
                }
                // 탭에는 없지만 설정 → 더 보기와 알림에서 여는 화면.
                RetainedTabPanel(isActive: selectedTab == AriaScreen.timeline) { DayView(isActive: selectedTab == AriaScreen.timeline) }
                RetainedTabPanel(isActive: selectedTab == AriaScreen.insight) { InsightView(isActive: selectedTab == AriaScreen.insight) }
                RetainedTabPanel(isActive: selectedTab == AriaScreen.goals) { GoalsView(isActive: selectedTab == AriaScreen.goals) }
                RetainedTabPanel(isActive: selectedTab == AriaScreen.status) {
                    TodayStatusView(vm: ariaVm, isActive: selectedTab == AriaScreen.status,
                                    onOpenInsight: { selectedTab = AriaScreen.insight }, onSettings: { showSettings = true })
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .id(settings.connectionScope)
        }
        // 키보드가 올라와 있는 동안은 탭바를 내려 입력칸이 키보드 바로 위에 붙게 한다.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if !keyboardShown { AriaTabBar(selected: $selectedTab) }
        }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in
            withAnimation(.easeOut(duration: 0.2)) { keyboardShown = true }
        }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in
            withAnimation(.easeOut(duration: 0.2)) { keyboardShown = false }
        }
        .preferredColorScheme(.dark)
        .sheet(isPresented: $showCapture) {
            CaptureView(vm: ariaVm)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showBriefing) { BriefingView() }
        .sheet(isPresented: $showSettings) {
            SettingsView(
                onAskSite: ariaVm.isSending ? nil : {
                    showSettings = false
                    selectedTab = AriaScreen.home
                    _ = ariaVm.send("My website 지금 현황 알려줘")
                },
                onOpenScreen: { screen in
                    showSettings = false
                    selectedTab = screen
                }
            )
        }
        .alert("실천 기록 확인", isPresented: Binding(get: { goalNotificationError != nil }, set: { if !$0 { goalNotificationError = nil } })) {
            Button("확인", role: .cancel) { goalNotificationError = nil }
        } message: { Text(goalNotificationError ?? "") }
        .onAppear {
            if let request = PracticeNotificationRoute.shared.take() {
                openNotification(request.action)
                goalNotificationError = request.error
            }
        }
        .task(id: settings.connectionScope + (scenePhase == .active ? ":active" : ":inactive")) {
            guard scenePhase == .active else { return }
            while !Task.isCancelled {
                await MobileReminderCoordinator.shared.refresh()
                do { try await Task.sleep(for: .seconds(30)) } catch { break }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaRemindersChanged)) { _ in
            Task { await MobileReminderCoordinator.shared.refresh() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaOpenDestination)) { notification in
            guard let action = notification.object as? String else { return }
            let request = PracticeNotificationRoute.shared.take()
            openNotification(action)
            goalNotificationError = request?.error ?? notification.userInfo?["error"] as? String
        }
    }

    /// 디버그 빌드에서만: `-aria_start_screen 2`처럼 실행 인자로 첫 화면을 고른다 (화면 확인·UI 테스트용).
    private static var startScreen: Int {
        #if DEBUG
        let value = UserDefaults.standard.integer(forKey: "aria_start_screen")
        return (AriaScreen.home...AriaScreen.status).contains(value) ? value : AriaScreen.home
        #else
        return AriaScreen.home
        #endif
    }

    private func openNotification(_ action: String) {
        switch action {
        case "open_briefing": showBriefing = true
        case "open_schedule": selectedTab = AriaScreen.calendar
        case "open_today": selectedTab = AriaScreen.timeline
        case "open_insight": selectedTab = AriaScreen.insight
        case "open_goals": selectedTab = AriaScreen.goals
        case "open_memory", "open_settings": showSettings = true
        default: selectedTab = AriaScreen.home
        }
    }
}

/// 화면 번호. 앞의 셋만 탭에 보인다.
enum AriaScreen {
    static let home = 0, memo = 1, calendar = 2
    static let timeline = 3, insight = 4, goals = 5, status = 6
}

// Keep opened screens alive without UIKit's five-tab limit and More navigation.
private struct RetainedTabPanel<Content: View>: View {
    let isActive: Bool
    @ViewBuilder let content: () -> Content
    @State private var hasOpened = false

    var body: some View {
        ZStack {
            if isActive || hasOpened {
                content()
                    .opacity(isActive ? 1 : 0)
                    .allowsHitTesting(isActive)
                    .accessibilityHidden(!isActive)
            }
        }
        .onAppear { if isActive { hasOpened = true } }
        .onChange(of: isActive) { _, active in if active { hasOpened = true } }
    }
}

private struct AriaTabBar: View {
    @Binding var selected: Int

    private let items: [(String, String, Int)] = [
        ("circle.grid.2x2", "ARIA", AriaScreen.home),
        ("square.and.pencil", "메모", AriaScreen.memo),
        ("calendar", "캘린더", AriaScreen.calendar)
    ]

    var body: some View {
        HStack(spacing: 0) {
            ForEach(items, id: \.2) { icon, label, tag in
                TabBarItem(icon: icon, label: label, tag: tag, selected: $selected)
            }
        }
        .padding(.horizontal, 8)
        .padding(.top, 8)
        .padding(.bottom, 2)
        .background(
            Rectangle()
                .fill(AriaTheme.bg)
                .ignoresSafeArea(edges: .bottom)
                .overlay(Rectangle().fill(AriaTheme.rule).frame(height: 1), alignment: .top)
        )
    }
}

private struct TabBarItem: View {
    let icon: String
    let label: String
    let tag: Int
    @Binding var selected: Int

    private var isSelected: Bool { selected == tag }

    var body: some View {
        Button(action: { selected = tag }) {
            VStack(spacing: 4) {
                Image(systemName: icon)
                    .font(.system(size: 19, weight: .regular))
                    .frame(width: 26, height: 22)
                Text(label)
                    .font(.system(size: 10, weight: isSelected ? .semibold : .medium))
                    .tracking(0.3)
                    .lineLimit(1)
            }
            .foregroundColor(isSelected ? AriaTheme.mint : Color.white.opacity(0.5))
            .frame(maxWidth: .infinity, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

struct ContentView_Previews: PreviewProvider {
    static var previews: some View {
        ContentView()
    }
}
