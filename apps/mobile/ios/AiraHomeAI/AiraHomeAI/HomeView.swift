import SwiftUI

struct HomeView: View {
    @ObservedObject var vm: AriaViewModel
    var onOpenSchedule: () -> Void
    var onCapture: () -> Void
    @State private var showSettings = false

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            AriaTheme.bg.ignoresSafeArea()

            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 32) {
                    TopBar(onSettings: { showSettings = true })

                    // Orb + status
                    OrbStatusSection(message: vm.homeStatusMessage)

                    // 지금 긴박한 것
                    if let urgent = vm.urgentItem {
                        UrgentCard(item: urgent)
                    }

                    // 오늘 요약
                    if let snap = vm.homeSnapshot {
                        VStack(alignment: .leading, spacing: 14) {
                            AriaSectionHeader(title: "오늘")
                            TodayCard(snapshot: snap, onOpenSchedule: onOpenSchedule)
                        }
                    }

                    // 최근 캡처 (미처리)
                    if !vm.pendingCaptures.isEmpty {
                        VStack(alignment: .leading, spacing: 14) {
                            AriaSectionHeader(title: "처리 대기")
                            PendingCaptureList(items: vm.pendingCaptures)
                        }
                    }

                    Spacer().frame(height: 100)
                }
                .padding(.horizontal, 22)
                .padding(.top, 8)
            }

            // 빠른 캡처 버튼
            CaptureFloatingButton(action: onCapture)
                .padding(.trailing, 22)
                .padding(.bottom, 32)
        }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .onAppear { vm.refreshTodayLine() }
    }
}

// MARK: - Top bar

private struct TopBar: View {
    let onSettings: () -> Void

    var body: some View {
        HStack {
            Text("ARIA")
                .font(.system(size: 15, weight: .light))
                .tracking(4)
                .foregroundColor(AriaTheme.textSecondary)
            Spacer()
            Button(action: onSettings) {
                Image(systemName: "gearshape")
                    .font(.system(size: 18, weight: .light))
                    .foregroundColor(AriaTheme.textSecondary)
            }
        }
        .padding(.top, 12)
    }
}

// MARK: - Orb + status

private struct OrbStatusSection: View {
    let message: String

    var body: some View {
        VStack(spacing: 20) {
            AriaPresenceOrb(diameter: 160, calm: true)
                .frame(maxWidth: .infinity)

            Text(message)
                .font(AriaTheme.body())
                .foregroundColor(AriaTheme.textSecondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: .infinity)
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
        .padding(22)
        .background(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .fill(AriaTheme.urgent.opacity(0.08))
                .overlay(
                    RoundedRectangle(cornerRadius: 20, style: .continuous)
                        .strokeBorder(AriaTheme.urgent.opacity(0.2), lineWidth: 1)
                )
        )
    }
}

// MARK: - Today card

private struct TodayCard: View {
    let snapshot: TodayHomeSnapshot
    let onOpenSchedule: () -> Void

    var body: some View {
        AriaCard {
            VStack(alignment: .leading, spacing: 16) {
                TodayRow(icon: "calendar", label: "일정", value: snapshot.scheduleLine)
                Divider().background(Color.white.opacity(0.08))
                TodayRow(icon: "bell", label: "알림", value: snapshot.remindersLine)
                Divider().background(Color.white.opacity(0.08))
                TodayRow(icon: "checkmark.circle", label: "할 일", value: snapshot.notesLine)

                Button(action: onOpenSchedule) {
                    Text("전체 보기")
                        .font(AriaTheme.caption())
                        .foregroundColor(AriaTheme.mint)
                        .padding(.top, 4)
                }
            }
        }
    }
}

private struct TodayRow: View {
    let icon: String
    let label: String
    let value: String

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 13))
                .foregroundColor(AriaTheme.mint)
                .frame(width: 20)
                .padding(.top, 2)

            VStack(alignment: .leading, spacing: 3) {
                Text(label)
                    .font(AriaTheme.label())
                    .foregroundColor(AriaTheme.textDim)
                    .tracking(0.6)
                Text(value)
                    .font(AriaTheme.body())
                    .foregroundColor(AriaTheme.textPrimary)
                    .lineSpacing(2)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Pending captures

private struct PendingCaptureList: View {
    let items: [CaptureItem]

    var body: some View {
        VStack(spacing: 8) {
            ForEach(items.prefix(3)) { item in
                HStack(spacing: 12) {
                    RoundedRectangle(cornerRadius: 3)
                        .fill(AriaTheme.warn)
                        .frame(width: 3, height: 36)

                    Text(item.text)
                        .font(AriaTheme.body())
                        .foregroundColor(AriaTheme.textPrimary)
                        .lineLimit(2)

                    Spacer()

                    Text(item.timeAgo)
                        .font(AriaTheme.caption())
                        .foregroundColor(AriaTheme.textDim)
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
                .background(
                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                        .fill(AriaTheme.surface)
                )
            }
        }
    }
}

// MARK: - Floating capture button

private struct CaptureFloatingButton: View {
    let action: () -> Void
    @State private var pressed = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Image(systemName: "plus")
                    .font(.system(size: 15, weight: .semibold))
                Text("지금 적기")
                    .font(.system(size: 15, weight: .semibold))
            }
            .foregroundColor(.black)
            .padding(.horizontal, 22)
            .padding(.vertical, 14)
            .background(
                Capsule()
                    .fill(AriaTheme.mint)
            )
            .scaleEffect(pressed ? 0.95 : 1.0)
        }
        .buttonStyle(.plain)
        .simultaneousGesture(
            DragGesture(minimumDistance: 0)
                .onChanged { _ in withAnimation(.easeOut(duration: 0.1)) { pressed = true } }
                .onEnded   { _ in withAnimation(.easeOut(duration: 0.15)) { pressed = false } }
        )
    }
}
