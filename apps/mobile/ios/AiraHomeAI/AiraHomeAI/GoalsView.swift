import SwiftUI
import Combine

struct GoalPracticeDay: Decodable, Identifiable, Equatable {
    let date: String
    let status: String
    let note: String?
    var checkedAt: String? = nil
    var performedAt: String? = nil
    var id: String { date }
}

struct GoalPracticeSummary: Decodable, Equatable {
    let today: String
    let month: String
    let monthDays: Int
    let totalDays: Int
    let lastPracticedOn: String?
    let todayStatus: String?
    let todayNote: String?
    var todayCheckedAt: String? = nil
    var todayPerformedAt: String? = nil
    let days: [GoalPracticeDay]
    let encouragement: String
}

struct GoalItem: Identifiable, Equatable {
    let id: String
    let title: String
    let description: String
    let supplementNames: [String]
    let sourceRef: String?
    let createdAt: String?
    let startsOn: String?
    let endsOn: String?
    let reminderKind: String
    let status: String
    let reminderEnabled: Bool
    let reminderIntervalDays: Int
    let preferredTime: String
    let reminderDeliveryMode: String
    let reminderWeekdays: [Int]
    let nextReminderAt: String?
    let pendingCheckinAt: String?
    let summary: GoalPracticeSummary?

    var isPaused: Bool { status == "paused" }
    var isCompleted: Bool { status == "completed" }
    var isStored: Bool { isCompleted || status == "archived" }
    var practicedToday: Bool { summary?.todayStatus == "practice" }
    var restedToday: Bool { summary?.todayStatus == "rest" }
    var checkinLabel: String {
        if sourceRef == "daily-check:wake", practicedToday,
           let actual = summary?.todayPerformedAt.flatMap({ ScheduleClock.parse($0) }) {
            return GoalReminderClock.string(actual) + " 기상 · 오늘 실천 완료"
        }
        let status = practicedToday ? "오늘 실천 완료" : restedToday ? "오늘은 쉬기" : ""
        guard let time = summary?.todayCheckedAt.flatMap({ ScheduleClock.parse($0) }) else { return status }
        return status + " · " + GoalReminderClock.string(time) + " 체크"
    }
    var isLifestylePlan: Bool { sourceRef?.hasPrefix("lifestyle-reset-") == true }
    var isSupplementCheck: Bool { sourceRef == "daily-check:supplements" || title.contains("영양제") || !supplementNames.isEmpty }
    var planID: String? { isLifestylePlan ? sourceRef?.components(separatedBy: ":").first : nil }
    var canRecordToday: Bool {
        let today = summary?.today ?? GoalReminderClock.day(Date())
        return !isStored && (startsOn == nil || startsOn! <= today) && (endsOn == nil || endsOn! >= today)
    }
    var periodLabel: String? {
        guard let startsOn, let endsOn else { return nil }
        return GoalReminderClock.dayLabel(startsOn) + " ~ " + GoalReminderClock.dayLabel(endsOn)
    }
    var reminderLabel: String {
        if isPaused { return "잠시 쉬는 중" }
        if !reminderEnabled { return "알림 꺼짐" }
        let rhythm: String
        if reminderWeekdays.count == 7 { rhythm = "매일" }
        else if reminderWeekdays == [0, 1, 2, 3, 4] { rhythm = "평일" }
        else if reminderWeekdays.isEmpty { rhythm = "\(reminderIntervalDays)일 간격" }
        else { rhythm = reminderWeekdays.map { GoalReminderDraft.dayNames[$0] }.joined(separator: "·") }
        return "\(rhythm) \(preferredTime)"
    }

    init?(row: [String: Any]) {
        guard let id = row["id"] as? String, let title = row["title"] as? String else { return nil }
        self.id = id; self.title = title
        description = row["description"] as? String ?? ""
        supplementNames = row["supplement_names"] as? [String] ?? []
        sourceRef = row["source_ref"] as? String
        createdAt = row["created_at"] as? String
        startsOn = row["starts_on"] as? String
        endsOn = row["ends_on"] as? String
        reminderKind = row["reminder_kind"] as? String ?? "gentle"
        status = row["status"] as? String ?? "active"
        reminderEnabled = (row["reminder_enabled"] as? NSNumber)?.boolValue ?? false
        reminderIntervalDays = row["reminder_interval_days"] as? Int ?? 3
        preferredTime = row["preferred_time"] as? String ?? "19:00"
        reminderDeliveryMode = row["reminder_delivery_mode"] as? String ?? "notification"
        reminderWeekdays = (row["reminder_weekdays"] as? [Int] ?? []).filter { (0...6).contains($0) }.sorted()
        nextReminderAt = row["next_reminder_at"] as? String
        pendingCheckinAt = row["pending_checkin_at"] as? String
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        if let value = row["practice_summary"] as? [String: Any], let data = try? JSONSerialization.data(withJSONObject: value) {
            summary = try? decoder.decode(GoalPracticeSummary.self, from: data)
        } else { summary = nil }
    }
}

@MainActor
final class GoalsViewModel: ObservableObject {
    enum LoadState { case loading, ready, error(String) }
    @Published private(set) var goals: [GoalItem] = []
    @Published private(set) var loadState: LoadState = .loading
    @Published private(set) var mutatingIds: Set<String> = []
    @Published private(set) var isCreating = false
    @Published var mutationError: String?
    @Published var encouragement: String?
    var activeGoals: [GoalItem] { goals.filter { $0.status == "active" } }
    var pausedGoals: [GoalItem] { goals.filter(\.isPaused) }
    var storedGoals: [GoalItem] { goals.filter(\.isStored) }
    var lifestyleGoals: [GoalItem] { activeGoals.filter(\.isLifestylePlan).sorted { $0.preferredTime < $1.preferredTime } }
    var planGroups: [GoalPlanGroup] { GoalPlanGroup.groups(from: goals) }
    var standaloneGoals: [GoalItem] { goals.filter { $0.planID == nil } }
    private let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)
    private var isLoading = false
    private var reloadAfterCurrent = false
    private var revision = 0

    func load(quiet: Bool = false) async {
        guard mutatingIds.isEmpty, !isCreating else { return }
        guard !isLoading else { revision += 1; reloadAfterCurrent = true; return }
        isLoading = true
        defer {
            isLoading = false
            if reloadAfterCurrent {
                reloadAfterCurrent = false
                Task { await load(quiet: true) }
            }
        }
        if !quiet && goals.isEmpty { loadState = .loading }
        let startingRevision = revision
        do {
            let rows = try await api.listGoals(includeArchived: true)
            guard startingRevision == revision, !Task.isCancelled else { return }
            goals = rows.compactMap(GoalItem.init(row:)); loadState = .ready
            encouragement = nil
        } catch {
            guard startingRevision == revision, !Task.isCancelled else { return }
            if !quiet { loadState = .error(error.localizedDescription) }
        }
    }

    func create(title: String, reminder: GoalReminderDraft, description: String = "", plan: GoalPlanGroup? = nil, supplementNames: [String] = []) async -> Bool {
        guard !isCreating else { return false }
        isCreating = true; revision += 1
        defer { isCreating = false }
        var body = reminder.body
        body["title"] = title; body["source"] = "ios"; body["user_id"] = api.userId
        body["description"] = description
        body["supplement_names"] = supplementNames
        if let plan {
            body["source_ref"] = plan.id + ":" + UUID().uuidString
            body["starts_on"] = plan.startsOn
            body["ends_on"] = plan.endsOn
        }
        do {
            let row = try await api.createGoal(body)
            guard let item = GoalItem(row: row) else { throw URLError(.cannotParseResponse) }
            goals.insert(item, at: 0); loadState = .ready; mutationError = nil
            return true
        } catch { mutationError = error.localizedDescription; return false }
    }

    private func update(_ goal: GoalItem, operation: () async throws -> [String: Any]) async -> Bool {
        guard !mutatingIds.contains(goal.id) else { return false }
        mutatingIds.insert(goal.id); revision += 1
        defer { mutatingIds.remove(goal.id) }
        do {
            let row = try await operation()
            guard let item = GoalItem(row: row), let index = goals.firstIndex(where: { $0.id == item.id }) else { throw URLError(.cannotParseResponse) }
            goals[index] = item; mutationError = nil
            return true
        } catch { mutationError = error.localizedDescription; return false }
    }

    func saveSettings(_ goal: GoalItem, title: String, reminder: GoalReminderDraft, description: String? = nil, supplementNames: [String]? = nil) async -> Bool {
        var body = reminder.body; body["title"] = title
        if let description { body["description"] = description }
        if let supplementNames { body["supplement_names"] = supplementNames }
        return await update(goal) { try await api.updateGoal(goal.id, body: body) }
    }

    func saveSupplements(_ goal: GoalItem, names: [String]) async -> Bool {
        await update(goal) { try await api.updateGoal(goal.id, body: ["supplement_names": names]) }
    }

    func recordCheckin(_ goal: GoalItem, note: String? = nil, rest: Bool) async -> Bool {
        let result = await update(goal) {
            try await api.goalCheckin(goal.id, note: note, eventType: rest ? "rest" : "practice")
        }
        if result {
            encouragement = goals.first(where: { $0.id == goal.id })?.summary?.encouragement
            AriaHaptics.success()
        }
        return result
    }

    func checkinHistory(_ goal: GoalItem) async throws -> [[String: Any]] { try await api.goalCheckins(goal.id) }

    func togglePause(_ goal: GoalItem) async {
        _ = await update(goal) { try await api.updateGoal(goal.id, body: ["status": goal.isPaused ? "active" : "paused"]) }
    }

    func archive(_ goal: GoalItem) async {
        _ = await update(goal) { try await api.updateGoal(goal.id, body: ["status": "archived", "reminder_enabled": false]) }
    }
}

struct GoalsView: View {
    var isActive = true
    @StateObject private var vm = GoalsViewModel()
    @State private var showingCreate = false
    @State private var openedPlan: GoalPlanGroup?
    @Environment(\.scenePhase) private var scenePhase
    private let refreshTimer = Timer.publish(every: 15, on: .main, in: .common).autoconnect()

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    AriaWordmark()
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("LITTLE BY LITTLE").font(AriaTheme.mono(10)).tracking(2).foregroundStyle(AriaTheme.gold)
                            Text("오늘 챙길 것").font(AriaTheme.editorial(31)).foregroundStyle(AriaTheme.textPrimary)
                            Text("내일 할 일은 미리 적고, 했을 때 가볍게 체크해요.").font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                        }
                        Spacer(minLength: 8)
                        Button { showingCreate = true } label: {
                            Image(systemName: "plus").font(.system(size: 19, weight: .regular)).foregroundStyle(AriaTheme.mint)
                                .frame(width: 44, height: 44)
                                .background(Circle().fill(AriaTheme.mint.opacity(0.08)))
                                .overlay(Circle().strokeBorder(AriaTheme.mint.opacity(0.5)))
                        }.accessibilityLabel("새 실천 추가")
                    }
                    if let message = vm.encouragement {
                        Label(message, systemImage: "sparkles").font(.system(size: 13)).foregroundStyle(AriaTheme.mint)
                            .accessibilityIdentifier("practice-encouragement")
                    }
                    if let error = vm.mutationError { Text(error).font(.caption).foregroundStyle(AriaTheme.rose) }
                    DailyPlanSection(isActive: isActive)
                    content
                    Label("하루 쉬어도 쌓아온 날들은 그대로예요.", systemImage: "moon.fill").font(AriaTheme.caption()).foregroundStyle(AriaTheme.gold)
                }.padding(AriaTheme.pageInset).padding(.bottom, 12)
            }.refreshable { await vm.load() }
        }
        .task { await vm.load() }
        .onChange(of: isActive) { _, active in if active { Task { await vm.load(quiet: true) } } }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { Task { await vm.load(quiet: true) } } }
        .onReceive(refreshTimer) { _ in if scenePhase == .active && isActive { Task { await vm.load(quiet: true) } } }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            Task { await vm.load(quiet: true) }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaOpenDestination)) { notification in
            if notification.object as? String == "open_goals" {
                if let error = notification.userInfo?["error"] as? String { vm.mutationError = error }
                Task { await vm.load(quiet: true) }
            }
        }
        .sheet(isPresented: $showingCreate) { GoalCreateSheet(vm: vm) }
        .sheet(item: $openedPlan) { plan in LifestylePlanSheet(groupID: plan.id, vm: vm) }
    }

    @ViewBuilder private var content: some View {
        switch vm.loadState {
        case .loading: LoadingRow().frame(maxWidth: .infinity).padding(.vertical, 40)
        case .error(let message): ErrorRow(message: message)
        case .ready:
            if vm.goals.isEmpty {
                VStack(alignment: .leading, spacing: 16) {
                    Text("가볍게 챙길 생활 체크").font(.headline)
                    Text("기상, 영양제처럼 매일 확인할 것만 넣어두세요.").font(.subheadline).foregroundStyle(AriaTheme.textSecondary)
                    Button("생활 체크 추가하기") { showingCreate = true }.tint(AriaTheme.mint)
                }.padding(.vertical, 30)
            }
            ForEach(vm.planGroups.filter { $0.goals.contains { !$0.isStored } }) { group in
                LifestylePlanCard(group: group) { openedPlan = group }
            }
            goalSection("생활 체크", goals: vm.standaloneGoals.filter { $0.status == "active" })
            goalSection("잠시 쉬는 중", goals: vm.standaloneGoals.filter(\.isPaused))
            let stored = vm.goals.filter(\.isStored)
            if !stored.isEmpty {
                DisclosureGroup("보관한 이전 실천 · \(stored.count)") {
                    Text("예전에 보관했거나 완료한 계획이에요. 현재 생활 계획과 별개이며 알림은 울리지 않아요.")
                        .font(.caption).padding(.vertical, 8)
                    ForEach(stored) { GoalCard(goal: $0, vm: vm) }.padding(.top, 12)
                }.font(.subheadline).foregroundStyle(AriaTheme.textSecondary).tint(AriaTheme.mint)
            }
        }
    }

    @ViewBuilder private func goalSection(_ title: String, goals: [GoalItem]) -> some View {
        if !goals.isEmpty {
            VStack(alignment: .leading, spacing: 14) {
                AriaSectionHeading(title: title)
                ForEach(goals) { GoalCard(goal: $0, vm: vm) }
            }
        }
    }
}

private struct GoalCard: View {
    let goal: GoalItem
    @ObservedObject var vm: GoalsViewModel
    @State private var showDetails = false
    @State private var showArchive = false
    private var busy: Bool { vm.mutatingIds.contains(goal.id) }

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            HStack {
                Text(goal.title).font(.system(size: 19, weight: .semibold)).foregroundStyle(AriaTheme.textPrimary)
                Spacer()
                if busy { ProgressView().tint(AriaTheme.mint) }
                else {
                    Menu {
                        Button("기록과 설정 보기") { showDetails = true }
                        if !goal.isStored {
                            Button(goal.isPaused ? "다시 시작" : "잠시 쉬어가기") { Task { await vm.togglePause(goal) } }
                            Button("실천 보관하기") { showArchive = true }
                        }
                    } label: { Image(systemName: "ellipsis").frame(width: 44, height: 44).foregroundStyle(AriaTheme.textSecondary) }
                    .accessibilityLabel("\(goal.title) 더 보기")
                }
            }
            if goal.summary != nil {
                if goal.practicedToday || goal.restedToday {
                    Label(goal.checkinLabel, systemImage: goal.practicedToday ? "checkmark.circle.fill" : "moon")
                        .font(.system(size: 12)).foregroundStyle(goal.practicedToday ? AriaTheme.mint : AriaTheme.gold)
                }
            } else { Text("기록 정보를 불러올 수 없어요. 서버 연결을 확인해 주세요.").font(.caption).foregroundStyle(AriaTheme.textSecondary) }
            if let period = goal.periodLabel { Text(period).font(.caption).foregroundStyle(AriaTheme.gold) }
            if !goal.canRecordToday && !goal.isStored { Text("계획 기간에 실천을 기록할 수 있어요.").font(.caption).foregroundStyle(AriaTheme.textSecondary) }
            if goal.canRecordToday && !goal.isPaused {
                HStack(spacing: 10) {
                    Button(goal.practicedToday ? "오늘 기록 보기" : "오늘 했어요") {
                        if goal.practicedToday { showDetails = true }
                        else { Task { _ = await vm.recordCheckin(goal, rest: false) } }
                    }.buttonStyle(AriaPillButtonStyle(prominent: !goal.practicedToday))
                        .accessibilityIdentifier("practice-done-\(goal.id)")
                    if !goal.practicedToday && !goal.restedToday {
                        Button("오늘은 쉬기") { Task { _ = await vm.recordCheckin(goal, rest: true) } }
                            .buttonStyle(AriaPillButtonStyle())
                            .accessibilityIdentifier("practice-rest-\(goal.id)")
                    }
                }.font(.system(size: 13, weight: .semibold)).disabled(busy)
            }
            Rectangle().fill(AriaTheme.hairline).frame(height: 1)
            HStack {
                if !goal.isStored {
                    Label(goal.reminderLabel, systemImage: goal.reminderEnabled && !goal.isPaused ? "bell" : "bell.slash")
                        .font(.system(size: 10)).foregroundStyle(AriaTheme.textDim)
                }
                Spacer()
                Button(goal.pendingCheckinAt != nil && !goal.practicedToday && !goal.restedToday ? "오늘 해보셨나요?" : "세부 계획 · 기록 보기") { showDetails = true }
                    .font(.system(size: 12)).foregroundStyle(AriaTheme.mint)
                    .accessibilityIdentifier("goal-details-\(goal.id)")
            }
        }
        .padding(18).ariaSurface()
        .confirmationDialog("이 실천을 보관할까요? 기록은 남아 있어요.", isPresented: $showArchive) {
            Button("보관하기") { Task { await vm.archive(goal) } }
        }
        .sheet(isPresented: $showDetails) { GoalDetailSheet(goal: goal, vm: vm) }
    }
}

struct GoalCreateSheet: View {
    @ObservedObject var vm: GoalsViewModel
    var plan: GoalPlanGroup? = nil
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    @State private var details = ""
    @State private var supplementNames: [String] = []
    @State private var reminder = GoalReminderDraft()
    private var cleanTitle: String { title.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("예: 영양제 챙기기", text: $title).accessibilityIdentifier("practice-title")
                    Text("매일 가볍게 확인할 것만 적어 주세요. 알림은 선택이에요.").font(.caption).foregroundStyle(.secondary)
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack {
                            ForEach(["기상", "영양제 챙기기", "도서관 가기"], id: \.self) { example in
                                Button(example) { title = example }.buttonStyle(.bordered).font(.caption)
                            }
                        }
                    }
                } header: { Text("내가 꾸준히 하고 싶은 일") }
                if cleanTitle.contains("영양제") || !supplementNames.isEmpty {
                    Section("챙길 영양제") { SupplementNameFields(names: $supplementNames) }
                }
                Section("세부 내용 · 선택") { TextEditor(text: $details).frame(minHeight: 120).accessibilityIdentifier("practice-description") }
                Section("가볍게 상기하기") { GoalReminderFields(draft: $reminder) }
                if let error = vm.mutationError { Section { Text(error).foregroundStyle(AriaTheme.rose) } }
                Section {
                    Button {
                        save()
                    } label: {
                        HStack { Spacer(); if vm.isCreating { ProgressView() } else { Text("실천 등록하기") }; Spacer() }
                    }.disabled(cleanTitle.isEmpty || vm.isCreating || !reminder.isValid)
                        .accessibilityIdentifier("save-practice")
                }
            }
            .disabled(vm.isCreating)
            .interactiveDismissDisabled(vm.isCreating)
            .navigationTitle(plan == nil ? "새로운 작은 실천" : "목표 안에 실천 추가").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("등록") { save() }.disabled(cleanTitle.isEmpty || vm.isCreating || !reminder.isValid)
                        .accessibilityIdentifier("save-practice-toolbar")
                }
                ToolbarItem(placement: .topBarTrailing) { Button("닫기") { dismiss() } }
            }
            .tint(AriaTheme.mint)
        }.preferredColorScheme(.dark)
    }
    private func save() {
        Task { if await vm.create(title: cleanTitle, reminder: reminder, description: details, plan: plan, supplementNames: supplementNames) { dismiss() } }
    }
}
