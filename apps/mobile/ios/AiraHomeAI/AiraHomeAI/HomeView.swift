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
                VStack(alignment: .leading, spacing: 10) {
                    AriaTopBar(trailingIcon: "gearshape", trailingAction: { showSettings = true })

                    // Orb + status
                    OrbStatusSection(message: vm.homeStatusMessage)

                    // 지금 긴박한 것
                    if let urgent = vm.urgentItem {
                        UrgentCard(item: urgent)
                            .padding(.horizontal, 20)
                    }

                    // 오늘 요약
                    if let snap = vm.homeSnapshot {
                        BriefingCard(snapshot: snap)
                            .padding(.horizontal, 20)
                            .padding(.top, 2)

                        VStack(alignment: .leading, spacing: 10) {
                            SectionHead(title: "오늘", actionTitle: "전체 보기", action: onOpenSchedule)
                            TodayCard(snapshot: snap, onOpenSchedule: onOpenSchedule)
                        }
                        .padding(.horizontal, 20)
                        .padding(.top, 10)
                    }

                    // 최근 캡처 (미처리)
                    if !vm.pendingCaptures.isEmpty {
                        VStack(alignment: .leading, spacing: 10) {
                            SectionHead(title: "할 일", actionTitle: "전체 보기", action: onOpenSchedule)
                            PendingCaptureList(items: vm.pendingCaptures)
                        }
                        .padding(.horizontal, 20)
                        .padding(.top, 4)
                    }

                    Spacer().frame(height: 100)
                }
                .padding(.top, 0)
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

// MARK: - Orb + status

private struct OrbStatusSection: View {
    let message: String

    var body: some View {
        VStack(spacing: 0) {
            ZStack(alignment: .bottom) {
                AriaPresenceOrb(diameter: 180, calm: true)
                .frame(maxWidth: .infinity)

                Text("대기 중")
                    .font(.system(size: 10, weight: .medium, design: .monospaced))
                    .tracking(1.4)
                    .foregroundColor(AriaTheme.mint.opacity(0.55))
                    .padding(.bottom, 10)
            }
            .frame(height: 200)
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
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.urgent.opacity(0.08))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(AriaTheme.urgent.opacity(0.2), lineWidth: 1)
                )
        )
    }
}

// MARK: - Briefing

private struct BriefingCard: View {
    let snapshot: TodayHomeSnapshot

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Circle()
                    .fill(AriaTheme.mint.opacity(0.9))
                    .frame(width: 6, height: 6)
                    .shadow(color: AriaTheme.mint.opacity(0.7), radius: 6)
                Text("오늘의 브리핑")
                    .font(AriaTheme.label())
                    .tracking(1.0)
                    .foregroundColor(AriaTheme.mint.opacity(0.75))
            }

            Text("오늘 일정 \(snapshot.eventCount)개, 알림 \(snapshot.alarmCount)개 예정.\n할 일 \(snapshot.taskCount)개 남아있어요. 흐름을 확인해보세요.")
                .font(.system(size: 13, weight: .regular))
                .foregroundColor(AriaTheme.textSecondary)
                .lineSpacing(5)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [AriaTheme.mint.opacity(0.08), Color(red: 0.0, green: 0.47, blue: 0.43).opacity(0.04)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(AriaTheme.mint.opacity(0.15), lineWidth: 1)
                )
        )
    }
}

private struct SectionHead: View {
    let title: String
    let actionTitle: String
    let action: () -> Void

    var body: some View {
        HStack {
            AriaSectionHeader(title: title)
            Spacer()
            Button(actionTitle, action: action)
                .font(AriaTheme.caption())
                .foregroundColor(AriaTheme.mint.opacity(0.70))
        }
    }
}

// MARK: - Today card

private struct TodayCard: View {
    let snapshot: TodayHomeSnapshot
    let onOpenSchedule: () -> Void

    var body: some View {
        VStack(spacing: 10) {
            TodayRow(icon: "calendar", iconColor: AriaTheme.mint, label: "일정", value: snapshot.scheduleLine, badge: snapshot.eventCount > 0 ? "D-0" : nil)
            TodayRow(icon: "bell", iconColor: AriaTheme.amber, label: "알림", value: snapshot.remindersLine, badge: snapshot.alarmCount > 0 ? "+\(snapshot.alarmCount)" : nil)
            TodayRow(icon: "checkmark.circle", iconColor: AriaTheme.purple, label: "할 일", value: snapshot.notesLine, badge: snapshot.taskCount > 0 ? "\(snapshot.taskCount)" : nil)
        }
    }
}

private struct TodayRow: View {
    let icon: String
    let iconColor: Color
    let label: String
    let value: String
    let badge: String?

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 16, weight: .medium))
                .foregroundColor(iconColor)
                .frame(width: 36, height: 36)
                .background(
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(iconColor.opacity(0.12))
                )

            VStack(alignment: .leading, spacing: 3) {
                Text(label)
                    .font(AriaTheme.label())
                    .foregroundColor(AriaTheme.textDim)
                    .tracking(0.8)
                Text(value)
                    .font(AriaTheme.body())
                    .foregroundColor(AriaTheme.textPrimary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .lineSpacing(2)
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            if let badge {
                Text(badge)
                    .font(.system(size: 10, weight: .medium, design: .monospaced))
                    .foregroundColor(iconColor.opacity(0.95))
                    .padding(.horizontal, 9)
                    .padding(.vertical, 3)
                    .background(Capsule().fill(iconColor.opacity(0.10)))
                    .overlay(Capsule().strokeBorder(iconColor.opacity(0.18), lineWidth: 1))
            }
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
        )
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
                    Image(systemName: "circle")
                        .font(.system(size: 20))
                        .foregroundColor(AriaTheme.textDim)

                    Text(item.text)
                        .font(.system(size: 13.5))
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
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .fill(AriaTheme.surface)
                        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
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
