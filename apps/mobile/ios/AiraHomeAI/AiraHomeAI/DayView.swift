import SwiftUI

private enum DayMode: String, CaseIterable {
    case timeline = "타임라인"
    case calendar = "달력"
}

struct DayView: View {
    @StateObject private var vm = DayViewModel()
    @State private var mode: DayMode = .timeline
    @State private var displayMonth: (year: Int, month: Int) = {
        let c = Calendar.current
        let now = Date()
        return (c.component(.year, from: now), c.component(.month, from: now))
    }()

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                // Header
                Text("오늘")
                    .font(.title2.bold())
                Text("지금 ARIA가 모아 둔 하루를 타임라인과 달력으로 조용히 보여드릴게요.")
                    .font(.subheadline)
                    .foregroundColor(.secondary)
                    .padding(.top, 6)

                // Mode toggle
                Picker("모드", selection: $mode) {
                    ForEach(DayMode.allCases, id: \.self) { Text($0.rawValue) }
                }
                .pickerStyle(.segmented)
                .padding(.top, 18)

                // Calendar mode
                if mode == .calendar {
                    MonthNavigator(
                        year: displayMonth.year,
                        month: displayMonth.month,
                        onPrev: {
                            var (y, m) = displayMonth
                            m -= 1; if m < 1 { m = 12; y -= 1 }
                            displayMonth = (y, m)
                            vm.loadMonth(y, m)
                        },
                        onNext: {
                            var (y, m) = displayMonth
                            m += 1; if m > 12 { m = 1; y += 1 }
                            displayMonth = (y, m)
                            vm.loadMonth(y, m)
                        }
                    )
                    .padding(.top, 16)

                    CalendarGrid(
                        year: displayMonth.year,
                        month: displayMonth.month,
                        countsByDay: vm.monthEventCounts,
                        selectedDate: vm.selectedDate,
                        onSelect: { date in
                            vm.selectDate(date)
                            mode = .timeline
                        }
                    )
                    .padding(.top, 12)
                }

                // Selected date
                Text(vm.selectedDate, format: .dateTime.year().month(.wide).day().weekday())
                    .font(.headline)
                    .foregroundColor(.primary.opacity(0.88))
                    .padding(.top, 20)

                // Timeline content
                DayContent(state: vm.dayState)
            }
            .padding(16)
        }
        .onAppear {
            vm.loadDay(vm.selectedDate)
            vm.loadMonth(displayMonth.year, displayMonth.month)
        }
    }
}

// MARK: - Subviews

private struct MonthNavigator: View {
    let year: Int
    let month: Int
    let onPrev: () -> Void
    let onNext: () -> Void

    var body: some View {
        RoundedRectangle(cornerRadius: 16)
            .fill(Color(.secondarySystemBackground).opacity(0.5))
            .frame(height: 48)
            .overlay(
                HStack {
                    Button(action: onPrev) { Image(systemName: "chevron.left") }
                        .frame(width: 44)
                    Spacer()
                    Text("\(year)년 \(month)월")
                        .font(.headline)
                    Spacer()
                    Button(action: onNext) { Image(systemName: "chevron.right") }
                        .frame(width: 44)
                }
                .padding(.horizontal, 4)
            )
    }
}

private struct CalendarGrid: View {
    let year: Int
    let month: Int
    let countsByDay: [String: Int]
    let selectedDate: Date
    let onSelect: (Date) -> Void

    private let dayLabels = ["일", "월", "화", "수", "목", "금", "토"]

    var body: some View {
        let cal = Calendar.current
        let firstDay = DateComponents(calendar: cal, year: year, month: month, day: 1).date!
        let firstWeekday = cal.component(.weekday, from: firstDay) - 1
        let daysInMonth = cal.range(of: .day, in: .month, for: firstDay)!.count

        RoundedRectangle(cornerRadius: 20)
            .fill(Color(.secondarySystemBackground))
            .overlay(
                VStack(spacing: 4) {
                    HStack {
                        ForEach(dayLabels, id: \.self) { label in
                            Text(label)
                                .font(.caption2)
                                .frame(maxWidth: .infinity)
                        }
                    }
                    .padding(.top, 8)

                    let cells = (firstWeekday + daysInMonth + 6) / 7 * 7
                    ForEach(0..<(cells / 7), id: \.self) { row in
                        HStack(spacing: 2) {
                            ForEach(0..<7) { col in
                                let dayNum = row * 7 + col - firstWeekday + 1
                                let inMonth = (1...daysInMonth).contains(dayNum)
                                let date = inMonth ? cal.date(byAdding: .day, value: dayNum - 1, to: firstDay) : nil
                                let count = date.flatMap { d -> Int? in
                                    let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"
                                    return countsByDay[f.string(from: d)]
                                } ?? 0
                                let isSelected = date.map { cal.isDate($0, inSameDayAs: selectedDate) } ?? false

                                DayCell(
                                    day: inMonth ? dayNum : nil,
                                    count: count,
                                    isSelected: isSelected,
                                    onTap: { if let d = date { onSelect(d) } }
                                )
                            }
                        }
                    }
                    .padding(.bottom, 8)

                    Text("점이 많을수록 일정 밀도가 높은 날이에요.")
                        .font(.caption2)
                        .foregroundColor(.secondary)
                        .padding(.bottom, 10)
                }
                .padding(.horizontal, 8)
            )
    }
}

private struct DayCell: View {
    let day: Int?
    let count: Int
    let isSelected: Bool
    let onTap: () -> Void

    var body: some View {
        Button(action: { if day != nil { onTap() } }) {
            VStack(spacing: 2) {
                Text(day.map { "\($0)" } ?? "")
                    .font(.caption2)
                    .foregroundColor(isSelected ? .accentColor : .primary)
                Text(count > 0 ? String(repeating: "●", count: min(3, count)) : " ")
                    .font(.system(size: 6))
                    .foregroundColor(.accentColor)
            }
            .frame(maxWidth: .infinity)
            .aspectRatio(1, contentMode: .fit)
            .background(isSelected ? Color.accentColor.opacity(0.18) : Color.clear)
            .cornerRadius(6)
        }
        .buttonStyle(.plain)
        .disabled(day == nil)
    }
}

private struct DayContent: View {
    let state: DayViewModel.DayState

    var body: some View {
        switch state {
        case .idle, .loading:
            HStack(spacing: 12) {
                ProgressView().scaleEffect(0.8)
                Text("일정을 불러오는 중이에요...").font(.subheadline).foregroundColor(.secondary)
            }
            .padding(.top, 14)

        case .error(let msg):
            RoundedRectangle(cornerRadius: 16)
                .fill(Color.red.opacity(0.12))
                .overlay(
                    Text(msg).font(.subheadline).foregroundColor(.red).padding(16)
                )
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)

        case .success(let events, _):
            if events.isEmpty {
                EmptyTimelineCard().padding(.top, 16)
            } else {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(events.enumerated()), id: \.offset) { idx, ev in
                        TimelineRow(event: ev, isLast: idx == events.count - 1)
                    }
                }
                .padding(.top, 14)
            }
        }
    }
}

private struct TimelineRow: View {
    let event: [String: Any]
    let isLast: Bool

    var title:     String { event["title"] as? String ?? "" }
    var timeLabel: String { (event["start_at"] as? String).map { String($0.dropFirst(11).prefix(5)) } ?? "" }
    var startAt:   String { (event["start_at"] as? String).map { String($0.prefix(16)) } ?? "" }
    var endAt:     String { (event["end_at"] as? String).map { String($0.prefix(16)) } ?? "" }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Text(timeLabel)
                .font(.caption)
                .foregroundColor(.secondary)
                .frame(width: 40, alignment: .trailing)

            VStack(spacing: 0) {
                Circle()
                    .fill(Color.accentColor)
                    .frame(width: 10, height: 10)
                if !isLast {
                    Rectangle()
                        .fill(Color.secondary.opacity(0.3))
                        .frame(width: 2, height: 44)
                }
            }

            RoundedRectangle(cornerRadius: 16)
                .fill(Color(.secondarySystemBackground))
                .overlay(
                    VStack(alignment: .leading, spacing: 4) {
                        Text(title).font(.body)
                        Text("\(startAt) ~ \(endAt)")
                            .font(.caption)
                            .foregroundColor(.secondary)
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                )
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

private struct EmptyTimelineCard: View {
    var body: some View {
        RoundedRectangle(cornerRadius: 20)
            .fill(Color(.secondarySystemBackground).opacity(0.4))
            .overlay(
                VStack(spacing: 12) {
                    Image(systemName: "calendar.badge.checkmark")
                        .font(.system(size: 40))
                        .foregroundColor(.accentColor.opacity(0.85))
                    Text("오늘은 비어 있어요.").font(.headline)
                    Text("일정이 생기면 여기에 타임라인으로 보여드릴게요.")
                        .font(.caption)
                        .foregroundColor(.secondary)
                        .multilineTextAlignment(.center)
                }
                .padding(28)
            )
            .fixedSize(horizontal: false, vertical: true)
    }
}
