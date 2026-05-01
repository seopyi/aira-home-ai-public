import SwiftUI

struct ContentView: View {
    @StateObject private var ariaVm = AriaViewModel()
    @State private var selectedTab = 0
    @State private var showCapture = false

    var body: some View {
        ZStack(alignment: .bottom) {
            Group {
                switch selectedTab {
                case 0:
                    HomeView(
                        vm: ariaVm,
                        onOpenSchedule: { selectedTab = 1 },
                        onCapture: { showCapture = true }
                    )
                case 1:
                    ScheduleView()
                case 2:
                    InsightView()
                case 3:
                    SettingsView()
                default:
                    HomeView(
                        vm: ariaVm,
                        onOpenSchedule: { selectedTab = 1 },
                        onCapture: { showCapture = true }
                    )
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            AriaTabBar(selected: $selectedTab, onCapture: { showCapture = true })
        }
        .preferredColorScheme(.dark)
        .sheet(isPresented: $showCapture) {
            CaptureView(vm: ariaVm)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
    }
}

// MARK: - Custom Tab Bar

private struct AriaTabBar: View {
    @Binding var selected: Int
    let onCapture: () -> Void

    var body: some View {
        HStack(spacing: 0) {
            TabBarItem(icon: "house",      label: "홈",      tag: 0, selected: $selected)
            TabBarItem(icon: "calendar",   label: "스케줄",   tag: 1, selected: $selected)

            // Center capture button
            Button(action: onCapture) {
                Image(systemName: "plus")
                    .font(.system(size: 22, weight: .light))
                    .foregroundColor(AriaTheme.bg)
                    .frame(width: 46, height: 46)
                    .background(
                        Circle()
                            .fill(
                                LinearGradient(
                                    colors: [AriaTheme.mint.opacity(0.95), Color(red: 0.0, green: 0.62, blue: 0.55).opacity(0.95)],
                                    startPoint: .topLeading,
                                    endPoint: .bottomTrailing
                                )
                            )
                            .shadow(color: AriaTheme.mint.opacity(0.30), radius: 16, x: 0, y: 4)
                    )
                    .offset(y: -8)
            }
            .buttonStyle(.plain)
            .frame(maxWidth: .infinity)

            TabBarItem(icon: "chart.bar",  label: "인사이트", tag: 2, selected: $selected)
            TabBarItem(icon: "gearshape",  label: "설정",     tag: 3, selected: $selected)
        }
        .padding(.horizontal, 8)
        .padding(.top, 10)
        .padding(.bottom, 4)
        .background(
            Rectangle()
                .fill(AriaTheme.bg.opacity(0.95))
                .ignoresSafeArea(edges: .bottom)
                .overlay(
                    Rectangle()
                        .fill(AriaTheme.hairline)
                        .frame(height: 1),
                    alignment: .top
                )
        )
    }
}

private struct TabBarItem: View {
    let icon: String
    let label: String
    let tag: Int
    @Binding var selected: Int

    var isSelected: Bool { selected == tag }

    var body: some View {
        Button(action: { selected = tag }) {
            VStack(spacing: 4) {
                Image(systemName: isSelected ? "\(icon).fill" : icon)
                    .font(.system(size: 20))
                    .foregroundColor(isSelected ? AriaTheme.mint : AriaTheme.textDim)
                Text(label)
                    .font(.system(size: 9.5, weight: .medium))
                    .foregroundColor(isSelected ? AriaTheme.mint : AriaTheme.textDim)
                    .tracking(0.4)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 4)
            .background(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(isSelected ? AriaTheme.mint.opacity(0.08) : .clear)
            )
        }
        .buttonStyle(.plain)
        .frame(maxWidth: .infinity)
    }
}

struct ContentView_Previews: PreviewProvider {
    static var previews: some View {
        ContentView()
    }
}
