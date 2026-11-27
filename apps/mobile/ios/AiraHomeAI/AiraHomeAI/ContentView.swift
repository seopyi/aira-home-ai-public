import SwiftUI

struct ContentView: View {
    @StateObject private var ariaVm = AriaViewModel()
    @ObservedObject private var settings = AppSettings.shared
    @Environment(\.scenePhase) private var scenePhase
    @State private var selectedTab = 0
    @State private var showCapture = false
    @State private var showBriefing = false
    @State private var showSettings = false
    @State private var goalNotificationError: String?

    var body: some View {
        ZStack(alignment: .bottom) {
            ZStack {
                RetainedTabPanel(isActive: selectedTab == 0) {
                    HomeView(
                        vm: ariaVm, isActive: selectedTab == 0,
                        onOpenSchedule: { selectedTab = 1 },
                        onOpenInsight: { selectedTab = 3 },
                        onCapture: { showCapture = true }
                    )
                }
                RetainedTabPanel(isActive: selectedTab == 1) { ScheduleView(ariaVm: ariaVm, isActive: selectedTab == 1) }
                RetainedTabPanel(isActive: selectedTab == 2) { DayView(isActive: selectedTab == 2) }
                RetainedTabPanel(isActive: selectedTab == 3) { InsightView(isActive: selectedTab == 3) }
                RetainedTabPanel(isActive: selectedTab == 4) { GoalsView(isActive: selectedTab == 4) }
                RetainedTabPanel(isActive: selectedTab == 5) { MemoView(isActive: selectedTab == 5) }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .id(settings.connectionScope)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { AriaTabBar(selected: $selectedTab) }
        .preferredColorScheme(.dark)
        .sheet(isPresented: $showCapture) {
            CaptureView(vm: ariaVm)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showBriefing) { BriefingView() }
        .sheet(isPresented: $showSettings) {
            SettingsView(onAskSite: ariaVm.isSending ? nil : {
                showSettings = false
                selectedTab = 0
                _ = ariaVm.send("My website 지금 현황 알려줘")
            })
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

    private func openNotification(_ action: String) {
        switch action {
        case "open_briefing": showBriefing = true
        case "open_schedule": selectedTab = 1
        case "open_today": selectedTab = 2
        case "open_insight": selectedTab = 3
        case "open_goals": selectedTab = 4
        case "open_memory", "open_settings": showSettings = true
        default: selectedTab = 0
        }
    }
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
        ("circle.grid.2x2", "ARIA", 0),
        ("calendar", "캘린더", 1),
        ("waveform.path.ecg", "타임라인", 2),
        ("chart.xyaxis.line", "인사이트", 3),
        ("leaf", "꾸준히", 4),
        ("square.and.pencil", "메모", 5)
    ]

    var body: some View {
        HStack(spacing: 0) {
            ForEach(items, id: \.2) { icon, label, tag in
                TabBarItem(icon: icon, label: label, tag: tag, selected: $selected)
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 8)
        .padding(.bottom, 6)
        .background(
            Rectangle()
                .fill(AriaTheme.bg)
                .ignoresSafeArea(edges: .bottom)
                .overlay(Rectangle().fill(AriaTheme.hairline).frame(height: 1), alignment: .top)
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
                    .font(.system(size: 20, weight: .regular))
                    .foregroundColor(isSelected ? AriaTheme.mint : AriaTheme.textDim)
                    .frame(width: 26, height: 22)
                Text(label)
                    .font(.system(size: 9.5, weight: .medium))
                    .foregroundColor(isSelected ? AriaTheme.mint : AriaTheme.textDim)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .padding(.horizontal, 2)
            .padding(.vertical, 7)
            .frame(maxWidth: .infinity)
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
