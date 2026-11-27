import SwiftUI
import Combine

struct ScheduleView: View {
    @ObservedObject var ariaVm: AriaViewModel
    var isActive = true
    @StateObject private var vm = DayViewModel()
    @State private var displayMonth = ScheduleDateTools.startOfMonth(Date())
    @State private var showSubscriptions = false
    @State private var showQuickAdd = false
    @State private var editingEvent: ScheduleEvent?
    @Environment(\.scenePhase) private var scenePhase
    private let refreshTimer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            ZStack {
                AriaTheme.bg.ignoresSafeArea()
                ScrollView(showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 0) {
                        HStack {
                            AriaWordmark()
                            Spacer()
                            Button { showSubscriptions = true } label: {
                                Label("월정액", systemImage: "creditcard")
                            }
                            .buttonStyle(AriaPillButtonStyle())
                            .accessibilityIdentifier("open-monthly-subscriptions")
                        }
                        .padding(.horizontal, AriaTheme.pageInset)
                        .padding(.top, 6)
                        ScheduleHeader(
                            displayMonth: $displayMonth,
                            onToday: {
                                let today = Date()
                                displayMonth = ScheduleDateTools.startOfMonth(today)
                                vm.selectDate(today)
                                vm.loadMonth(ScheduleDateTools.year(today), ScheduleDateTools.month(today))
                            }
                        )
                            .padding(.horizontal, AriaTheme.pageInset)
                            .padding(.top, 10)
                        MonthFlowCalendar(
                            displayMonth: displayMonth,
                            selectedDate: vm.selectedDate,
                            counts: vm.monthEventCounts,
                            onSelect: { date in vm.selectDate(date) }
                        )
                        .padding(.horizontal, AriaTheme.pageInset)
                        .padding(.top, 18)
                        SelectedDaySummary(date: vm.selectedDate, state: vm.dayState)
                            .padding(.horizontal, AriaTheme.pageInset)
                            .padding(.top, 28)
                        MiniAgenda(state: vm.dayState, selectedDate: vm.selectedDate,
                                   onCompleteTask: { task in
                                       ariaVm.completeTask(task)
                                       DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { vm.loadDay(vm.selectedDate) }
                                   },
                                   onDeleteTask: { task in
                                       ariaVm.deleteTask(task)
                                       DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { vm.loadDay(vm.selectedDate) }
                                   },
                                   onEditEvent: { event in editingEvent = event })
                            .padding(.horizontal, AriaTheme.pageInset)
                            .padding(.top, 18)
                        Spacer().frame(height: 88)
                    }
                }
            }

            // 일정 추가 FAB
            Button(action: { withAnimation(.spring(response: 0.32, dampingFraction: 0.78)) { showQuickAdd = true } }) {
                HStack(spacing: 7) {
                    Image(systemName: "plus")
                        .font(.system(size: 14, weight: .bold))
                    Text("일정 추가")
                        .font(.system(size: 13, weight: .semibold))
                }
                .foregroundColor(.black)
                .padding(.horizontal, 18)
                .padding(.vertical, 11)
                .background(Capsule().fill(AriaTheme.mint))
                .overlay(Capsule().strokeBorder(AriaTheme.mint.opacity(0.25), lineWidth: 1))
            }
            .buttonStyle(.plain)
            .padding(.trailing, 20)
            .padding(.bottom, 18)
            .opacity(showQuickAdd ? 0 : 1)
        }
        .sheet(isPresented: $showSubscriptions) {
            MonthlySubscriptionsView(connectionScope: AppSettings.shared.connectionScope)
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showQuickAdd) {
            EventEditorView(selectedDate: vm.selectedDate, onSaved: refreshAfterEdit)
            .presentationDetents([.large])
            .presentationDragIndicator(.visible)
            .presentationCornerRadius(24)
        }
        .sheet(item: $editingEvent) { event in
            EventEditorView(event: event, selectedDate: vm.selectedDate, onSaved: refreshAfterEdit)
        }
        .onAppear {
            vm.loadMonth(ScheduleDateTools.year(displayMonth), ScheduleDateTools.month(displayMonth))
            vm.loadDay(vm.selectedDate)
        }
        .onChange(of: isActive) { _, active in
            if active {
                vm.loadMonth(ScheduleDateTools.year(displayMonth), ScheduleDateTools.month(displayMonth))
                vm.loadDay(vm.selectedDate)
            }
        }
        .onReceive(refreshTimer) { _ in
            guard scenePhase == .active, isActive else { return }
            vm.loadDay(vm.selectedDate, showLoading: false)
            vm.loadMonth(ScheduleDateTools.year(displayMonth), ScheduleDateTools.month(displayMonth))
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && isActive { refreshAfterEdit(vm.selectedDate) }
        }
        .onChange(of: displayMonth) { _, newMonth in
            vm.loadMonth(ScheduleDateTools.year(newMonth), ScheduleDateTools.month(newMonth))
        }
    }

    private func refreshAfterEdit(_ date: Date) {
        displayMonth = ScheduleDateTools.startOfMonth(date)
        vm.loadDay(date)
        vm.loadMonth(ScheduleDateTools.year(date), ScheduleDateTools.month(date))
        ariaVm.refreshTodayLine()
    }
}

private struct ScheduleHeader: View {
    @Binding var displayMonth: Date
    let onToday: () -> Void

    var body: some View {
        HStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 6) {
                Text("캘린더 · 월간")
                    .font(AriaTheme.label())
                    .tracking(1.5)
                    .foregroundColor(AriaTheme.gold)
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(ScheduleDateTools.monthTitle(displayMonth))
                        .accessibilityIdentifier("calendar-month")
                        .font(AriaTheme.editorial(38))
                        .foregroundColor(AriaTheme.textPrimary)
                    Text(ScheduleDateTools.yearTitle(displayMonth))
                        .font(AriaTheme.editorial(22))
                        .foregroundColor(AriaTheme.textDim)
                }
            }
            Spacer()
            HStack(spacing: 0) {
                Button("오늘", action: onToday)
                    .font(AriaTheme.caption())
                    .frame(minWidth: 44, minHeight: 44)
                Button(action: { displayMonth = ScheduleDateTools.addMonths(displayMonth, -1) }) {
                    Image(systemName: "chevron.left").frame(width: 36, height: 44)
                }
                .accessibilityLabel("이전 달")
                Button(action: { displayMonth = ScheduleDateTools.addMonths(displayMonth, 1) }) {
                    Image(systemName: "chevron.right").frame(width: 36, height: 44)
                }
                .accessibilityLabel("다음 달")
            }
            .font(.system(size: 16, weight: .medium))
            .foregroundColor(AriaTheme.textSecondary)
            .buttonStyle(.plain)
        }
    }
}

private struct MonthFlowCalendar: View {
    let displayMonth: Date
    let selectedDate: Date
    let counts: [String: Int]
    let onSelect: (Date) -> Void
    private let dayLabels = ["일", "월", "화", "수", "목", "금", "토"]

    private var cells: [CalendarCell] {
        ScheduleDateTools.cells(for: displayMonth)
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
                        count: counts[cell.key] ?? 0,
                        selected: ScheduleDateTools.isSameDay(cell.date, selectedDate),
                        tint: tint(for: counts[cell.key] ?? 0),
                        onTap: { if cell.inMonth { onSelect(cell.date) } }
                    )
                }
            }
        }
    }

    private func tint(for count: Int) -> Color {
        if count >= 4 { return AriaTheme.rose }
        if count >= 2 { return AriaTheme.gold }
        return AriaTheme.mint
    }
}

private struct CalendarCell: Identifiable {
    let id: String
    let key: String
    let day: Int
    let date: Date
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
                ZStack {
                    Circle()
                        .fill(selected ? AriaTheme.mint : Color.clear)

                    Text("\(day)")
                        .font(.system(size: 16, weight: selected ? .semibold : .regular, design: .rounded))
                        .monospacedDigit()
                        .foregroundColor(selected ? AriaTheme.bg : AriaTheme.textPrimary)
                }
                .frame(width: 32, height: 32)  // 항상 고정 크기 — 선택 여부와 무관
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
            .frame(minHeight: 52)
            .overlay(Rectangle().fill(AriaTheme.hairline).frame(height: 1), alignment: .top)
            .opacity(inMonth ? 1 : 0.18)
        }
        .buttonStyle(.plain)
        .disabled(!inMonth)
    }
}

private struct SelectedDaySummary: View {
    let date: Date
    let state: DayViewModel.DayState

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                Text(ScheduleDateTools.dayCaption(date))
                    .font(AriaTheme.label())
                    .tracking(1.2)
                    .foregroundColor(AriaTheme.mint)
                Rectangle().fill(AriaTheme.hairline).frame(height: 1)
                Text(rightLabel)
                    .font(AriaTheme.mono(10))
                    .tracking(0.8)
                    .foregroundColor(AriaTheme.textDim)
            }
            Text(headline)
                .font(AriaTheme.editorial(22))
                .foregroundColor(AriaTheme.textPrimary)
                .lineSpacing(7)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var rightLabel: String {
        switch state {
        case .loading:
            return "불러오는 중"
        case .success(let events, let summary):
            let tasks = ScheduleDateTools.list(summary?["tasks"])
            let alarms = ScheduleDisplayData.alarms(summary)
            return "\(events.count + tasks.count + alarms.count)개 연결됨"
        case .error:
            return "연결 확인"
        case .idle:
            return "대기"
        }
    }

    private var headline: String {
        switch state {
        case .loading:
            return "오늘 흐름을\n불러오고 있어."
        case .success(let events, let summary):
            let tasks = ScheduleDateTools.list(summary?["tasks"])
            if events.isEmpty && tasks.isEmpty {
                return "비어 있는 하루.\n필요한 것만 조용히 챙기면 돼."
            }
            if let first = events.first, let title = ScheduleDateTools.title(first) {
                return "\(ScheduleDateTools.shortTime(first["start_at"] as? String) ?? "오늘") \(title)\n그리고 \(max(events.count + tasks.count - 1, 0))개가 더 있어."
            }
            return "일정 \(events.count)개,\n할 일 \(tasks.count)개가 이어져 있어."
        case .error(let message):
            return "서버 연결을 확인해줘.\n\(message)"
        case .idle:
            return "날짜를 고르면\nARIA가 흐름을 펼쳐줄게."
        }
    }
}

private struct MiniAgenda: View {
    let state: DayViewModel.DayState
    let selectedDate: Date
    var onCompleteTask: (([String: Any]) -> Void)? = nil
    var onDeleteTask: (([String: Any]) -> Void)? = nil
    var onEditEvent: ((ScheduleEvent) -> Void)? = nil

    var body: some View {
        VStack(spacing: 0) {
            switch state {
            case .loading:
                LoadingRow()
            case .error(let message):
                ErrorRow(message: message)
            case .success(let events, let summary):
                let rows = agendaRows(events: events, summary: summary)
                if rows.isEmpty {
                    EmptyState(icon: "moon", title: "기록된 일정이 없어요", subtitle: "이 날은 아직 조용해요.")
                        .padding(.top, 24)
                } else {
                    // 색상 범례
                    AgendaLegend(rows: rows)
                        .padding(.bottom, 14)

                    ForEach(Array(rows.enumerated()), id: \.element.id) { index, item in
                        if item.kind == .event, let event = ScheduleEvent(dictionary: item.source) {
                            Button { onEditEvent?(event) } label: {
                                AgendaRow(item: item, showDivider: index < rows.count - 1)
                            }
                            .buttonStyle(.plain)
                            .accessibilityIdentifier("event-\(event.id)")
                        } else {
                            AgendaRow(
                                item: item,
                                showDivider: index < rows.count - 1,
                                onComplete: item.kind == .task ? { onCompleteTask?(item.source) } : nil,
                                onDelete: item.kind == .task ? { onDeleteTask?(item.source) } : nil
                            )
                        }
                    }
                }
            case .idle:
                EmptyState(icon: "calendar", title: "날짜를 선택해줘", subtitle: "월간 흐름에서 하루를 눌러보세요.")
                    .padding(.top, 24)
            }
        }
    }

    private func agendaRows(events: [[String: Any]], summary: [String: Any]?) -> [AgendaItem] {
        var rows = events.map {
            AgendaItem(
                time: ScheduleDateTools.shortTime($0["start_at"] as? String) ?? "종일",
                title: ScheduleDateTools.title($0) ?? "일정",
                tint: AriaTheme.gold,
                kind: .event,
                source: $0
            )
        }

        if ScheduleDateTools.isSameDay(selectedDate, Date()) {
            rows += ScheduleDateTools.list(summary?["tasks"])
                .filter { !((($0["title"] as? String) ?? "").hasPrefix("[캡처]")) }
                .prefix(5).map {
                    AgendaItem(
                        time: "할 일",
                        title: ScheduleDateTools.title($0) ?? "미완료 항목",
                        tint: AriaTheme.sage,
                        kind: .task,
                        source: $0
                    )
                }
            rows += ScheduleDisplayData.alarms(summary).prefix(3).map {
                AgendaItem(
                    time: ScheduleDateTools.shortTime($0["trigger_at"] as? String) ?? "알림",
                    title: ScheduleDateTools.title($0) ?? "알림",
                    tint: AriaTheme.mint,
                    kind: .alarm,
                    source: $0
                )
            }
        }

        return rows
    }
}

private struct AgendaLegend: View {
    let rows: [AgendaItem]

    private var hasEvents: Bool { rows.contains { $0.kind == .event } }
    private var hasTasks: Bool  { rows.contains { $0.kind == .task } }
    private var hasAlarms: Bool { rows.contains { $0.kind == .alarm } }

    var body: some View {
        HStack(spacing: 14) {
            if hasEvents  { LegendDot(color: AriaTheme.gold, label: "일정") }
            if hasTasks   { LegendDot(color: AriaTheme.sage, label: "할 일") }
            if hasAlarms  { LegendDot(color: AriaTheme.mint, label: "알림") }
            Spacer()
        }
    }
}

private struct LegendDot: View {
    let color: Color
    let label: String
    var body: some View {
        HStack(spacing: 5) {
            Circle().fill(color).frame(width: 6, height: 6)
            Text(label).font(AriaTheme.label()).foregroundColor(AriaTheme.textDim)
        }
    }
}

private struct AgendaRow: View {
    let item: AgendaItem
    let showDivider: Bool
    var onComplete: (() -> Void)? = nil
    var onDelete: (() -> Void)? = nil

    @State private var completing = false

    var body: some View {
        HStack(spacing: 16) {
            Text(item.time)
                .font(AriaTheme.mono(12))
                .foregroundColor(AriaTheme.textSecondary)
                .frame(width: 48, alignment: .leading)
            RoundedRectangle(cornerRadius: 2).fill(item.tint).frame(width: 3, height: 28)
            VStack(alignment: .leading, spacing: 5) {
                Text(item.title)
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(completing ? AriaTheme.textDim : AriaTheme.textPrimary)
                    .strikethrough(completing).fixedSize(horizontal: false, vertical: true)
                if let location = item.source["location"] as? String, !location.isEmpty {
                    Text(location).font(.system(size: 12)).foregroundStyle(AriaTheme.textSecondary)
                }
            }
            Spacer()
            if item.kind == .task {
                Button(action: {
                    completing = true
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { onComplete?() }
                }) {
                    Image(systemName: completing ? "checkmark.circle.fill" : "circle")
                        .font(.system(size: 18))
                        .foregroundColor(completing ? AriaTheme.mint : AriaTheme.textDim)
                        .frame(width: 44, height: 44)
                }
                .accessibilityLabel("완료: " + item.title)
                .buttonStyle(.plain)
            } else if item.kind == .event {
                Image(systemName: "chevron.right")
                    .font(.system(size: 12))
                    .foregroundColor(AriaTheme.textDim)
            }
        }
        .padding(.vertical, 14)
        .overlay(showDivider ? Rectangle().fill(AriaTheme.hairline).frame(height: 1) : nil, alignment: .bottom)
        .swipeActions(edge: .trailing, allowsFullSwipe: true) {
            if item.kind == .task {
                Button(role: .destructive) { onDelete?() } label: {
                    Label("삭제", systemImage: "trash")
                }
                Button { onComplete?() } label: {
                    Label("완료", systemImage: "checkmark")
                }
                .tint(AriaTheme.mint)
            }
        }
    }
}

private enum AgendaKind { case event, task, alarm }

private struct AgendaItem: Identifiable {
    var id: String { "\(kind)-\(source["id"] as? String ?? title + time)" }
    let time: String
    let title: String
    let tint: Color
    let kind: AgendaKind
    let source: [String: Any]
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

enum ScheduleDisplayData {
    static func alarms(_ summary: [String: Any]?) -> [[String: Any]] {
        (summary?["alarms"] as? [[String: Any]] ?? []).filter {
            $0["alarm_type"] as? String != "goal_nudge"
        }
    }
}

private enum ScheduleDateTools {
    static let calendar = ScheduleClock.calendar

    static func startOfMonth(_ date: Date) -> Date {
        let comps = calendar.dateComponents([.year, .month], from: date)
        return calendar.date(from: comps) ?? date
    }

    static func addMonths(_ date: Date, _ value: Int) -> Date {
        calendar.date(byAdding: .month, value: value, to: date) ?? date
    }

    static func year(_ date: Date) -> Int {
        calendar.component(.year, from: date)
    }

    static func month(_ date: Date) -> Int {
        calendar.component(.month, from: date)
    }

    static func cells(for month: Date) -> [CalendarCell] {
        let first = startOfMonth(month)
        let weekday = calendar.component(.weekday, from: first) - 1
        let days = calendar.range(of: .day, in: .month, for: first)?.count ?? 30
        let total = Int(ceil(Double(weekday + days) / 7.0)) * 7

        return (0..<total).compactMap { offset in
            guard let date = calendar.date(byAdding: .day, value: offset - weekday, to: first) else { return nil }
            let inMonth = calendar.component(.month, from: date) == calendar.component(.month, from: first)
            let day = calendar.component(.day, from: date)
            let key = isoDate(date)
            return CalendarCell(id: key, key: key, day: day, date: date, inMonth: inMonth)
        }
    }

    static func isSameDay(_ lhs: Date, _ rhs: Date) -> Bool {
        calendar.isDate(lhs, inSameDayAs: rhs)
    }

    static func monthTitle(_ date: Date) -> String {
        "\(month(date))월"
    }

    static func yearTitle(_ date: Date) -> String {
        "\(year(date))"
    }

    static func dayCaption(_ date: Date) -> String {
        let weekday = DateFormatter()
        weekday.timeZone = ScheduleClock.timeZone
        weekday.locale = Locale(identifier: "ko_KR")
        weekday.dateFormat = "EEEE"
        let today = calendar.isDateInToday(date) ? " · 오늘" : ""
        return "\(weekday.string(from: date))\(today)"
    }

    static func isoDate(_ date: Date) -> String {
        let f = DateFormatter(); f.timeZone = ScheduleClock.timeZone
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: date)
    }

    static func shortTime(_ iso: String?) -> String? {
        guard let iso, iso.count >= 16 else { return nil }
        let start = iso.index(iso.startIndex, offsetBy: 11)
        let end = iso.index(start, offsetBy: 5, limitedBy: iso.endIndex) ?? iso.endIndex
        return String(iso[start..<end])
    }

    static func title(_ item: [String: Any]) -> String? {
        for key in ["title", "label", "name", "text"] {
            if let value = item[key] as? String, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return value
            }
        }
        return nil
    }

    static func list(_ value: Any?) -> [[String: Any]] {
        value as? [[String: Any]] ?? []
    }
}
