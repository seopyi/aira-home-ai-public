import SwiftUI

struct ContentView: View {
    @StateObject private var ariaVm = AriaViewModel()
    @ObservedObject private var settings = AppSettings.shared
    @State private var selectedTab = 0
    @State private var showCapture = false
    @State private var showBriefing = false
    @State private var showSettings = false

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
                RetainedTabPanel(isActive: selectedTab == 5) {
                    SitesView(isActive: selectedTab == 5, canAsk: !ariaVm.isSending) {
                        selectedTab = 0
                        _ = ariaVm.send("My website 지금 현황 알려줘")
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .id(settings.connectionScope)

            AriaTabBar(selected: $selectedTab)
        }
        .preferredColorScheme(.dark)
        .sheet(isPresented: $showCapture) {
            CaptureView(vm: ariaVm)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showBriefing) { BriefingView() }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .onReceive(NotificationCenter.default.publisher(for: .ariaOpenDestination)) { notification in
            guard let action = notification.object as? String else { return }
            switch action {
            case "open_briefing": showBriefing = true
            case "open_schedule": selectedTab = 1
            case "open_today": selectedTab = 2
            case "open_insight": selectedTab = 3
            case "open_memory", "open_settings": showSettings = true
            default: selectedTab = 0
            }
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
        ("square.grid.3x3", "캘린더", 1),
        ("waveform.path.ecg", "타임라인", 2),
        ("chart.xyaxis.line", "인사이트", 3),
        ("scope", "목표", 4),
        ("globe", "내 사이트", 5)
    ]

    var body: some View {
        HStack(spacing: 0) {
            ForEach(items, id: \.2) { icon, label, tag in
                TabBarItem(icon: icon, label: label, tag: tag, selected: $selected)
            }
        }
        .padding(.horizontal, 8)
        .padding(.top, 10)
        .padding(.bottom, 4)
        .background(
            Rectangle()
                .fill(AriaTheme.bg.opacity(0.96))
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
                    .font(.system(size: 20, weight: isSelected ? .semibold : .regular))
                    .foregroundColor(isSelected ? AriaTheme.mint : AriaTheme.textDim)
                    .frame(width: 26, height: 22)
                Text(label)
                    .font(.system(size: 9.5, weight: .medium))
                    .foregroundColor(isSelected ? AriaTheme.mint : AriaTheme.textDim)
                    .tracking(0.3)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 5)
            .frame(maxWidth: .infinity)
            .background(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(isSelected ? AriaTheme.mint.opacity(0.08) : .clear)
            )
        }
        .buttonStyle(.plain)
    }
}

struct ContentView_Previews: PreviewProvider {
    static var previews: some View {
        ContentView()
    }
}
