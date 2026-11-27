import SwiftUI
import Combine

struct DayView: View {
    var isActive = true
    @StateObject private var vm = DayViewModel(includeLifelog: true)
    @State private var scrollProxy: ScrollViewProxy?
    @State private var didScrollToToday = false
    @Environment(\.scenePhase) private var scenePhase
    private let refreshTimer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    private var stops: [LineStop] {
        switch vm.dayState {
        case .success(let events, let summary):
            return DayDataTools.stops(events: events, summary: summary, selectedDate: vm.selectedDate)
        case .loading, .idle, .error:
            return []
        }
    }

    private var isToday: Bool { ScheduleClock.calendar.isDateInToday(vm.selectedDate) }

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollViewReader { proxy in
                ScrollView(showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 0) {
                        Color.clear.frame(height: 1).id("timeline-top")
                        if case .loading = vm.dayState {
                            LoadingRow()
                        } else if case .error(let message) = vm.dayState {
                            ErrorRow(message: message)
                        } else if case .success = vm.dayState {
                            if stops.isEmpty {
                                EmptyState(
                                    icon: "waveform.path.ecg",
                                    title: "기록된 흐름이 없어요",
                                    subtitle: "이 날짜에 저장된 일정, 알림, 할 일, 생활 기록이 없어요."
                                )
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 80)
                            } else {
                                ForEach(DayDataTools.rows(stops: stops, selectedDate: vm.selectedDate)) { row in
                                    TimelineTimeRow(row: row)
                                        .id(row.id)
                                }
                                let untimed = stops.filter { $0.minute == nil }
                                if !untimed.isEmpty {
                                    Text("종일 · 시간 미정")
                                        .font(.subheadline.weight(.semibold))
                                        .foregroundStyle(AriaTheme.textSecondary)
                                        .padding(.top, 20)
                                        .padding(.bottom, 12)
                                    VStack(spacing: 12) {
                                        ForEach(untimed) { stop in TimelineEntryCard(stop: stop) }
                                    }
                                }
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 24)
                    .padding(.top, 12)
                    .padding(.bottom, 28)
                }
                .accessibilityIdentifier("timeline-scroll")
                .onAppear { scrollProxy = proxy; scrollToNowIfNeeded() }
            }
        }
        .safeAreaInset(edge: .top, spacing: 0) {
            DayHeader(
                date: vm.selectedDate,
                count: stops.count,
                isToday: isToday,
                onPrev: { changeDay(by: -1) },
                onNext: { changeDay(by: 1) },
                onToday: {
                    didScrollToToday = false
                    vm.loadDay(Date())
                }
            )
        }
        .onAppear { vm.loadDay(vm.selectedDate) }
        .onChange(of: stops.map(\.id)) { _, _ in scrollToNowIfNeeded() }
        .onChange(of: vm.selectedDate) { _, _ in
            didScrollToToday = false
            scrollProxy?.scrollTo("timeline-top", anchor: .top)
        }
        .onChange(of: isActive) { _, active in if active { vm.loadDay(vm.selectedDate) } }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            vm.loadDay(vm.selectedDate, showLoading: false)
        }
        .onReceive(refreshTimer) { _ in
            guard scenePhase == .active, isActive else { return }
            vm.loadDay(vm.selectedDate, showLoading: false)
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && isActive { vm.loadDay(vm.selectedDate) }
        }
    }

    private func changeDay(by days: Int) {
        let date = ScheduleClock.calendar.date(byAdding: .day, value: days, to: vm.selectedDate) ?? vm.selectedDate
        vm.loadDay(date)
    }

    private func scrollToNowIfNeeded() {
        guard isToday, !stops.isEmpty, !didScrollToToday, let proxy = scrollProxy else { return }
        didScrollToToday = true
        DispatchQueue.main.async { proxy.scrollTo("now-anchor", anchor: .center) }
    }
}

// MARK: - Header

private struct DayHeader: View {
    let date: Date
    let count: Int
    let isToday: Bool
    let onPrev: () -> Void
    let onNext: () -> Void
    let onToday: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            AriaWordmark().padding(.bottom, 18)
            HStack {
                Text("타임라인")
                    .font(AriaTheme.label())
                    .tracking(1.5)
                    .foregroundColor(AriaTheme.gold)
                Spacer()
                // 날짜 이동 컨트롤
                HStack(spacing: 0) {
                    Button(action: onPrev) {
                        Image(systemName: "chevron.left")
                            .font(.system(size: 13, weight: .medium))
                            .foregroundColor(AriaTheme.textSecondary)
                            .frame(width: 36, height: 44)
                    }
                    .accessibilityLabel("이전 날짜")
                    if !isToday {
                        Button(action: onToday) {
                            Text("오늘")
                                .font(AriaTheme.label())
                                .tracking(0.8)
                                .foregroundColor(AriaTheme.mint)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .background(AriaTheme.mint.opacity(0.12), in: Capsule())
                        }
                    }
                    Button(action: onNext) {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 13, weight: .medium))
                            .foregroundColor(AriaTheme.textSecondary)
                            .frame(width: 36, height: 44)
                    }
                    .accessibilityLabel("다음 날짜")
                }
                .buttonStyle(.plain)
            }

            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(DayDataTools.dateTitle(date))
                    .font(AriaTheme.editorial(32))
                    .accessibilityIdentifier("timeline-date")
                    .foregroundColor(AriaTheme.textPrimary)
                Text("· \(DayDataTools.weekday(date))")
                    .font(.system(size: 16))
                    .foregroundColor(AriaTheme.textDim)
                if isToday {
                    Text("TODAY")
                        .font(AriaTheme.mono(9))
                        .tracking(1.2)
                        .foregroundColor(AriaTheme.mint)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(AriaTheme.mint.opacity(0.12), in: Capsule())
                }
            }
            .padding(.top, 6)

            HStack(spacing: 18) {
                Legend(label: "일정", color: AriaTheme.gold)
                Legend(label: "알림", color: AriaTheme.mint)
                Legend(label: "할 일", color: AriaTheme.sage)
                Legend(label: "생활", color: AriaTheme.purple)
                Spacer()
                if count > 0 {
                    Text("\(count)개")
                        .font(AriaTheme.label())
                        .tracking(1.2)
                        .foregroundColor(AriaTheme.textDim)
                }
            }
            .padding(.top, 14)
        }
        .padding(.horizontal, AriaTheme.pageInset)
        .padding(.top, 20)
        .padding(.bottom, 18)
        .overlay(alignment: .bottom) { Rectangle().fill(AriaTheme.hairline).frame(height: 1) }
        .background(AriaTheme.bg)
    }
}

private struct Legend: View {
    let label: String
    let color: Color

    var body: some View {
        HStack(spacing: 6) {
            Capsule().fill(color).frame(width: 14, height: 3)
            Text(label).font(AriaTheme.label()).foregroundColor(AriaTheme.textDim)
        }
    }
}

// MARK: - Timeline rows

private struct TimelineTimeRow: View {
    let row: TimelineRow
    @ScaledMetric(relativeTo: .caption) private var timeColumnWidth = 48
    private var color: Color { row.isNow ? AriaTheme.mint : (row.entries.first?.color ?? AriaTheme.textSecondary) }

    var body: some View {
        HStack(alignment: .top, spacing: 24) {
            Text(row.time)
                .font(.caption.monospacedDigit())
                .foregroundStyle(row.isNow ? AriaTheme.mint : AriaTheme.textSecondary)
                .frame(width: timeColumnWidth, alignment: .trailing)
                .padding(.top, 14)
                .accessibilityIdentifier("timeline-time-" + row.id)
            if row.isNow {
                HStack(spacing: 10) {
                    Rectangle().fill(AriaTheme.mint.opacity(0.35)).frame(height: 1)
                    Text("현재 시각")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(AriaTheme.mint)
                        .fixedSize()
                }
                .frame(minHeight: 44)
            } else {
                VStack(spacing: 10) {
                    ForEach(row.entries) { stop in TimelineEntryCard(stop: stop) }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.bottom, 18)
        .background(alignment: .leading) {
            Rectangle()
                .fill(AriaTheme.hairline)
                .frame(width: 1)
                .offset(x: timeColumnWidth + 12)
        }
        .overlay(alignment: .topLeading) {
            Circle()
                .fill(color)
                .frame(width: 8, height: 8)
                .offset(x: timeColumnWidth + 8, y: 18)
                .accessibilityHidden(true)
        }
    }
}

private struct TimelineEntryCard: View {
    let stop: LineStop

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(stop.kind.label)
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(stop.color)
                Spacer(minLength: 8)
                if stop.minute == nil {
                    Text(stop.time).font(.caption).foregroundStyle(AriaTheme.textSecondary)
                }
            }
            Text(stop.title)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(AriaTheme.textPrimary)
                .fixedSize(horizontal: false, vertical: true)
            if !stop.meta.isEmpty && stop.meta != stop.kind.label {
                Text(stop.meta)
                    .font(.caption)
                    .foregroundStyle(AriaTheme.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .ariaSurface(radius: 12)
        .overlay(alignment: .leading) {
            Capsule().fill(stop.color.opacity(0.65)).frame(width: 2).padding(.vertical, 14)
        }
        .accessibilityIdentifier("timeline-card-" + stop.id)
    }
}

// MARK: - Data model

struct LineStop: Identifiable {
    enum Kind {
        case event, alarm, task, life

        var label: String {
            switch self {
            case .event: return "일정"
            case .alarm: return "알림"
            case .task: return "할 일"
            case .life: return "생활 기록"
            }
        }

        var color: Color {
            switch self {
            case .event: return AriaTheme.gold
            case .alarm: return AriaTheme.mint
            case .task: return AriaTheme.sage
            case .life: return AriaTheme.purple
            }
        }
    }

    let id: String
    let time: String
    let minute: Int?
    let title: String
    let meta: String
    let kind: Kind
    var color: Color { kind.color }
}

struct TimelineRow: Identifiable {
    let id: String
    let time: String
    let minute: Int
    let entries: [LineStop]
    var isNow = false
}

// MARK: - Data tools

enum DayDataTools {
    static func stops(events: [[String: Any]], summary: [String: Any]?, selectedDate: Date) -> [LineStop] {
        var result: [LineStop] = []
        for (index, event) in events.enumerated() {
            let allDay = (event["is_all_day"] as? Int == 1) || (event["is_all_day"] as? Bool == true)
            let time = allDay ? nil : shortTime(event["start_at"] as? String)
            result.append(LineStop(
                id: identity("event", row: event, index: index),
                time: allDay ? "종일" : (time ?? "시간 미정"),
                minute: minute(time), title: title(event) ?? "일정",
                meta: event["location"] as? String ?? "", kind: .event
            ))
        }
        for (index, entry) in list(summary?["lifelog_entries"]).enumerated() {
            guard let recordedAt = entry["recorded_at"] as? String,
                  let recordedDate = ScheduleClock.parse(recordedAt),
                  ScheduleClock.calendar.isDate(recordedDate, inSameDayAs: selectedDate),
                  let title = entry["title"] as? String else { continue }
            let time = entry["has_exact_time"] as? Bool == false ? nil : shortTime(recordedAt)
            let duration = entry["duration_minutes"] as? Int
            let meta = duration.map { "수면 " + ($0 == 0 ? "0분" : PersonalStatusViewModel.durationText($0)) } ?? "생활 기록"
            result.append(LineStop(
                id: identity("life", row: entry, index: index), time: time ?? "시각 미기록", minute: minute(time),
                title: title, meta: meta, kind: .life
            ))
        }
        if ScheduleClock.calendar.isDateInToday(selectedDate) {
            for (index, alarm) in ScheduleDisplayData.alarms(summary).enumerated() {
                let time = shortTime(alarm["trigger_at"] as? String)
                result.append(LineStop(
                    id: identity("alarm", row: alarm, index: index), time: time ?? "시간 미정", minute: minute(time),
                    title: title(alarm) ?? "알림", meta: "대기 중", kind: .alarm
                ))
            }
            for (index, task) in list(summary?["tasks"]).enumerated() {
                let dueAt = task["due_at"] as? String
                let dueToday = dueAt.flatMap { ScheduleClock.parse($0) }.map {
                    ScheduleClock.calendar.isDate($0, inSameDayAs: selectedDate)
                } ?? false
                let time = dueToday ? shortTime(dueAt) : nil
                result.append(LineStop(
                    id: identity("task", row: task, index: index), time: time ?? "시간 미정", minute: minute(time),
                    title: title(task) ?? "미완료 항목", meta: dueToday ? "마감" : "미완료 할 일", kind: .task
                ))
            }
        }
        return result.enumerated().sorted {
            let left = $0.element.minute ?? 1440
            let right = $1.element.minute ?? 1440
            return left == right ? $0.offset < $1.offset : left < right
        }.map(\.element)
    }

    static func rows(stops: [LineStop], selectedDate: Date, now: Date = Date()) -> [TimelineRow] {
        let groups = Dictionary(grouping: stops.filter { $0.minute != nil }, by: { $0.minute! })
        var rows = groups.map { minute, entries in
            TimelineRow(id: "time:\(minute)", time: String(format: "%02d:%02d", minute / 60, minute % 60), minute: minute, entries: entries)
        }
        if ScheduleClock.calendar.isDate(selectedDate, inSameDayAs: now) {
            let parts = ScheduleClock.calendar.dateComponents([.hour, .minute], from: now)
            let minute = (parts.hour ?? 0) * 60 + (parts.minute ?? 0)
            rows.append(TimelineRow(id: "now-anchor", time: String(format: "%02d:%02d", minute / 60, minute % 60), minute: minute, entries: [], isNow: true))
        }
        return rows.sorted { $0.minute == $1.minute ? $0.isNow && !$1.isNow : $0.minute < $1.minute }
    }

    static func minute(_ time: String?) -> Int? {
        guard let time else { return nil }
        let parts = time.split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2, (0..<24).contains(parts[0]), (0..<60).contains(parts[1]) else { return nil }
        return parts[0] * 60 + parts[1]
    }

    static func dateTitle(_ date: Date) -> String {
        let f = DateFormatter(); f.timeZone = ScheduleClock.timeZone; f.locale = Locale(identifier: "ko_KR"); f.dateFormat = "M월 d일"
        return f.string(from: date)
    }

    static func weekday(_ date: Date) -> String {
        let f = DateFormatter(); f.timeZone = ScheduleClock.timeZone; f.locale = Locale(identifier: "ko_KR"); f.dateFormat = "E"
        return f.string(from: date)
    }

    static func shortTime(_ iso: String?) -> String? {
        guard let date = iso.flatMap({ ScheduleClock.parse($0) }) else { return nil }
        let parts = ScheduleClock.calendar.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", parts.hour ?? 0, parts.minute ?? 0)
    }

    static func identity(_ kind: String, row: [String: Any], index: Int) -> String {
        kind + ":" + ((row["id"] as? String) ?? "\(index):\(title(row) ?? "")")
    }

    static func title(_ item: [String: Any]) -> String? {
        for key in ["title", "label", "name", "text"] {
            if let value = item[key] as? String, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return value }
        }
        return nil
    }

    static func list(_ value: Any?) -> [[String: Any]] { value as? [[String: Any]] ?? [] }
}
