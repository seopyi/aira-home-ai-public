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
                VStack(spacing: 4) {
                    ZStack {
                        Circle()
                            .fill(AriaTheme.mint)
                            .frame(width: 46, height: 46)
                        Image(systemName: "plus")
                            .font(.system(size: 18, weight: .bold))
                            .foregroundColor(.black)
                    }
                    Text("캡처")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundColor(AriaTheme.textDim)
                }
            }
            .buttonStyle(.plain)
            .frame(maxWidth: .infinity)

            TabBarItem(icon: "chart.bar",  label: "인사이트", tag: 2, selected: $selected)
            TabBarItem(icon: "gearshape",  label: "설정",     tag: 3, selected: $selected)
        }
        .padding(.horizontal, 8)
        .padding(.top, 12)
        .padding(.bottom, 24)
        .background(
            Rectangle()
                .fill(Color(red: 0.08, green: 0.08, blue: 0.08))
                .ignoresSafeArea(edges: .bottom)
                .overlay(
                    Rectangle()
                        .fill(Color.white.opacity(0.06))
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
                    .font(.system(size: 10, weight: isSelected ? .semibold : .regular))
                    .foregroundColor(isSelected ? AriaTheme.mint : AriaTheme.textDim)
            }
        }
        .buttonStyle(.plain)
        .frame(maxWidth: .infinity)
    }
}

#Preview {
    ContentView()
}
