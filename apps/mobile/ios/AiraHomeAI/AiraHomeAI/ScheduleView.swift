import SwiftUI
import Combine

struct ScheduleView: View {
    @State private var selectedDay = 12

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    ScheduleHeader()
                        .padding(.horizontal, 28)
                        .padding(.top, 20)
                    MonthFlowCalendar(selectedDay: $selectedDay)
                        .padding(.horizontal, 22)
                        .padding(.top, 18)
                    SelectedDaySummary()
                        .padding(.horizontal, 28)
                        .padding(.top, 28)
                    MiniAgenda()
                        .padding(.horizontal, 28)
                        .padding(.top, 18)
                    Spacer().frame(height: 110)
                }
            }
        }
    }
}

private struct ScheduleHeader: View {
    var body: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 6) {
                Text("흐름 · 월간")
                    .font(AriaTheme.label())
                    .tracking(1.5)
                    .foregroundColor(AriaTheme.mint)
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text("5월").font(AriaTheme.editorial(40)).foregroundColor(AriaTheme.textPrimary)
                    Text("2026").font(AriaTheme.editorial(34)).foregroundColor(AriaTheme.textDim)
                }
            }
            Spacer()
            HStack(spacing: 10) {
                Image(systemName: "chevron.left")
                Image(systemName: "chevron.right")
            }
            .font(.system(size: 16, weight: .medium))
            .foregroundColor(AriaTheme.textSecondary)
        }
    }
}

private struct MonthFlowCalendar: View {
    @Binding var selectedDay: Int
    private let dayLabels = ["일", "월", "화", "수", "목", "금", "토"]
    private let density = [1: 1, 2: 2, 5: 1, 6: 3, 8: 1, 9: 4, 11: 2, 12: 4, 13: 2, 14: 1, 15: 5, 18: 1, 19: 2, 21: 1, 22: 3, 26: 2, 28: 1, 30: 1]

    private var cells: [CalendarCell] {
        var result = (0..<5).map { CalendarCell(day: 27 + $0, inMonth: false) }
        result += (1...31).map { CalendarCell(day: $0, inMonth: true) }
        while result.count % 7 != 0 {
            result.append(CalendarCell(day: result.count - 35, inMonth: false))
        }
        return result
    }

    var body: some View {
        VStack(spacing: 8) {
            HStack {
                ForEach(Array(dayLabels.enumerated()), id: \.offset) { _, label in
                    Text(label)
                        .font(AriaTheme.label())
                        .tracking(1.2)
                        .foregroundColor(AriaTheme.textDim)
                        .frame(maxWidth: .infinity)
                }
            }
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 0), count: 7), spacing: 0) {
                ForEach(cells) { cell in
                    MonthFlowCell(
                        day: cell.day,
                        inMonth: cell.inMonth,
                        count: density[cell.day] ?? 0,
                        selected: cell.inMonth && cell.day == selectedDay,
                        tint: tint(for: cell.day),
                        onTap: { if cell.inMonth { selectedDay = cell.day } }
                    )
                }
            }
        }
    }

    private func tint(for day: Int) -> Color {
        if day == 15 || day == 22 { return AriaTheme.rose }
        if day == 9 { return AriaTheme.sage }
        return AriaTheme.gold
    }
}

private struct CalendarCell: Identifiable {
    let id = UUID()
    let day: Int
    let inMonth: Bool
}

private struct MonthFlowCell: View {
    let day: Int
    let inMonth: Bool
    let count: Int
    let selected: Bool
    let tint: Color
    let onTap: () -> Void

    var body: some View {
        Button(action: onTap) {
            VStack(spacing: 8) {
                Text("\(day)")
                    .font(AriaTheme.editorial(17, weight: selected ? .medium : .light))
                    .foregroundColor(selected ? AriaTheme.bg : AriaTheme.textPrimary)
                    .frame(width: selected ? 28 : nil, height: selected ? 28 : nil)
                    .background(selected ? Circle().fill(AriaTheme.mint) : nil)
                    .shadow(color: selected ? AriaTheme.mint.opacity(0.7) : .clear, radius: 14)
                HStack(spacing: 2) {
                    ForEach(0..<max(min(count, 5), 0), id: \.self) { index in
                        Circle()
                            .fill(index == 0 ? tint : AriaTheme.textDim)
                            .opacity(index == 0 ? 0.95 : 0.6)
                            .frame(width: 3, height: 3)
                    }
                }
                .frame(height: 4)
            }
            .frame(maxWidth: .infinity)
            .aspectRatio(0.85, contentMode: .fit)
            .overlay(Rectangle().fill(AriaTheme.hairline).frame(height: 1), alignment: .top)
            .opacity(inMonth ? 1 : 0.18)
        }
        .buttonStyle(.plain)
    }
}

private struct SelectedDaySummary: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Text("화요일 · 오늘")
                    .font(AriaTheme.label())
                    .tracking(1.2)
                    .foregroundColor(AriaTheme.mint)
                Rectangle().fill(AriaTheme.hairline).frame(height: 1)
                Text("4개 기억됨")
                    .font(AriaTheme.mono(10))
                    .tracking(0.8)
                    .foregroundColor(AriaTheme.textDim)
            }
            Text("잔잔한 하루.\n한 번 옮긴 일정, 한 번 지킨 습관.")
                .font(AriaTheme.editorial(22))
                .foregroundColor(AriaTheme.textPrimary)
                .lineSpacing(7)
        }
    }
}

private struct MiniAgenda: View {
    private let items: [(String, String, Bool)] = [
        ("10:30", "엄마와 통화", false),
        ("14:00", "집중 시간 · 디자인", false),
        ("15:02", "치과 일정 이동 → 금요일", true),
        ("19:46", "저녁 브리핑", false)
    ]

    var body: some View {
        VStack(spacing: 0) {
            ForEach(Array(items.enumerated()), id: \.offset) { index, item in
                HStack(spacing: 16) {
                    Text(item.0).font(AriaTheme.mono(11)).foregroundColor(AriaTheme.textDim).frame(width: 44, alignment: .leading)
                    Circle().fill(item.2 ? AriaTheme.rose : AriaTheme.mint).frame(width: 6, height: 6)
                    Text(item.1).font(.system(size: 14)).foregroundColor(AriaTheme.textPrimary)
                    Spacer()
                    Image(systemName: "chevron.right").font(.system(size: 12)).foregroundColor(AriaTheme.textDim)
                }
                .padding(.vertical, 14)
                .overlay(index < items.count - 1 ? Rectangle().fill(AriaTheme.hairline).frame(height: 1) : nil, alignment: .bottom)
            }
        }
    }
}

struct EmptyState: View {
    let icon: String
    let title: String
    let subtitle: String

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: icon).font(.system(size: 36, weight: .light)).foregroundColor(AriaTheme.textDim)
            Text(title).font(AriaTheme.heading()).foregroundColor(AriaTheme.textSecondary)
            Text(subtitle).font(AriaTheme.caption()).foregroundColor(AriaTheme.textDim)
        }
        .frame(maxWidth: .infinity)
        .multilineTextAlignment(.center)
    }
}

struct LoadingRow: View {
    var body: some View {
        HStack(spacing: 10) {
            ProgressView().tint(AriaTheme.mint)
            Text("불러오는 중이에요...").font(AriaTheme.body()).foregroundColor(AriaTheme.textSecondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, 24)
    }
}

struct ErrorRow: View {
    let message: String

    var body: some View {
        Text(message).font(AriaTheme.body()).foregroundColor(AriaTheme.urgent.opacity(0.8)).padding(.top, 24)
    }
}
