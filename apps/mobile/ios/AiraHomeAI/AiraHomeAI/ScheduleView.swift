import SwiftUI
import Combine

struct ScheduleView: View {
    private enum AddKind { case event, todo }

    @ObservedObject var ariaVm: AriaViewModel
    var isActive = true
    var onSettings: () -> Void = {}
    @StateObject private var vm = DayViewModel()
    @StateObject private var plan = DailyPlanViewModel()
    @State private var displayMonth = ScheduleDateTools.startOfMonth(Date())
    @State private var adding = false
    @State private var addKind: AddKind = .event
    @State private var addDraft = ""
    @State private var addRequest = UUID()
    @State private var openID: String?
    @State private var editingEvent: ScheduleEvent?
    @State private var newEvent: NewEventDraft?
    @State private var deleting: ScheduleEvent?
    @State private var composerDraft = ""
    @State private var composerNote: String?
    @State private var awaitingReply = false
    @FocusState private var addFocused: Bool
    @Environment(\.scenePhase) private var scenePhase
    private let refreshTimer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()
    private let planTimer = Timer.publish(every: 15, on: .main, in: .common).autoconnect()

    private struct NewEventDraft: Identifiable {
        let id = UUID()
        let title: String
    }

    private var isToday: Bool { ScheduleDateTools.isSameDay(vm.selectedDate, Date()) }
    private var dayNumber: Int { ScheduleDateTools.calendar.component(.day, from: vm.selectedDate) }

    private var events: [[String: Any]] {
        if case .success(let events, _) = vm.dayState { return events }
        return []
    }
    private var summary: [String: Any]? {
        if case .success(_, let summary) = vm.dayState { return summary }
        return nil
    }
    private var planItems: [DayPlanItem] { plan.snapshot?.date == plan.day ? plan.snapshot?.items ?? [] : [] }
    private var tasks: [[String: Any]] {
        guard isToday else { return [] }
        return ScheduleDateTools.list(summary?["tasks"]).filter { !(($0["title"] as? String) ?? "").hasPrefix("[캡처]") }
    }
    /// 일정에 묶인 알림은 그 일정을 펼쳤을 때 "알림" 항목으로 보여주고, 나머지만 따로 줄을 만든다.
    private var alarms: [[String: Any]] {
        guard isToday else { return [] }
        let ids = Set(events.compactMap { $0["id"] as? String })
        return ScheduleDisplayData.alarms(summary).filter { alarm in (alarm["event_id"] as? String).map { !ids.contains($0) } ?? true }
    }

    private func reminderText(_ source: [String: Any]) -> String? {
        guard isToday, let id = source["id"] as? String,
              let start = (source["start_at"] as? String).flatMap({ ScheduleClock.parse($0) }) else { return nil }
        let minutes = ScheduleDisplayData.alarms(summary)
            .filter { $0["event_id"] as? String == id }
            .compactMap { ($0["trigger_at"] as? String).flatMap { ScheduleClock.parse($0) } }
            .map { Int(start.timeIntervalSince($0) / 60) }
            .filter { $0 > 0 }
        return minutes.isEmpty ? nil : minutes.sorted(by: >).map { AriaClock.duration($0) + " 전" }.joined(separator: " · ")
    }
    private var todoLeft: Int { planItems.filter { $0.completedAt == nil }.count + tasks.count }

    private var dayTitle: String {
        var title = GoalReminderClock.format(vm.selectedDate, pattern: "M월 d일 EEEE")
        if isToday { title += " · 오늘" }
        else if let tomorrow = ScheduleDateTools.calendar.date(byAdding: .day, value: 1, to: Date()),
                ScheduleDateTools.isSameDay(vm.selectedDate, tomorrow) { title += " · 내일" }
        return title
    }

    private var daySummary: String {
        if case .loading = vm.dayState { return "불러오는 중" }
        var parts: [String] = []
        if !events.isEmpty { parts.append("일정 \(events.count)") }
        if !planItems.isEmpty || !tasks.isEmpty { parts.append("할 일 \(planItems.count + tasks.count)") }
        if !alarms.isEmpty { parts.append("알림 \(alarms.count)") }
        return parts.isEmpty ? "비어 있음" : parts.joined(separator: " · ")
    }

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    monthHeader.padding(.leading, AriaTheme.pageInset).padding(.trailing, 18)
                    CalendarMonthGrid(
                        displayMonth: displayMonth, selectedDate: vm.selectedDate, counts: vm.monthEventCounts,
                        onSelect: { date in openID = nil; vm.selectDate(date); selectPlanDay(date) }
                    )
                    .padding(.horizontal, 16).padding(.top, 2)
                    day.padding(.horizontal, AriaTheme.pageInset).padding(.top, 10)
                    Spacer().frame(height: 24)
                }
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .safeAreaInset(edge: .top, spacing: 0) {
            AriaHeaderBar(onSettings: onSettings).background(AriaTheme.bg).ariaInset(active: isActive)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            // 추가 줄이 열려 있으면 입력칸을 하나만 둔다. 키보드 위에서 둘이 겹치지 않게.
            if !adding {
                AriaComposerBar(
                    text: $composerDraft, placeholder: "예: 3시 미용실 · \(GoalReminderClock.format(vm.selectedDate, pattern: "M월 d일"))에 넣어요",
                    isSending: ariaVm.isSending, isActive: isActive, inputID: "calendar-input", sendID: "calendar-send",
                    note: composerNote, onSend: sendComposer
                )
                .ariaInset(active: isActive)
            }
        }
        .sheet(item: $newEvent) { draft in
            EventEditorView(selectedDate: vm.selectedDate, initialTitle: draft.title, onSaved: refreshAfterEdit)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
        .sheet(item: $editingEvent) { event in
            EventEditorView(event: event, selectedDate: vm.selectedDate, onSaved: refreshAfterEdit)
        }
        .confirmationDialog("이 일정을 삭제할까요?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), titleVisibility: .visible) {
            Button("일정 삭제", role: .destructive) { if let event = deleting { delete(event) } }
            Button("취소", role: .cancel) { deleting = nil }
        } message: { Text(deleting?.title ?? "") }
        .onAppear { reload(showLoading: true) }
        .onChange(of: isActive) { _, active in if active { reload(showLoading: true) } }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { refreshAfterEdit(vm.selectedDate) } }
        .onChange(of: displayMonth) { _, month in
            vm.loadMonth(ScheduleDateTools.year(month), ScheduleDateTools.month(month))
        }
        .onChange(of: ariaVm.isSending) { was, sending in
            guard awaitingReply, was, !sending else { return }
            awaitingReply = false
            if let card = ariaVm.receipts.first, card.subtitle != "…" { composerNote = card.subtitle }
            refreshAfterEdit(vm.selectedDate)
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            if isActive { reload(showLoading: false) }
        }
        .onReceive(refreshTimer) { _ in
            guard scenePhase == .active, isActive else { return }
            vm.loadDay(vm.selectedDate, showLoading: false)
            vm.loadMonth(ScheduleDateTools.year(displayMonth), ScheduleDateTools.month(displayMonth))
        }
        .onReceive(planTimer) { _ in
            if scenePhase == .active, isActive, !plan.busy, !plan.loading { Task { await plan.load() } }
        }
    }

    // MARK: 달

    private var monthHeader: some View {
        HStack(spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text(ScheduleDateTools.monthTitle(displayMonth))
                    .font(.system(size: 28, weight: .light)).tracking(-0.4)
                    .foregroundStyle(AriaTheme.textPrimary)
                    .accessibilityIdentifier("calendar-month")
                Text(ScheduleDateTools.yearTitle(displayMonth))
                    .font(.system(size: 12, weight: .medium)).monospacedDigit()
                    .foregroundStyle(Color.white.opacity(0.5))
            }
            .frame(height: 44)
            Spacer(minLength: 8)
            if !isToday || !ScheduleDateTools.isSameDay(displayMonth, ScheduleDateTools.startOfMonth(Date())) {
                Button("오늘") {
                    let today = Date()
                    displayMonth = ScheduleDateTools.startOfMonth(today)
                    openID = nil
                    vm.selectDate(today)
                    selectPlanDay(today)
                }
                .buttonStyle(AriaTextActionStyle(primary: true))
                .padding(.trailing, 6)
            }
            monthButton("chevron.left", label: "이전 달") { displayMonth = ScheduleDateTools.addMonths(displayMonth, -1) }
            monthButton("chevron.right", label: "다음 달") { displayMonth = ScheduleDateTools.addMonths(displayMonth, 1) }
            Button {
                withAnimation(.easeOut(duration: 0.18)) { adding.toggle() }
                addFocused = adding
            } label: {
                Image(systemName: "plus").font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(adding ? AriaTheme.ink : AriaTheme.mint)
                    .frame(width: 32, height: 32)
                    .background(Circle().fill(adding ? AriaTheme.mint : AriaTheme.mint.opacity(0.14)))
                    .frame(width: 44, height: 44).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("이 날에 추가")
            .accessibilityValue(adding ? "펼침" : "접힘")
            .accessibilityIdentifier("calendar-add")
        }
    }

    private func monthButton(_ symbol: String, label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 14, weight: .medium))
                .foregroundStyle(Color.white.opacity(0.6))
                .frame(width: 40, height: 44).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }

    // MARK: 선택한 날

    private var day: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(dayTitle).font(.system(size: 15, weight: .semibold)).tracking(-0.1).monospacedDigit()
                    .foregroundStyle(AriaTheme.textPrimary).accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                Text(daySummary).font(.system(size: 12)).monospacedDigit().foregroundStyle(Color.white.opacity(0.5))
            }
            .padding(.bottom, 8)
            .overlay(alignment: .bottom) { Rectangle().fill(AriaTheme.rule).frame(height: 1) }

            if adding { addPanel }
            if let error = plan.error {
                Text(error).font(.system(size: 12)).foregroundStyle(AriaTheme.rose).padding(.top, 8)
            }

            switch vm.dayState {
            case .loading:
                LoadingRow()
            case .error(let message):
                ErrorRow(message: message)
            case .idle, .success:
                if events.isEmpty, planItems.isEmpty, tasks.isEmpty, alarms.isEmpty {
                    if !adding { emptyDay }
                } else {
                    if !events.isEmpty { eventSection }
                    if !planItems.isEmpty || !tasks.isEmpty { todoSection }
                    if !alarms.isEmpty { alarmSection }
                }
            }
        }
    }

    private var emptyDay: some View {
        HStack(spacing: 12) {
            Circle().strokeBorder(Color.white.opacity(0.28), style: StrokeStyle(lineWidth: 1.5, dash: [3, 3])).frame(width: 26, height: 26)
            VStack(alignment: .leading, spacing: 2) {
                Text("비어 있는 날이에요").font(.system(size: 15, weight: .medium)).foregroundStyle(Color.white.opacity(0.8))
                Text("+ 를 누르거나 아래에 적으면 이 날에 넣어드려요.").font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.55))
            }
        }
        .padding(.vertical, 18)
    }

    private var addPanel: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 20) {
                AriaUnderlineTab(label: "일정", dot: AriaTheme.kindEvent, selected: addKind == .event) { addKind = .event }
                    .accessibilityIdentifier("calendar-add-event")
                AriaUnderlineTab(label: "할 일", dot: AriaTheme.kindTodo, selected: addKind == .todo) { addKind = .todo }
                    .accessibilityIdentifier("calendar-add-todo")
            }
            HStack(spacing: 12) {
                TextField(addKind == .event ? "예: 미용실" : "예: 책 반납", text: $addDraft)
                    .font(.system(size: 15)).foregroundStyle(AriaTheme.textPrimary).tint(AriaTheme.mint)
                    .focused($addFocused)
                    .frame(height: 46)
                    .submitLabel(.done)
                    .onSubmit(submitAdd)
                    .onChange(of: addDraft) { _, _ in addRequest = UUID() }
                    .accessibilityLabel("\(dayNumber)일에 추가할 " + (addKind == .event ? "일정" : "할 일"))
                    .accessibilityIdentifier("calendar-add-draft")
                Button(addKind == .event ? "시간 정하기" : "\(dayNumber)일에 넣기", action: submitAdd)
                    .buttonStyle(AriaCapsuleStyle())
                    .disabled(plan.busy || (addKind == .todo && addDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty))
                    .accessibilityIdentifier("calendar-add-submit")
            }
            .overlay(alignment: .bottom) { Rectangle().fill(Color.white.opacity(0.18)).frame(height: 1) }
        }
        .padding(.top, 2).padding(.bottom, 10)
        .overlay(alignment: .bottom) { Rectangle().fill(Color.white.opacity(0.08)).frame(height: 1) }
    }

    private func sectionLabel(_ title: String, count: String, color: Color) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(color).accessibilityAddTraits(.isHeader)
            Text(count).font(.system(size: 12)).monospacedDigit().foregroundStyle(Color.white.opacity(0.45))
        }
        .padding(.top, 12).padding(.bottom, 2)
    }

    private var hairline: some View { Rectangle().fill(AriaTheme.hairline).frame(height: 1) }

    private var eventSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            sectionLabel("일정", count: "\(events.count)", color: AriaTheme.kindEvent)
            ForEach(Array(events.enumerated()), id: \.offset) { index, source in
                let id = source["id"] as? String ?? "event-\(index)"
                let event = ScheduleEvent(dictionary: source)
                let isOpen = openID == id
                let place = (source["location"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                let range = eventRange(source)
                VStack(alignment: .leading, spacing: 0) {
                    Button { withAnimation(.easeOut(duration: 0.18)) { openID = isOpen ? nil : id } } label: {
                        HStack(spacing: 12) {
                            Image(systemName: "calendar").font(.system(size: 15, weight: .medium))
                                .foregroundStyle(AriaTheme.kindEvent).frame(width: 26)
                            VStack(alignment: .leading, spacing: 0) {
                                Text(ScheduleDateTools.title(source) ?? "일정").font(.system(size: 15, weight: .medium)).tracking(-0.1)
                                    .foregroundStyle(AriaTheme.textPrimary).lineLimit(1)
                                (Text(range).foregroundColor(Color.white.opacity(0.85))
                                 + Text(place.isEmpty ? "" : " · " + place).foregroundColor(Color.white.opacity(0.58)))
                                    .font(.system(size: 13)).monospacedDigit().lineLimit(1)
                            }
                            Spacer(minLength: 8)
                            Image(systemName: isOpen ? "chevron.up" : "chevron.down")
                                .font(.system(size: 10, weight: .medium)).foregroundStyle(Color.white.opacity(0.3))
                        }
                        .frame(minHeight: 54).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityValue(isOpen ? "펼침" : "접힘")
                    .accessibilityIdentifier("event-" + id)
                    if isOpen {
                        VStack(alignment: .leading, spacing: 0) {
                            AriaFactRow(key: "시간", value: range)
                            if !place.isEmpty { AriaFactRow(key: "장소", value: place) }
                            if let note = source["description"] as? String, !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                                AriaFactRow(key: "메모", value: note)
                            }
                            if let reminder = reminderText(source) { AriaFactRow(key: "알림", value: reminder) }
                            if let event {
                                HStack(spacing: 22) {
                                    Button("수정") { editingEvent = event }.buttonStyle(AriaTextActionStyle(primary: true))
                                        .accessibilityIdentifier("event-edit")
                                    Button("삭제") { deleting = event }.buttonStyle(AriaTextActionStyle())
                                        .accessibilityIdentifier("event-delete")
                                }
                                .padding(.top, 2)
                            }
                        }
                        .padding(.leading, 38).padding(.bottom, 8)
                    }
                    hairline
                }
            }
        }
    }

    private var todoSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            sectionLabel("할 일", count: "\(todoLeft)개 남음", color: AriaTheme.kindTodo)
            ForEach(planItems) { item in
                let done = item.completedAt != nil
                todoRow(
                    title: item.title, done: done, meta: item.checkLabel, warn: false,
                    disabled: plan.busy || plan.isFuture || done, identifier: "calendar-plan-" + item.id
                ) { Task { await plan.check(item); AriaHaptics.success() } }
            }
            ForEach(Array(tasks.enumerated()), id: \.offset) { index, task in
                todoRow(
                    title: ScheduleDateTools.title(task) ?? "미완료 항목", done: false, meta: ScheduleDateTools.shortTime(task["due_at"] as? String),
                    warn: false, disabled: false, identifier: "calendar-task-\(task["id"] as? String ?? String(index))"
                ) {
                    ariaVm.completeTask(task)
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { vm.loadDay(vm.selectedDate, showLoading: false) }
                }
            }
        }
    }

    private func todoRow(title: String, done: Bool, meta: String?, warn: Bool, disabled: Bool, identifier: String,
                         onCheck: @escaping () -> Void) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Button(action: onCheck) {
                    AriaCheckCircle(done: done).frame(width: 26, height: 44).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(disabled)
                .accessibilityLabel(title + (done ? " 완료됨" : " 완료로 표시"))
                .accessibilityIdentifier(identifier)
                Text(title).font(.system(size: 15, weight: done ? .regular : .medium)).tracking(-0.1)
                    .strikethrough(done)
                    .foregroundStyle(done ? Color.white.opacity(0.45) : AriaTheme.textPrimary).lineLimit(2)
                Spacer(minLength: 8)
                if let meta {
                    Text(meta).font(.system(size: 12, weight: .medium)).monospacedDigit()
                        .foregroundStyle(warn ? AriaTheme.amber : Color.white.opacity(done ? 0.45 : 0.5)).lineLimit(1)
                }
            }
            .frame(minHeight: 48)
            hairline
        }
    }

    private var alarmSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            sectionLabel("알림", count: "\(alarms.count)", color: Color.white.opacity(0.82))
            ForEach(Array(alarms.enumerated()), id: \.offset) { _, alarm in
                HStack(spacing: 12) {
                    Image(systemName: "bell").font(.system(size: 15, weight: .medium)).foregroundStyle(AriaTheme.kindNote).frame(width: 26)
                    Text(ScheduleDateTools.title(alarm) ?? "알림").font(.system(size: 15)).tracking(-0.1)
                        .foregroundStyle(AriaTheme.textPrimary).lineLimit(2)
                    Spacer(minLength: 8)
                    Text(ScheduleDateTools.shortTime(alarm["trigger_at"] as? String) ?? "").font(.system(size: 12, weight: .medium))
                        .monospacedDigit().foregroundStyle(Color.white.opacity(0.5))
                }
                .frame(minHeight: 48)
                .accessibilityElement(children: .combine)
                hairline
            }
        }
    }

    // MARK: 동작

    private func eventRange(_ source: [String: Any]) -> String {
        if (source["is_all_day"] as? Int ?? 0) != 0 || source["is_all_day"] as? Bool == true { return "종일" }
        let start = DayDataTools.shortTime(source["start_at"] as? String)
        let end = DayDataTools.shortTime(source["end_at"] as? String)
        if let start, let end, start != end { return start + " – " + end }
        return start ?? "시간 미정"
    }

    private func selectPlanDay(_ date: Date) {
        plan.date = date
        Task { await plan.load() }
    }

    private func reload(showLoading: Bool) {
        vm.loadMonth(ScheduleDateTools.year(displayMonth), ScheduleDateTools.month(displayMonth))
        vm.loadDay(vm.selectedDate, showLoading: showLoading)
        if plan.day != GoalReminderClock.day(vm.selectedDate) { plan.date = vm.selectedDate }
        if !plan.busy, !plan.loading { Task { await plan.load() } }
    }

    private func refreshAfterEdit(_ date: Date) {
        displayMonth = ScheduleDateTools.startOfMonth(date)
        vm.loadDay(date)
        vm.loadMonth(ScheduleDateTools.year(date), ScheduleDateTools.month(date))
        selectPlanDay(date)
        ariaVm.refreshTodayLine()
    }

    private func submitAdd() {
        let text = addDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        switch addKind {
        case .event:
            addFocused = false
            newEvent = NewEventDraft(title: text)
            addDraft = ""
            adding = false
        case .todo:
            guard !text.isEmpty, text.count <= 200, !plan.busy else { return }
            Task {
                if plan.day != GoalReminderClock.day(vm.selectedDate) { plan.date = vm.selectedDate }
                if await plan.add(text, requestID: addRequest) {
                    addDraft = ""
                    addRequest = UUID()
                    addFocused = false
                    withAnimation(.easeOut(duration: 0.18)) { adding = false }
                    AriaHaptics.success()
                }
            }
        }
    }

    private func delete(_ event: ScheduleEvent) {
        deleting = nil
        Task {
            do {
                _ = try await vm.api.deleteEvent(event.id)
                openID = nil
                refreshAfterEdit(vm.selectedDate)
                AriaHaptics.success()
            } catch {
                composerNote = "일정을 삭제하지 못했어요. " + error.localizedDescription
                AriaHaptics.error()
            }
        }
    }

    private func sendComposer() {
        let text = composerDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let dated = GoalReminderClock.format(vm.selectedDate, pattern: "M월 d일") + " " + text
        if ariaVm.send(dated) {
            composerDraft = ""
            composerNote = nil
            awaitingReply = true
        }
    }
}

private struct CalendarMonthGrid: View {
    let displayMonth: Date
    let selectedDate: Date
    let counts: [String: Int]
    let onSelect: (Date) -> Void
    private let dayLabels = ["일", "월", "화", "수", "목", "금", "토"]

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                ForEach(Array(dayLabels.enumerated()), id: \.offset) { index, label in
                    Text(label).font(.system(size: 12, weight: .medium))
                        .foregroundStyle(index == 0 ? Color(red: 1, green: 0.55, blue: 0.59).opacity(0.7) : Color.white.opacity(0.45))
                        .frame(maxWidth: .infinity).frame(height: 22)
                }
            }
            .accessibilityHidden(true)
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 0), count: 7), spacing: 0) {
                ForEach(ScheduleDateTools.cells(for: displayMonth)) { cell in
                    let selected = cell.inMonth && ScheduleDateTools.isSameDay(cell.date, selectedDate)
                    let today = cell.inMonth && ScheduleDateTools.calendar.isDateInToday(cell.date)
                    Button { onSelect(cell.date) } label: {
                        VStack(spacing: 2) {
                            Text("\(cell.day)")
                                .font(.system(size: 15, weight: today || selected ? .semibold : .regular)).monospacedDigit()
                                .foregroundStyle(numberColor(inMonth: cell.inMonth, today: today, selected: selected))
                                .frame(width: 30, height: 30)
                                .background {
                                    if today && selected { Circle().fill(AriaTheme.mint) }
                                    else if today { Circle().strokeBorder(AriaTheme.mint.opacity(0.5), lineWidth: 1.5) }
                                    else if selected { Circle().fill(Color.white.opacity(0.13)) }
                                }
                            Circle().fill(AriaTheme.kindEvent).frame(width: 4, height: 4)
                                .opacity(cell.inMonth && (counts[cell.key] ?? 0) > 0 ? 1 : 0)
                        }
                        .padding(.top, 2)
                        .frame(maxWidth: .infinity).frame(height: 42, alignment: .top)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(!cell.inMonth)
                    .accessibilityLabel(GoalReminderClock.format(cell.date, pattern: "M월 d일") + ((counts[cell.key] ?? 0) > 0 ? ", 일정 \(counts[cell.key] ?? 0)개" : ""))
                    .accessibilityAddTraits(selected ? .isSelected : [])
                }
            }
        }
    }

    private func numberColor(inMonth: Bool, today: Bool, selected: Bool) -> Color {
        if !inMonth { return Color.white.opacity(0.24) }
        if today && selected { return AriaTheme.ink }
        if today { return AriaTheme.mint }
        return selected ? AriaTheme.textPrimary : Color.white.opacity(0.86)
    }
}

private struct CalendarCell: Identifiable {
    let id: String
    let key: String
    let day: Int
    let date: Date
    let inMonth: Bool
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
