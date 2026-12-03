import SwiftUI
import Combine

struct DayPlanItem: Decodable, Identifiable, Equatable {
    let id: String
    let title: String
    let plannedFor: String
    let completedAt: String?

    var checkLabel: String? {
        guard let completedAt, let stamp = ScheduleClock.parse(completedAt) else { return nil }
        let clock = GoalReminderClock.string(stamp)
        return GoalReminderClock.day(stamp) == plannedFor ? clock + " 체크" : GoalReminderClock.dayLabel(GoalReminderClock.day(stamp)) + " " + clock + " 체크"
    }
}

struct DayPlanEvent: Decodable, Identifiable {
    let id: String
    let title: String
    let startAt: String
}

struct DayPlanResponse: Decodable {
    let date: String
    let items: [DayPlanItem]
    let events: [DayPlanEvent]
    let wakeTime: String?
}

@MainActor
final class DailyPlanViewModel: ObservableObject {
    @Published var date = Date()
    @Published private(set) var snapshot: DayPlanResponse?
    @Published private(set) var busy = false
    @Published private(set) var loading = false
    @Published var error: String?
    private let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)
    private var revision = 0
    var day: String { GoalReminderClock.day(date) }
    var isFuture: Bool { day > GoalReminderClock.day(Date()) }

    func load() async {
        revision += 1
        let request = revision, key = day
        if snapshot?.date != key { snapshot = nil }
        loading = true
        defer { if revision == request { loading = false } }
        do {
            let value = try await api.dayPlan(date: key)
            guard revision == request, day == key, !Task.isCancelled else { return }
            snapshot = value; error = nil
        } catch {
            if revision == request, day == key, !Task.isCancelled { self.error = error.localizedDescription }
        }
    }

    func change(_ operation: () async throws -> Void) async -> Bool {
        guard !busy else { return false }
        busy = true; revision += 1; loading = false
        defer { busy = false }
        do {
            try await operation()
            await load()
            return true
        } catch { self.error = error.localizedDescription; return false }
    }

    func add(_ title: String, requestID: UUID) async -> Bool {
        await change { try await api.addDayPlanItem(date: day, title: title, requestID: requestID) }
    }
    func check(_ item: DayPlanItem) async { _ = await change { try await api.checkDayPlanItem(item.id) } }
    func delete(_ item: DayPlanItem) async { _ = await change { try await api.deleteDayPlanItem(item.id) } }
    func saveWake(enabled: Bool, time: String) async -> Bool {
        await change { try await api.saveDayPlanWake(date: day, enabled: enabled, time: time) }
    }
}

struct DailyPlanSection: View {
    var isActive: Bool
    @StateObject private var vm = DailyPlanViewModel()
    @State private var draft = ""
    @State private var requestID = UUID()
    @State private var showingWake = false
    @Environment(\.scenePhase) private var scenePhase
    private let timer = Timer.publish(every: 15, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            AriaSectionHeading(title: "하루 할 일")
            HStack {
                Button("오늘") { vm.date = Date() }.frame(minHeight: 44)
                Button("내일") { vm.date = GoalReminderClock.calendar.date(byAdding: .day, value: 1, to: Date()) ?? Date() }.frame(minHeight: 44)
                Spacer()
                DatePicker("날짜", selection: $vm.date, displayedComponents: .date).labelsHidden()
                    .environment(\.timeZone, GoalReminderClock.zone)
                    .environment(\.locale, Locale(identifier: "ko_KR"))
            }.font(.subheadline).disabled(vm.busy)
            Text(GoalReminderClock.dayLabel(vm.day) + " · 내가 정한 할 일")
                .font(.headline).accessibilityIdentifier("day-plan-date")
            Text("시간표 없이 적어두세요. 아침에는 이 목록부터 알려드려요.")
                .font(.caption).foregroundStyle(AriaTheme.textSecondary)
            if vm.loading && vm.snapshot == nil { ProgressView() }
            if let snapshot = vm.snapshot {
                if snapshot.items.isEmpty {
                    Text("아직 적어둔 할 일이 없어요.").font(.subheadline).foregroundStyle(AriaTheme.textSecondary)
                }
                ForEach(snapshot.items) { item in
                    HStack(spacing: 12) {
                        Button { Task { await vm.check(item) } } label: {
                            Image(systemName: item.completedAt == nil ? "circle" : "checkmark.circle.fill")
                                .font(.system(size: 24)).frame(width: 44, height: 44)
                        }.disabled(vm.busy || vm.isFuture || item.completedAt != nil)
                            .accessibilityLabel(item.title + " 했어요")
                            .accessibilityIdentifier("day-plan-check-" + item.id)
                        VStack(alignment: .leading, spacing: 4) {
                            Text(item.title).font(.subheadline).foregroundStyle(AriaTheme.textPrimary)
                            if let label = item.checkLabel { Text(label).font(.caption).foregroundStyle(AriaTheme.mint) }
                        }
                        Spacer(minLength: 0)
                        Menu {
                            Button("삭제", role: .destructive) { Task { await vm.delete(item) } }
                        } label: { Image(systemName: "ellipsis").frame(width: 44, height: 44) }
                        .disabled(vm.busy).accessibilityLabel(item.title + " 더 보기")
                    }
                }
                if !snapshot.events.isEmpty {
                    DisclosureGroup("함께 확인할 약속 · \(snapshot.events.count)개") {
                        ForEach(snapshot.events) { event in
                            Text((DayDataTools.shortTime(event.startAt) ?? "") + " " + event.title)
                                .font(.caption).foregroundStyle(AriaTheme.textSecondary).padding(.vertical, 4)
                        }
                    }.font(.subheadline)
                }
                if vm.day >= GoalReminderClock.day(Date()) {
                    Button {
                        showingWake = true
                    } label: {
                        Label(snapshot.wakeTime.map { $0 + " 기상 · 할 일 브리핑" } ?? "기상 시각과 아침 브리핑 정하기", systemImage: "sun.max")
                            .font(.subheadline).frame(minHeight: 44)
                    }.disabled(vm.busy).accessibilityIdentifier("day-plan-wake")
                }
            }
            HStack(alignment: .bottom, spacing: 8) {
                TextField("예: 책 반납하기", text: $draft, axis: .vertical)
                    .lineLimit(1...4).font(.subheadline).accessibilityIdentifier("day-plan-draft")
                    .onChange(of: draft) { _, _ in requestID = UUID() }
                Button("추가") {
                    let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
                    Task { if await vm.add(text, requestID: requestID) { draft = "" } }
                }.disabled(vm.busy || draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || draft.count > 200 || vm.snapshot == nil)
                    .accessibilityIdentifier("day-plan-add").frame(minHeight: 44)
            }.disabled(vm.busy)
            if let error = vm.error {
                Text(error).font(.caption).foregroundStyle(AriaTheme.rose)
                Button("다시 불러오기") { Task { await vm.load() } }.disabled(vm.busy)
            }
        }
        .padding(18).ariaSurface().tint(AriaTheme.mint)
        .task(id: vm.day) { await vm.load() }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            if !vm.busy { Task { await vm.load() } }
        }
        .onReceive(timer) { _ in if isActive && scenePhase == .active && !vm.busy && !vm.loading { Task { await vm.load() } } }
        .onChange(of: isActive) { _, active in if active { Task { await vm.load() } } }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { Task { await vm.load() } } }
        .sheet(isPresented: $showingWake) { DayPlanWakeSheet(vm: vm) }
    }
}

struct DayPlanWakeSheet: View {
    @ObservedObject var vm: DailyPlanViewModel
    @Environment(\.dismiss) private var dismiss
    @State private var enabled: Bool
    @State private var time: Date

    init(vm: DailyPlanViewModel) {
        self.vm = vm
        _enabled = State(initialValue: vm.snapshot?.wakeTime != nil)
        _time = State(initialValue: GoalReminderClock.date(vm.snapshot?.wakeTime ?? "07:00"))
    }
    var body: some View {
        NavigationStack {
            Form {
                Section(GoalReminderClock.dayLabel(vm.day)) {
                    Toggle("깨우면서 오늘 할 일 알려주기", isOn: $enabled)
                    if enabled { DatePicker("기상 시각", selection: $time, displayedComponents: .hourAndMinute).environment(\.timeZone, GoalReminderClock.zone).environment(\.locale, Locale(identifier: "ko_KR")) }
                    Text("집에서는 아리아 음성, 외출 중에는 휴대폰 알림으로 안내해요. 이 날짜에만 적용돼요.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let error = vm.error { Text(error).foregroundStyle(AriaTheme.rose) }
            }.navigationTitle("아침 준비").navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button("취소") { dismiss() }.disabled(vm.busy) }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("저장") { Task { if await vm.saveWake(enabled: enabled, time: GoalReminderClock.string(time)) { dismiss() } } }.disabled(vm.busy)
                    }
                }
        }.preferredColorScheme(.dark).tint(AriaTheme.mint)
    }
}
