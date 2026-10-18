import SwiftUI
import Combine

struct ScheduleView: View {
    @ObservedObject var ariaVm: AriaViewModel
    @StateObject private var vm = DayViewModel()
    @State private var displayMonth = ScheduleDateTools.startOfMonth(Date())
    @State private var showQuickAdd = false
    private let refreshTimer = Timer.publish(every: 8, on: .main, in: .common).autoconnect()

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            ZStack {
                AriaTheme.bg.ignoresSafeArea()
                ScrollView(showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 0) {
                        ScheduleHeader(
                            displayMonth: $displayMonth,
                            onToday: {
                                let today = Date()
                                displayMonth = ScheduleDateTools.startOfMonth(today)
                                vm.selectDate(today)
                                vm.loadMonth(ScheduleDateTools.year(today), ScheduleDateTools.month(today))
                            }
                        )
                            .padding(.horizontal, 28)
                            .padding(.top, 20)
                        MonthFlowCalendar(
                            displayMonth: displayMonth,
                            selectedDate: vm.selectedDate,
                            counts: vm.monthEventCounts,
                            onSelect: { date in vm.selectDate(date) }
                        )
                        .padding(.horizontal, 22)
                        .padding(.top, 18)
                        SelectedDaySummary(date: vm.selectedDate, state: vm.dayState)
                            .padding(.horizontal, 28)
                            .padding(.top, 28)
                        MiniAgenda(state: vm.dayState, selectedDate: vm.selectedDate,
                                   onCompleteTask: { task in
                                       ariaVm.completeTask(task)
                                       DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { vm.loadDay(vm.selectedDate) }
                                   },
                                   onDeleteTask: { task in
                                       ariaVm.deleteTask(task)
                                       DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { vm.loadDay(vm.selectedDate) }
                                   })
                            .padding(.horizontal, 28)
                            .padding(.top, 18)
                        Spacer().frame(height: 110)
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
                .shadow(color: AriaTheme.mint.opacity(0.45), radius: 12, y: 4)
            }
            .buttonStyle(.plain)
            .padding(.trailing, 20)
            .padding(.bottom, 96)
            .opacity(showQuickAdd ? 0 : 1)
        }
        .sheet(isPresented: $showQuickAdd) {
            QuickAddSheet(ariaVm: ariaVm, selectedDate: vm.selectedDate) {
                // 추가 후 해당 날짜 새로고침
                vm.loadDay(vm.selectedDate)
                vm.loadMonth(ScheduleDateTools.year(displayMonth), ScheduleDateTools.month(displayMonth))
            }
            .presentationDetents([.height(320)])
            .presentationDragIndicator(.visible)
            .presentationCornerRadius(24)
        }
        .onAppear {
            vm.loadMonth(ScheduleDateTools.year(displayMonth), ScheduleDateTools.month(displayMonth))
            vm.loadDay(vm.selectedDate)
        }
        .onReceive(refreshTimer) { _ in
            vm.loadDay(vm.selectedDate, showLoading: false)
            vm.loadMonth(ScheduleDateTools.year(displayMonth), ScheduleDateTools.month(displayMonth))
        }
        .onChange(of: displayMonth) { _, newMonth in
            vm.loadMonth(ScheduleDateTools.year(newMonth), ScheduleDateTools.month(newMonth))
        }
    }
}

// MARK: - Quick Add Sheet

private struct QuickAddSheet: View {
    @ObservedObject var ariaVm: AriaViewModel
    let selectedDate: Date
    let onDone: () -> Void

    @FocusState private var focused: Bool
    @State private var text = ""
    @State private var sent = false
    @Environment(\.dismiss) private var dismiss

    private var dateSuggestion: String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "ko_KR")
        f.dateFormat = "M월 d일"
        return Calendar.current.isDateInToday(selectedDate)
            ? "오늘"
            : f.string(from: selectedDate)
    }

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 20) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("일정 추가")
                        .font(AriaTheme.title())
                        .foregroundColor(AriaTheme.textPrimary)
                    Text("\(dateSuggestion) · 자연어로 말해주세요")
                        .font(AriaTheme.caption())
                        .foregroundColor(AriaTheme.textDim)
                }
                .padding(.top, 8)

                ZStack(alignment: .topLeading) {
                    if text.isEmpty {
                        Text("예: \(dateSuggestion) 오후 3시 치과")
                            .font(AriaTheme.body())
                            .foregroundColor(AriaTheme.textDim)
                            .padding(.top, 14)
                            .padding(.leading, 16)
                            .allowsHitTesting(false)
                    }
                    TextEditor(text: $text)
                        .font(AriaTheme.body())
                        .foregroundColor(AriaTheme.textPrimary)
                        .scrollContentBackground(.hidden)
                        .padding(12)
                        .frame(height: 90)
                        .focused($focused)
                }
                .background(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .fill(AriaTheme.surface)
                        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .strokeBorder(focused ? AriaTheme.mint.opacity(0.5) : AriaTheme.hairline, lineWidth: 1))
                )
                .animation(.easeInOut(duration: 0.2), value: focused)

                Button(action: send) {
                    HStack(spacing: 8) {
                        if ariaVm.isSending {
                            ProgressView().tint(.black).scaleEffect(0.8)
                        } else if sent {
                            Image(systemName: "checkmark")
                                .font(.system(size: 14, weight: .bold))
                        } else {
                            Image(systemName: "arrow.up")
                                .font(.system(size: 14, weight: .bold))
                        }
                        Text(ariaVm.isSending ? "처리 중..." : sent ? "추가됨" : "ARIA에게 보내기")
                            .font(.system(size: 15, weight: .semibold))
                    }
                    .foregroundColor(.black)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 14)
                    .background(Capsule().fill(
                        text.trimmingCharacters(in: .whitespaces).isEmpty
                            ? AriaTheme.mint.opacity(0.35)
                            : AriaTheme.mint
                    ))
                }
                .buttonStyle(.plain)
                .disabled(text.trimmingCharacters(in: .whitespaces).isEmpty || ariaVm.isSending)
            }
            .padding(.horizontal, 24)
        }
        .onAppear { focused = true }
    }

    private func send() {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { return }
        guard let item = ariaVm.addPendingCapture(trimmed) else { return }
        sent = true
        text = ""
        focused = false
        ariaVm.sendCapture(item) {
            Task { @MainActor in
                onDone()
                dismiss()
            }
        }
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
                    .foregroundColor(AriaTheme.mint)
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(ScheduleDateTools.monthTitle(displayMonth))
                        .font(AriaTheme.editorial(40))
                        .foregroundColor(AriaTheme.textPrimary)
                    Text(ScheduleDateTools.yearTitle(displayMonth))
                        .font(AriaTheme.editorial(34))
                        .foregroundColor(AriaTheme.textDim)
                }
            }
            Spacer()
            HStack(spacing: 10) {
                Button("오늘", action: onToday)
                    .font(AriaTheme.mono(10))
                Button(action: { displayMonth = ScheduleDateTools.addMonths(displayMonth, -1) }) {
                    Image(systemName: "chevron.left")
                }
                Button(action: { displayMonth = ScheduleDateTools.addMonths(displayMonth, 1) }) {
                    Image(systemName: "chevron.right")
                }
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
                        .shadow(color: selected ? AriaTheme.mint.opacity(0.6) : .clear, radius: 10)
                    Text("\(day)")
                        .font(AriaTheme.editorial(17, weight: selected ? .medium : .light))
                        .foregroundColor(selected ? AriaTheme.bg : AriaTheme.textPrimary)
                }
                .frame(width: 28, height: 28)  // 항상 고정 크기 — 선택 여부와 무관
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
            let alarms = ScheduleDateTools.list(summary?["alarms"])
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
                        AgendaRow(
                            item: item,
                            showDivider: index < rows.count - 1,
                            onComplete: item.kind == .task ? { onCompleteTask?(item.source) } : nil,
                            onDelete: item.kind == .task ? { onDeleteTask?(item.source) } : nil
                        )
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
                tint: AriaTheme.mint,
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
                        tint: AriaTheme.gold,
                        kind: .task,
                        source: $0
                    )
                }
            rows += ScheduleDateTools.list(summary?["alarms"]).prefix(3).map {
                AgendaItem(
                    time: ScheduleDateTools.shortTime($0["trigger_at"] as? String) ?? "알림",
                    title: ScheduleDateTools.title($0) ?? "알림",
                    tint: AriaTheme.rose,
                    kind: .alarm,
                    source: $0
                )
            }
        }

        return rows.prefix(12).map { $0 }
    }
}

private struct AgendaLegend: View {
    let rows: [AgendaItem]

    private var hasEvents: Bool { rows.contains { $0.kind == .event } }
    private var hasTasks: Bool  { rows.contains { $0.kind == .task } }
    private var hasAlarms: Bool { rows.contains { $0.kind == .alarm } }

    var body: some View {
        HStack(spacing: 14) {
            if hasEvents  { LegendDot(color: AriaTheme.mint, label: "이벤트") }
            if hasTasks   { LegendDot(color: AriaTheme.gold, label: "할 일") }
            if hasAlarms  { LegendDot(color: AriaTheme.rose, label: "알람") }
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
                .font(AriaTheme.mono(11))
                .foregroundColor(AriaTheme.textDim)
                .frame(width: 44, alignment: .leading)
            Circle()
                .fill(item.tint)
                .frame(width: 6, height: 6)
            Text(item.title)
                .font(.system(size: 14))
                .foregroundColor(completing ? AriaTheme.textDim : AriaTheme.textPrimary)
                .strikethrough(completing)
                .lineLimit(2)
            Spacer()
            if item.kind == .task {
                Button(action: {
                    completing = true
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { onComplete?() }
                }) {
                    Image(systemName: completing ? "checkmark.circle.fill" : "circle")
                        .font(.system(size: 18))
                        .foregroundColor(completing ? AriaTheme.mint : AriaTheme.textDim)
                }
                .buttonStyle(.plain)
            } else {
                Image(systemName: "chevron.right")
                    .font(.system(size: 12))
                    .foregroundColor(AriaTheme.hairline)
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
    let id = UUID()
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

private enum ScheduleDateTools {
    static let calendar = Calendar.current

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
        weekday.locale = Locale(identifier: "ko_KR")
        weekday.dateFormat = "EEEE"
        let today = calendar.isDateInToday(date) ? " · 오늘" : ""
        return "\(weekday.string(from: date))\(today)"
    }

    static func isoDate(_ date: Date) -> String {
        let f = DateFormatter()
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
