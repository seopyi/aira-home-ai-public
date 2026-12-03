import SwiftUI

enum GoalReminderClock {
    static let zone = TimeZone(identifier: "Asia/Seoul")!
    static var calendar: Calendar {
        var value = Calendar(identifier: .gregorian)
        value.timeZone = zone; value.firstWeekday = 2
        return value
    }
    static func date(_ clock: String) -> Date {
        let parts = clock.split(separator: ":").compactMap { Int($0) }
        return calendar.date(bySettingHour: parts.first ?? 19, minute: parts.count > 1 ? parts[1] : 0, second: 0, of: Date()) ?? Date()
    }
    static func string(_ date: Date) -> String { format(date, pattern: "HH:mm") }
    static func day(_ date: Date) -> String { format(date, pattern: "yyyy-MM-dd") }
    static func format(_ date: Date, pattern: String) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ko_KR"); formatter.timeZone = zone; formatter.dateFormat = pattern
        return formatter.string(from: date)
    }
    static func dayLabel(_ value: String) -> String {
        guard let date = ScheduleClock.parse(value + "T12:00:00") else { return value }
        return format(date, pattern: "M월 d일")
    }
    static func nextLabel(_ value: String?) -> String {
        guard let value, let date = ScheduleClock.parse(value) else { return "알림 꺼짐" }
        return "다음 상기 · " + format(date, pattern: "M월 d일 HH:mm")
    }
}

struct GoalReminderDraft: Equatable {
    static let dayNames = ["월", "화", "수", "목", "금", "토", "일"]
    var enabled = false
    var rhythm = "daily"
    var selectedDays: Set<Int> = [0, 2, 4]
    var days = 3
    var time = GoalReminderClock.date("19:00")
    var mode = "auto"
    var kind = "gentle"
    var weekdays: [Int] {
        switch rhythm {
        case "daily": return Array(0...6)
        case "weekdays": return Array(0...4)
        case "custom": return selectedDays.sorted()
        default: return []
        }
    }
    var isValid: Bool { !enabled || rhythm != "custom" || !selectedDays.isEmpty }
    var body: [String: Any] {
        ["reminder_enabled": enabled, "reminder_interval_days": days,
         "preferred_time": GoalReminderClock.string(time), "reminder_delivery_mode": mode,
         "reminder_weekdays": weekdays, "reminder_kind": kind]
    }
    init() {}
    init(goal: GoalItem) {
        enabled = goal.reminderEnabled; days = goal.reminderIntervalDays
        time = GoalReminderClock.date(goal.preferredTime); mode = goal.reminderDeliveryMode
        kind = goal.reminderKind
        if goal.reminderWeekdays.isEmpty { rhythm = "occasional" }
        else if goal.reminderWeekdays.count == 7 { rhythm = "daily" }
        else if goal.reminderWeekdays == Array(0...4) { rhythm = "weekdays" }
        else { rhythm = "custom"; selectedDays = Set(goal.reminderWeekdays) }
    }
}

struct GoalDeliveryPicker: View {
    @Binding var selection: String
    var scheduled = false
    var body: some View {
        Picker("어디서 알려줄까요?", selection: $selection) {
            Text("자동 · 집 음성 / 외출 알림").tag("auto")
            Text("집에 있을 때 음성").tag("home_voice")
            Text("모바일에서 확인").tag("notification")
            Text("집 음성 + 모바일").tag("both")
        }
        Text(selection == "auto" ? (scheduled ? "정해진 시각에 집에서는 음성, 외출 중에는 휴대폰 알림으로 알려줘요." : "집/외출 모드에 따라 바뀌어요. 집 음성은 오전 8시~밤 10시, 외출 중에는 휴대폰 알림으로 알려줘요.") : selection == "home_voice" ? (scheduled ? "집에 있을 때 정해진 시각에 음성으로 안내해요." : "집에 있을 때 오전 8시부터 밤 10시 사이에 가볍게 물어봐요.") : "앱에서 확인할 수 있어요. 휴대폰 알림은 홈에서 권한과 예약 상태를 확인해 주세요.")
            .font(.caption).foregroundStyle(.secondary)
    }
}

struct GoalReminderFields: View {
    @Binding var draft: GoalReminderDraft
    var body: some View {
        Toggle(draft.kind == "scheduled" ? "시간에 맞춰 알려주기" : "ARIA가 가끔 생각나게 해주기", isOn: $draft.enabled).accessibilityIdentifier("goal-reminder-enabled")
        if draft.enabled {
            Picker("알림 방식", selection: $draft.kind) {
                Text("가볍게 실천 확인").tag("gentle")
                Text("정해진 시각에 안내").tag("scheduled")
            }
            if draft.kind == "scheduled" { Text("기상·취침 같은 시각 안내는 오전 8시 이전과 밤 10시 이후에도 선택한 집/외출 모드로 알려줘요.").font(.caption).foregroundStyle(.secondary) }
            Picker("나에게 맞는 리듬", selection: $draft.rhythm) {
                Text("매일").tag("daily")
                Text("평일").tag("weekdays")
                Text("요일 선택").tag("custom")
                Text("며칠 기록이 없을 때").tag("occasional")
            }.accessibilityIdentifier("practice-rhythm")
            if draft.rhythm == "custom" {
                HStack(spacing: 3) {
                    ForEach(0..<7) { day in
                        Button {
                            if draft.selectedDays.contains(day) { draft.selectedDays.remove(day) } else { draft.selectedDays.insert(day) }
                        } label: {
                            Text(GoalReminderDraft.dayNames[day]).font(.system(size: 13, weight: .medium))
                                .frame(maxWidth: .infinity).padding(.vertical, 10)
                                .foregroundStyle(draft.selectedDays.contains(day) ? Color.black : AriaTheme.textSecondary)
                                .background(draft.selectedDays.contains(day) ? AriaTheme.mint : AriaTheme.surface2, in: Circle())
                        }.buttonStyle(.plain).accessibilityLabel("\(GoalReminderDraft.dayNames[day])요일")
                            .accessibilityAddTraits(draft.selectedDays.contains(day) ? .isSelected : [])
                    }
                }
                if draft.selectedDays.isEmpty { Text("알려줄 요일을 하나 이상 골라 주세요.").font(.caption).foregroundStyle(AriaTheme.gold) }
            }
            if draft.rhythm == "occasional" {
                Stepper("\(draft.days)일 간격", value: $draft.days, in: 1...30).accessibilityIdentifier("goal-reminder-interval")
                Text("실천하거나 쉬기로 한 날부터 다시 기다려요.").font(.caption).foregroundStyle(.secondary)
            }
            DatePicker("알려줄 시각 · 한국 시간", selection: $draft.time, displayedComponents: .hourAndMinute)
                .environment(\.timeZone, GoalReminderClock.zone)
                .environment(\.locale, Locale(identifier: "ko_KR"))
            GoalDeliveryPicker(selection: $draft.mode, scheduled: draft.kind == "scheduled")
        }
        Text("오늘 기록했거나 쉬기로 했다면 그날은 다시 권하지 않아요.").font(.caption).foregroundStyle(.secondary)
    }
}

struct GoalPracticeCalendar: View {
    let summary: GoalPracticeSummary
    private var first: Date? { ScheduleClock.parse(summary.month + "-01T12:00:00") }
    private var offset: Int { first.map { (GoalReminderClock.calendar.component(.weekday, from: $0) + 5) % 7 } ?? 0 }
    private var count: Int { first.flatMap { GoalReminderClock.calendar.range(of: .day, in: .month, for: $0)?.count } ?? 0 }
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text(first.map { GoalReminderClock.format($0, pattern: "M월, 내가 쌓은 날들") } ?? summary.month).font(.system(size: 13, weight: .medium)).foregroundStyle(AriaTheme.gold)
                Spacer(); Text("\(summary.monthDays)일").foregroundStyle(AriaTheme.mint)
            }
            Grid(horizontalSpacing: 8, verticalSpacing: 8) {
                GridRow {
                    ForEach(GoalReminderDraft.dayNames, id: \.self) { Text($0).font(.caption2).foregroundStyle(AriaTheme.textDim).frame(maxWidth: .infinity) }
                }
                ForEach(0..<((offset + count + 6) / 7), id: \.self) { week in
                    GridRow {
                        ForEach(0..<7) { weekday in
                            let index = week * 7 + weekday
                            if index < offset || index >= offset + count { Color.clear.frame(height: 38).accessibilityHidden(true) }
                            else { dayCell(index - offset + 1) }
                        }
                    }
                }
            }
            HStack(spacing: 16) {
                Label("실천한 날", systemImage: "checkmark.circle.fill").foregroundStyle(AriaTheme.mint)
                Label("쉬어간 날", systemImage: "moon").foregroundStyle(AriaTheme.gold)
            }.font(.caption2)
        }.accessibilityIdentifier("practice-calendar")
    }
    private func dayCell(_ number: Int) -> some View {
        let key = summary.month + String(format: "-%02d", number)
        let entry = summary.days.first { $0.date == key }
        let practiced = entry?.status == "practice"
        let rested = entry?.status == "rest"
        return ZStack {
            Circle().fill(practiced ? AriaTheme.mint.opacity(0.18) : Color.clear)
            if key == summary.today { Circle().strokeBorder(AriaTheme.textSecondary, lineWidth: 1) }
            VStack(spacing: 1) {
                Text("\(number)").font(.system(size: 14, weight: practiced ? .semibold : .regular))
                if practiced || rested { Image(systemName: practiced ? "checkmark" : "moon").font(.system(size: 7)) }
            }.foregroundStyle(practiced ? AriaTheme.mint : rested ? AriaTheme.gold : key > summary.today ? AriaTheme.textDim : AriaTheme.textSecondary)
        }.frame(height: 38)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(GoalReminderClock.dayLabel(key)) \(practiced ? "실천" : rested ? "쉼" : "기록 없음")")
    }
}

struct GoalDetailSheet: View {
    let goal: GoalItem
    @ObservedObject var vm: GoalsViewModel
    @Environment(\.dismiss) private var dismiss
    @State private var note: String
    @State private var history: [[String: Any]] = []
    @State private var historyError: String?
    @State private var isSaving = false
    @State private var showSettings = false
    @State private var showSupplements = false
    @FocusState private var noteFocused: Bool
    private var current: GoalItem { vm.goals.first(where: { $0.id == goal.id }) ?? goal }
    init(goal: GoalItem, vm: GoalsViewModel) {
        self.goal = goal; self.vm = vm
        _note = State(initialValue: goal.summary?.todayNote ?? "")
    }
    var body: some View {
        NavigationStack {
            ScrollView {
              VStack(alignment: .leading, spacing: 20) {
                detailSection {
                    VStack(alignment: .leading, spacing: 14) {
                        Text(current.title).font(AriaTheme.editorial(30)).padding(.vertical, 8)
                        if current.isStored {
                            Label("보관된 이전 계획 · 알림 꺼짐", systemImage: "archivebox").font(.caption).foregroundStyle(.secondary)
                            if let created = current.createdAt { Text("등록일 · " + GoalReminderClock.dayLabel(String(created.prefix(10)))).font(.caption).foregroundStyle(.secondary) }
                        }
                        if let period = current.periodLabel { Text(period).font(.subheadline).foregroundStyle(AriaTheme.gold) }
                        if let summary = current.summary {
                            HStack(spacing: 24) {
                                practiceCount(summary.monthDays, caption: "이번 달")
                                Rectangle().fill(AriaTheme.hairline).frame(width: 1, height: 48)
                                practiceCount(summary.totalDays, caption: "지금까지")
                            }.padding(.vertical, 12)
                            Text(summary.encouragement).font(.subheadline).foregroundStyle(AriaTheme.mint)
                            Text("지금까지 \(summary.totalDays)일, 나를 위한 시간을 남겼어요.").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    .padding(.vertical, 4)
                }
                if current.isSupplementCheck {
                    detailSection("챙길 영양제") {
                        if current.supplementNames.isEmpty {
                            Text("챙기는 영양제를 추가해 주세요.").font(.subheadline).foregroundStyle(.secondary)
                        }
                        ForEach(current.supplementNames, id: \.self) { name in
                            Label(name, systemImage: "pills").font(.subheadline)
                        }
                        if !current.isStored {
                            Button("영양제 추가 · 편집") { showSupplements = true }
                                .accessibilityIdentifier("practice-edit-supplements")
                        }
                    }
                }
                ForEach(PracticeDescriptionPart.parse(current.description)) { part in
                    detailSection(part.title) {
                        Text(part.body).font(.subheadline).lineSpacing(5).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .accessibilityIdentifier("practice-description-part-\(part.id)")
                    }
                }
                if !current.isStored && !current.canRecordToday {
                    detailSection { Text("실천 기록은 계획 기간에 남길 수 있어요. 세부 내용과 알림 설정은 지금도 확인·수정할 수 있어요.").font(.caption).foregroundStyle(.secondary) }
                }
                if current.canRecordToday {
                    detailSection(current.practicedToday ? "오늘의 뿌듯함" : "오늘은 어땠나요?") {
                        if current.practicedToday || current.restedToday {
                            Text(current.checkinLabel).font(.subheadline).foregroundStyle(AriaTheme.mint)
                                .accessibilityIdentifier("practice-checkin-time")
                        }
                        TextField("한 줄은 선택이에요. 예: 귀찮았지만 다녀오니 좋았다", text: $note, axis: .vertical)
                            .lineLimit(2...4).focused($noteFocused).accessibilityIdentifier("goal-checkin-note")
                            .padding(12).background(AriaTheme.surface2, in: RoundedRectangle(cornerRadius: 12))
                        Text("기록은 하루에 한 번 쌓여요. 쉬어간 날도 편하게 남겨 주세요.").font(.caption).foregroundStyle(.secondary)
                    }
                }
                if let summary = current.summary { detailSection { GoalPracticeCalendar(summary: summary) } }
                detailSection("지나온 기록") {
                    if let historyError {
                        Text(historyError).foregroundStyle(AriaTheme.rose)
                        Button("다시 불러오기") { Task { await loadHistory() } }
                    } else if history.isEmpty { Text("첫 기록부터 여기에 차곡차곡 남아요.").foregroundStyle(.secondary) }
                    ForEach(Array(history.enumerated()), id: \.offset) { _, row in
                        historyRow(row)
                    }
                }
                if let error = vm.mutationError { detailSection { Text(error).foregroundStyle(AriaTheme.rose) } }
              }.padding(AriaTheme.pageInset)
            }
            .accessibilityIdentifier("practice-detail-form")
            .scrollDismissesKeyboard(.interactively)
            .background(AriaTheme.bg)
            .safeAreaInset(edge: .bottom, spacing: 0) {
                if current.canRecordToday { recordActions }
            }
            .disabled(isSaving || vm.mutatingIds.contains(goal.id))
            .tint(AriaTheme.mint).navigationTitle("내가 쌓은 날들").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("입력 마치기") { noteFocused = false }
                }
                ToolbarItem(placement: .topBarLeading) {
                    if !current.isStored {
                        Button { showSettings = true } label: { Image(systemName: "slider.horizontal.3") }
                            .accessibilityLabel("이름 · 알림 설정").accessibilityIdentifier("practice-open-settings")
                    }
                }
                ToolbarItem(placement: .topBarTrailing) { Button("닫기") { dismiss() } }
            }
            .task { await loadHistory() }
            .sheet(isPresented: $showSettings) { GoalSettingsSheet(goal: current, vm: vm) }
            .sheet(isPresented: $showSupplements) { GoalSupplementsSheet(goal: current, vm: vm) }
        }
        .presentationContentInteraction(.scrolls)
        .interactiveDismissDisabled()
        .preferredColorScheme(.dark)
    }

    // Keep the calendar and variable-height notes in one eager scroll layout.
    private func detailSection<Content: View>(_ title: String? = nil, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            if let title { Text(title).font(AriaTheme.caption()).foregroundStyle(AriaTheme.gold) }
            content()
        }.frame(maxWidth: .infinity, alignment: .leading).padding(18).ariaSurface()
    }
    private var recordActions: some View {
        HStack(spacing: 10) {
            Button {
                noteFocused = false
                record(rest: false)
            } label: {
                Text(current.practicedToday ? "오늘의 한 줄 저장" : "오늘 했어요")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(AriaPillButtonStyle(prominent: true))
            .disabled(note.count > 1000)
            .accessibilityIdentifier("record-goal-checkin")
            if !current.practicedToday && !current.restedToday {
                Button {
                    noteFocused = false
                    record(rest: true)
                } label: {
                    Text("오늘은 쉬기").frame(maxWidth: .infinity)
                }.buttonStyle(AriaPillButtonStyle())
            }
        }
        .padding(.horizontal, AriaTheme.pageInset).padding(.vertical, 12)
        .background(AriaTheme.bg)
        .overlay(alignment: .top) { Rectangle().fill(AriaTheme.hairline).frame(height: 1) }
    }

    private func practiceCount(_ count: Int, caption: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("\(count)일").font(AriaTheme.editorial(32)).foregroundStyle(AriaTheme.textPrimary)
            Text(caption).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }

    private func historyRow(_ row: [String: Any]) -> some View {
        let type = row["event_type"] as? String ?? "checkin"
        let day = row["recorded_on"] as? String ?? String((row["created_at"] as? String ?? "").prefix(10))
        return VStack(alignment: .leading, spacing: 5) {
            Label(type == "practice" ? "실천한 날" : type == "rest" ? "쉬어간 날" : "이전에 남긴 기록", systemImage: type == "practice" ? "checkmark.circle" : type == "rest" ? "moon" : "text.alignleft")
                .font(.caption).foregroundStyle(type == "practice" ? AriaTheme.mint : AriaTheme.textSecondary)
            if let note = row["note"] as? String, !note.isEmpty { Text(note).font(.subheadline) }
            Text(GoalReminderClock.dayLabel(day)).font(.caption2).foregroundStyle(.secondary)
            if let stamp = row["checked_at"] as? String, let date = ScheduleClock.parse(stamp) {
                Text(GoalReminderClock.string(date) + " 체크").font(.caption2).foregroundStyle(.secondary)
            }
            if current.sourceRef == "daily-check:wake", let stamp = row["performed_at"] as? String, let date = ScheduleClock.parse(stamp) {
                Text(GoalReminderClock.string(date) + " 기상").font(.caption).foregroundStyle(AriaTheme.mint)
            }
        }.padding(.vertical, 4)
    }
    private func record(rest: Bool) {
        isSaving = true
        Task {
            if await vm.recordCheckin(current, note: rest ? "" : note.trimmingCharacters(in: .whitespacesAndNewlines), rest: rest) { await loadHistory() }
            isSaving = false
        }
    }
    private func loadHistory() async {
        do { history = try await vm.checkinHistory(goal); historyError = nil }
        catch { historyError = "기록을 불러오지 못했어요." }
    }
}

private struct GoalSettingsSheet: View {
    let goal: GoalItem
    @ObservedObject var vm: GoalsViewModel
    @Environment(\.dismiss) private var dismiss
    @State private var title: String
    @State private var details: String
    @State private var supplementNames: [String]
    @State private var reminder: GoalReminderDraft
    @State private var isSaving = false
    @State private var saved = false
    private var current: GoalItem { vm.goals.first(where: { $0.id == goal.id }) ?? goal }

    init(goal: GoalItem, vm: GoalsViewModel) {
        self.goal = goal; self.vm = vm
        _title = State(initialValue: goal.title)
        _details = State(initialValue: goal.description)
        _supplementNames = State(initialValue: goal.supplementNames)
        _reminder = State(initialValue: GoalReminderDraft(goal: goal))
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("이어가고 싶은 일") {
                    TextField("실천 이름", text: $title)
                    if saved { Label("설정을 저장했어요", systemImage: "checkmark.circle").foregroundStyle(AriaTheme.mint) }
                }
                if goal.isSupplementCheck || title.contains("영양제") {
                    Section("챙길 영양제") { SupplementNameFields(names: $supplementNames) }
                }
                Section("계획 · 세부 내용") {
                    TextEditor(text: $details).frame(minHeight: 180).accessibilityIdentifier("practice-description-editor")
                    Text("식단·운동·공부 내용을 수정할 수 있어요. 알림 시각은 아래에서 별도로 바꿔 주세요.").font(.caption).foregroundStyle(.secondary)
                }
                Section("가볍게 상기하기") {
                    if current.isPaused { Text("잠시 쉬는 중이에요. 다시 시작하면 이 설정으로 알려줘요.").font(.caption).foregroundStyle(.secondary) }
                    GoalReminderFields(draft: $reminder)
                }
                Section {
                    if reminder.enabled && !current.isPaused { Text(GoalReminderClock.nextLabel(current.nextReminderAt)).font(.caption).foregroundStyle(.secondary) }
                    Button("설정 저장", action: saveSettings)
                        .disabled(!canSave)
                        .accessibilityIdentifier("save-goal-reminder")
                    if isSaving { ProgressView() }
                }
                if let error = vm.mutationError { Section { Text(error).foregroundStyle(AriaTheme.rose) } }
            }
            .accessibilityIdentifier("practice-settings-form")
            .scrollDismissesKeyboard(.interactively)
            .disabled(isSaving || vm.mutatingIds.contains(goal.id))
            .interactiveDismissDisabled(isSaving)
            .tint(AriaTheme.mint).navigationTitle("이름 · 알림 설정").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button("저장", action: saveSettings).disabled(!canSave || isSaving)
                        .accessibilityIdentifier("save-practice-settings")
                    Button("닫기") { dismiss() }.disabled(isSaving)
                }
            }
            .onChange(of: title) { _, _ in saved = false }
            .onChange(of: reminder) { _, _ in saved = false }
            .onChange(of: details) { _, _ in saved = false }
            .onChange(of: supplementNames) { _, _ in saved = false }
        }.preferredColorScheme(.dark)
    }

    private var canSave: Bool { !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && reminder.isValid && !current.isStored }
    private func saveSettings() {
        guard !isSaving, canSave else { return }
        isSaving = true; saved = false
        Task {
            saved = await vm.saveSettings(current, title: title.trimmingCharacters(in: .whitespacesAndNewlines), reminder: reminder, description: details, supplementNames: supplementNames)
            isSaving = false
        }
    }
}

struct SupplementNameFields: View {
    static let examples = ["오메가3", "종합비타민", "유산균"]
    @Binding var names: [String]
    @State private var draft = ""
    private var cleanName: String { draft.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var canAdd: Bool { !cleanName.isEmpty && cleanName.count <= 80 && !cleanName.contains(where: \.isNewline) && names.count < 30 && !names.contains(cleanName) }

    var body: some View {
        ForEach(names, id: \.self) { name in
            HStack {
                Label(name, systemImage: "pills")
                Spacer()
                Button { names.removeAll { $0 == name } } label: { Image(systemName: "minus.circle").foregroundStyle(AriaTheme.rose).frame(width: 44, height: 44) }
                    .buttonStyle(.borderless).accessibilityLabel("\(name) 삭제")
            }
        }
        ForEach(Self.examples.filter { !names.contains($0) }, id: \.self) { name in
            Button { names.append(name) } label: { Label("\(name) 추가", systemImage: "plus.circle") }
                .disabled(names.count >= 30).accessibilityIdentifier("supplement-add-\(name)")
        }
        HStack {
            TextField("다른 영양제 이름", text: $draft).submitLabel(.done).onSubmit(addName)
                .accessibilityIdentifier("supplement-name")
            Button("추가", action: addName).disabled(!canAdd).buttonStyle(.borderless)
                .accessibilityIdentifier("supplement-add-custom")
        }
        Text("챙길 목록이에요. 오늘의 실천은 상세 화면에서 한 번 체크해요.").font(.caption).foregroundStyle(.secondary)
    }
    private func addName() { guard canAdd else { return }; names.append(cleanName); draft = "" }
}

private struct GoalSupplementsSheet: View {
    let goal: GoalItem
    @ObservedObject var vm: GoalsViewModel
    @Environment(\.dismiss) private var dismiss
    @State private var names: [String]
    @State private var isSaving = false

    init(goal: GoalItem, vm: GoalsViewModel) {
        self.goal = goal; self.vm = vm
        _names = State(initialValue: goal.supplementNames)
    }
    var body: some View {
        NavigationStack {
            Form {
                Section("챙길 영양제") { SupplementNameFields(names: $names) }
                if let error = vm.mutationError { Section { Text(error).foregroundStyle(AriaTheme.rose) } }
            }
            .disabled(isSaving).interactiveDismissDisabled(isSaving)
            .navigationTitle("챙길 영양제").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("취소") { dismiss() }.disabled(isSaving) }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("저장") {
                        isSaving = true
                        Task {
                            if await vm.saveSupplements(goal, names: names) { dismiss() }
                            isSaving = false
                        }
                    }.disabled(isSaving).accessibilityIdentifier("save-supplements")
                }
            }.tint(AriaTheme.mint)
        }.preferredColorScheme(.dark)
    }
}
