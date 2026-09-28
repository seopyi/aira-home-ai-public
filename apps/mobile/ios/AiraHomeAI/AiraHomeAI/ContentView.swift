import SwiftUI

struct ContentView: View {
    @StateObject private var ariaVm = AriaViewModel()
    @State private var selectedTab = 0
    @State private var showCapture = false
    @State private var showBriefing = false

    var body: some View {
        ZStack(alignment: .bottom) {
            Group {
                switch selectedTab {
                case 0:
                    HomeView(
                        vm: ariaVm,
                        onOpenSchedule: { selectedTab = 1 },
                        onOpenInsight: { selectedTab = 3 },
                        onCapture: { showCapture = true }
                    )
                case 1:
                    ScheduleView(ariaVm: ariaVm)
                case 2:
                    DayView()
                case 3:
                    InsightView()
                case 4:
                    MemoryView()
                default:
                    HomeView(
                        vm: ariaVm,
                        onOpenSchedule: { selectedTab = 1 },
                        onOpenInsight: { selectedTab = 3 },
                        onCapture: { showCapture = true }
                    )
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            AriaTabBar(selected: $selectedTab)
        }
        .preferredColorScheme(.dark)
        .sheet(isPresented: $showCapture) {
            CaptureView(vm: ariaVm)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showBriefing) { BriefingView() }
        .onReceive(NotificationCenter.default.publisher(for: .ariaOpenDestination)) { notification in
            guard let action = notification.object as? String else { return }
            switch action {
            case "open_briefing": showBriefing = true
            case "open_schedule": selectedTab = 1
            case "open_today": selectedTab = 2
            case "open_insight": selectedTab = 3
            case "open_memory", "open_settings": selectedTab = 4
            default: selectedTab = 0
            }
        }
    }
}

private struct AriaTabBar: View {
    @Binding var selected: Int

    private let items: [(String, String, Int)] = [
        ("circle.grid.2x2", "ARIA", 0),
        ("square.grid.3x3", "캘린더", 1),
        ("waveform.path.ecg", "타임라인", 2),
        ("chart.xyaxis.line", "인사이트", 3),
        ("brain", "메모리", 4)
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
