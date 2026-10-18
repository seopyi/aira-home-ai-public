import SwiftUI

enum GoalReminderClock {
    static let zone = TimeZone(identifier: "Asia/Seoul")!
    static func date(_ clock: String) -> Date {
        let numbers = clock.split(separator: ":").compactMap { Int($0) }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        return calendar.date(bySettingHour: numbers.first ?? 19, minute: numbers.count > 1 ? numbers[1] : 0, second: 0, of: Date()) ?? Date()
    }
    static func string(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = zone
        formatter.dateFormat = "HH:mm"
        return formatter.string(from: date)
    }
    static func nextLabel(_ value: String?) -> String {
        guard let value, let date = ScheduleClock.parse(value) else { return "확인 꺼짐" }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ko_KR")
        formatter.timeZone = zone
        formatter.dateFormat = "M월 d일 HH:mm"
        return "다음 확인: " + formatter.string(from: date)
    }
}

struct GoalDeliveryPicker: View {
    @Binding var selection: String
    var body: some View {
        Picker("확인 방법", selection: $selection) {
            Text("집에 있을 때 음성").tag("home_voice")
            Text("모바일에서 확인").tag("notification")
            Text("집 음성 + 모바일").tag("both")
        }
        Text(selection == "home_voice" ? "외출 중에는 기다렸다가 귀가 후 확인해요. 음성 확인은 오전 8시부터 밤 10시 사이에만 해요." : "모바일 목표 탭에서 확인할 수 있어요. 외출 중 집에서는 말하지 않아요.")
            .font(.system(size: 12)).foregroundColor(AriaTheme.textSecondary)
    }
}

struct GoalDetailSheet: View {
    let goal: GoalItem
    @ObservedObject var vm: GoalsViewModel
    @Environment(\.dismiss) private var dismiss
    @State private var enabled: Bool
    @State private var days: Int
    @State private var time: Date
    @State private var mode: String
    @State private var note = ""
    @State private var history: [[String: Any]] = []
    @State private var historyError: String?
    @State private var isSaving = false
    @State private var saved = false

    init(goal: GoalItem, vm: GoalsViewModel) {
        self.goal = goal; self.vm = vm
        _enabled = State(initialValue: goal.reminderEnabled)
        _days = State(initialValue: goal.reminderIntervalDays)
        _time = State(initialValue: GoalReminderClock.date(goal.preferredTime))
        _mode = State(initialValue: goal.reminderDeliveryMode)
    }
    private var current: GoalItem { vm.goals.first(where: { $0.id == goal.id }) ?? goal }

    var body: some View {
        NavigationStack {
            Form {
                Section("완료 조건") {
                    Text(goal.title).font(.headline)
                    if let description = goal.description, !description.isEmpty { Text(description).font(.subheadline) }
                    if let target = goal.targetLabel { Text(target).foregroundStyle(.secondary) }
                }
                Section("진행 확인") {
                    if current.isPaused { Text("잠시 멈춘 목표예요. 다시 시작하면 이 설정에 맞춰 확인해요.").font(.caption).foregroundStyle(.secondary) }
                    Toggle("ARIA가 주기적으로 확인하기", isOn: $enabled)
                        .accessibilityIdentifier("goal-reminder-enabled")
                    if enabled {
                        Stepper("\(days)일마다", value: $days, in: 1...30)
                            .accessibilityIdentifier("goal-reminder-interval")
                        DatePicker("확인 시각 · 한국 시간", selection: $time, displayedComponents: .hourAndMinute)
                            .environment(\.timeZone, GoalReminderClock.zone)
                        GoalDeliveryPicker(selection: $mode)
                    }
                    Text(current.isPaused ? "확인 잠시 멈춤" : GoalReminderClock.nextLabel(current.nextReminderAt)).font(.caption).foregroundStyle(.secondary)
                    Button {
                        isSaving = true; saved = false
                        Task {
                            saved = await vm.saveReminder(goal, enabled: enabled, days: days, time: GoalReminderClock.string(time), mode: mode)
                            isSaving = false
                        }
                    } label: {
                        if isSaving { ProgressView() } else { Text("진행 확인 설정 저장") }
                    }
                    .accessibilityIdentifier("save-goal-reminder")
                    if saved { Label("설정을 저장했어요", systemImage: "checkmark.circle").foregroundStyle(AriaTheme.mint) }
                }
                Section("오늘 진행은 어땠나요?") {
                    TextField("예: 인증 구조를 설계하고 테스트 3개를 확인했어요", text: $note, axis: .vertical)
                        .lineLimit(3...6).accessibilityIdentifier("goal-checkin-note")
                    Button("진행 내용 기록") { record(rest: false) }
                        .disabled(note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        .accessibilityIdentifier("record-goal-checkin")
                    Button("오늘은 쉬었어요") { record(rest: true) }
                    Text("직접 적은 내용만 기록해요. 공부한 시간이나 완료율을 자동으로 추측하지 않아요.").font(.caption).foregroundStyle(.secondary)
                }
                if let error = vm.mutationError { Section { Text(error).foregroundStyle(AriaTheme.rose) } }
                Section("최근 기록") {
                    if let historyError { Text(historyError).foregroundStyle(.secondary) }
                    else if history.isEmpty { Text("아직 진행 기록이 없어요.").foregroundStyle(.secondary) }
                    ForEach(Array(history.enumerated()), id: \.offset) { _, row in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(row["note"] as? String ?? "진행 상태 변경")
                            Text(String((row["created_at"] as? String ?? "").prefix(16)).replacingOccurrences(of: "T", with: " ")).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            }
            .disabled(isSaving)
            .tint(AriaTheme.mint)
            .navigationTitle("목표 · 진행 확인")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .topBarTrailing) { Button("닫기") { dismiss() } } }
            .task { await loadHistory() }
            .onChange(of: enabled) { _, _ in saved = false }
            .onChange(of: days) { _, _ in saved = false }
            .onChange(of: time) { _, _ in saved = false }
            .onChange(of: mode) { _, _ in saved = false }
        }
        .preferredColorScheme(.dark)
    }

    private func record(rest: Bool) {
        isSaving = true
        Task {
            let success = await vm.recordCheckin(goal, note: note.trimmingCharacters(in: .whitespacesAndNewlines), rest: rest)
            if success { note = ""; await loadHistory() }
            isSaving = false
        }
    }
    private func loadHistory() async {
        do { history = try await vm.checkinHistory(goal); historyError = nil }
        catch { historyError = "기록을 불러오지 못했어요. 다시 열어 주세요." }
    }
}
