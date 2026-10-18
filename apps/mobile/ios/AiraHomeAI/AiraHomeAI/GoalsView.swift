import SwiftUI
import Combine

struct GoalItem: Identifiable, Equatable {
    let id: String
    let title: String
    let description: String?
    let source: String
    let targetAt: String?
    let status: String
    let progress: Int
    let reminderEnabled: Bool
    let reminderIntervalDays: Int
    let preferredTime: String
    let reminderDeliveryMode: String
    let nextReminderAt: String?
    let pendingCheckinAt: String?

    var isPaused: Bool { status == "paused" }
    var isCompleted: Bool { status == "completed" }

    var sourceLabel: String {
        switch source {
        case "website": return "WEB"
        case "obsidian": return "OBSIDIAN"
        case "ios": return "APP"
        case "conversation": return "VOICE"
        default: return "ARIA"
        }
    }

    var targetLabel: String? {
        guard let targetAt, targetAt.count >= 10 else { return nil }
        return "목표일 \(String(targetAt.prefix(10)).replacingOccurrences(of: "-", with: "."))"
    }

    var reminderLabel: String {
        if isPaused { return "잠시 멈춤" }
        if !reminderEnabled { return "상기 꺼짐" }
        return "\(reminderIntervalDays)일마다 \(preferredTime)"
    }

    init?(row: [String: Any]) {
        guard let id = row["id"] as? String,
              let title = row["title"] as? String else { return nil }
        self.id = id
        self.title = title
        description = row["description"] as? String
        source = row["source"] as? String ?? "api"
        targetAt = row["target_at"] as? String
        status = row["status"] as? String ?? "active"
        progress = Self.intValue(row["progress_percent"])
        reminderEnabled = Self.intValue(row["reminder_enabled"]) == 1
        reminderIntervalDays = max(1, Self.intValue(row["reminder_interval_days"], fallback: 3))
        preferredTime = row["preferred_time"] as? String ?? "19:00"
        reminderDeliveryMode = row["reminder_delivery_mode"] as? String ?? "notification"
        nextReminderAt = row["next_reminder_at"] as? String
        pendingCheckinAt = row["pending_checkin_at"] as? String
    }

    private static func intValue(_ value: Any?, fallback: Int = 0) -> Int {
        if let value = value as? Int { return value }
        if let value = value as? NSNumber { return value.intValue }
        if let value = value as? String, let parsed = Int(value) { return parsed }
        return fallback
    }
}

@MainActor
final class GoalsViewModel: ObservableObject {
    enum LoadState { case loading, ready, error(String) }

    @Published private(set) var goals: [GoalItem] = []
    @Published private(set) var loadState: LoadState = .loading
    @Published private(set) var mutatingIds: Set<String> = []
    @Published var mutationError: String?

    var currentGoals: [GoalItem] { goals.filter { !$0.isCompleted } }
    var completedGoals: [GoalItem] { goals.filter(\.isCompleted) }

    private let api: AriaAPI

    init() { api = AriaAPI(baseUrl: AppSettings.shared.serverUrl) }
    private var isLoading = false
    private var revision = 0

    func load(quiet: Bool = false) {
        guard !isLoading, mutatingIds.isEmpty else { return }
        isLoading = true
        if !quiet { loadState = .loading }
        let startingRevision = revision
        Task {
            defer { isLoading = false }
            do {
                let rows = try await api.listGoals()
                guard startingRevision == revision else { return }
                goals = rows.compactMap(GoalItem.init(row:))
                loadState = .ready
                if !quiet { mutationError = nil }
            } catch {
                if !quiet { loadState = .error(error.localizedDescription) }
            }
        }
    }

    func create(
        title: String,
        targetAt: String?,
        reminderEnabled: Bool,
        intervalDays: Int,
        preferredTime: String,
        deliveryMode: String = "home_voice",
        onDone: @escaping (Bool) -> Void
    ) {
        revision += 1
        var body: [String: Any] = [
            "title": title,
            "source": "ios",
            "user_id": api.userId,
            "reminder_enabled": reminderEnabled,
            "reminder_interval_days": intervalDays,
            "preferred_time": preferredTime,
            "reminder_delivery_mode": deliveryMode,
        ]
        if let targetAt { body["target_at"] = targetAt }

        Task {
            do {
                _ = try await api.createGoal(body)
                await reloadAfterMutation()
                onDone(true)
            } catch {
                mutationError = error.localizedDescription
                onDone(false)
            }
        }
    }

    func setProgress(_ goal: GoalItem, progress: Int) {
        mutate(goal) {
            try await self.api.updateGoal(goal.id, body: ["progress_percent": progress])
        }
    }

    func saveReminder(_ goal: GoalItem, enabled: Bool, days: Int, time: String, mode: String) async -> Bool {
        guard !mutatingIds.contains(goal.id) else { return false }
        mutatingIds.insert(goal.id)
        revision += 1
        defer { mutatingIds.remove(goal.id) }
        do {
            let row = try await api.updateGoal(goal.id, body: ["reminder_enabled": enabled, "reminder_interval_days": days, "preferred_time": time, "reminder_delivery_mode": mode])
            if let item = GoalItem(row: row), let index = goals.firstIndex(where: { $0.id == item.id }) { goals[index] = item }
            mutationError = nil
            return true
        } catch { mutationError = error.localizedDescription; return false }
    }

    func recordCheckin(_ goal: GoalItem, note: String, rest: Bool) async -> Bool {
        guard !mutatingIds.contains(goal.id) else { return false }
        mutatingIds.insert(goal.id)
        revision += 1
        defer { mutatingIds.remove(goal.id) }
        do {
            let row = try await api.goalCheckin(goal.id, note: rest ? "오늘은 쉬었어요." : note, eventType: rest ? "rest" : "checkin")
            if let item = GoalItem(row: row), let index = goals.firstIndex(where: { $0.id == item.id }) { goals[index] = item }
            mutationError = nil
            return true
        } catch { mutationError = error.localizedDescription; return false }
    }

    func checkinHistory(_ goal: GoalItem) async throws -> [[String: Any]] {
        try await api.goalCheckins(goal.id)
    }

    func toggleReminder(_ goal: GoalItem) {
        mutate(goal) {
            try await self.api.updateGoal(goal.id, body: ["reminder_enabled": !goal.reminderEnabled])
        }
    }

    func togglePause(_ goal: GoalItem) {
        mutate(goal) {
            try await self.api.updateGoal(goal.id, body: ["status": goal.isPaused ? "active" : "paused"])
        }
    }

    func complete(_ goal: GoalItem) {
        mutate(goal) { try await self.api.completeGoal(goal.id) }
    }

    func archive(_ goal: GoalItem) {
        mutate(goal) { try await self.api.archiveGoal(goal.id) }
    }

    private func mutate(
        _ goal: GoalItem,
        operation: @escaping () async throws -> [String: Any]
    ) {
        guard !mutatingIds.contains(goal.id) else { return }
        mutatingIds.insert(goal.id)
        Task {
            revision += 1
            defer { mutatingIds.remove(goal.id) }
            do {
                _ = try await operation()
                await reloadAfterMutation()
            } catch {
                mutationError = error.localizedDescription
            }
        }
    }

    private func reloadAfterMutation() async {
        do {
            let rows = try await api.listGoals()
            goals = rows.compactMap(GoalItem.init(row:))
            loadState = .ready
            mutationError = nil
        } catch {
            mutationError = error.localizedDescription
        }
    }
}

struct GoalsView: View {
    var isActive = true
    @StateObject private var vm = GoalsViewModel()
    @State private var showingCreate = false
    @Environment(\.scenePhase) private var scenePhase
    private let refreshTimer = Timer.publish(every: 5, on: .main, in: .common).autoconnect()

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    goalsHeader
                    trustStatement
                        .padding(.horizontal, 22)
                        .padding(.top, 12)

                    if let error = vm.mutationError {
                        Text(error)
                            .font(AriaTheme.caption())
                            .foregroundColor(AriaTheme.rose)
                            .padding(14)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(RoundedRectangle(cornerRadius: 14).fill(AriaTheme.rose.opacity(0.08)))
                            .padding(.horizontal, 22)
                            .padding(.top, 14)
                    }

                    content
                        .padding(.horizontal, 22)
                        .padding(.top, 24)

                    Spacer().frame(height: 112)
                }
            }
            .refreshable { vm.load() }
        }
        .onAppear { vm.load() }
        .onChange(of: isActive) { _, active in if active { vm.load(quiet: true) } }
        .onReceive(refreshTimer) { _ in if scenePhase == .active && isActive { vm.load(quiet: true) } }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { vm.load(quiet: true) } }
        .sheet(isPresented: $showingCreate) {
            GoalCreateSheet(vm: vm, isPresented: $showingCreate)
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
    }

    private var goalsHeader: some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 6) {
                Text("MY DIRECTION")
                    .font(AriaTheme.mono(10, weight: .semibold))
                    .tracking(2.2)
                    .foregroundColor(AriaTheme.gold)
                Text("내가 정한 목표")
                    .font(AriaTheme.editorial(32))
                    .foregroundColor(AriaTheme.textPrimary)
                Text("밀어붙이지 않고, 부탁한 만큼만 함께 챙겨요.")
                    .font(AriaTheme.caption())
                    .foregroundColor(AriaTheme.textSecondary)
            }
            Spacer()
            Button(action: { showingCreate = true }) {
                Image(systemName: "plus")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundColor(.black)
                    .frame(width: 42, height: 42)
                    .background(Circle().fill(AriaTheme.mint))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("새 목표 추가")
        }
        .padding(.horizontal, 22)
        .padding(.top, 22)
    }

    private var trustStatement: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "hand.raised.fill")
                .foregroundColor(AriaTheme.mint)
                .font(.system(size: 13))
            Text("ARIA는 이 목록에 직접 등록했거나 ‘챙겨줘’라고 한 목표만 상기해요. 언제든 끄거나 잠시 멈출 수 있어요.")
                .font(.system(size: 12))
                .foregroundColor(AriaTheme.textSecondary)
                .lineSpacing(4)
        }
        .padding(15)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.mint.opacity(0.07))
                .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(AriaTheme.mint.opacity(0.14)))
        )
    }

    @ViewBuilder
    private var content: some View {
        switch vm.loadState {
        case .loading:
            LoadingRow().frame(maxWidth: .infinity).padding(.top, 50)
        case .error(let message):
            ErrorRow(message: message).padding(.top, 30)
        case .ready:
            if vm.goals.isEmpty {
                EmptyState(
                    icon: "scope",
                    title: "아직 목표가 없어요",
                    subtitle: "직접 추가하거나 ARIA에게 ‘목표로 등록해줘’라고 말해보세요."
                )
                .padding(.top, 48)
            } else {
                goalSections
            }
        }
    }

    private var goalSections: some View {
        VStack(alignment: .leading, spacing: 26) {
            if !vm.currentGoals.isEmpty {
                VStack(alignment: .leading, spacing: 12) {
                    sectionTitle("진행 중", count: vm.currentGoals.count)
                    ForEach(vm.currentGoals) { goal in
                        GoalCard(goal: goal, isMutating: vm.mutatingIds.contains(goal.id), vm: vm)
                    }
                }
            }

            if !vm.completedGoals.isEmpty {
                VStack(alignment: .leading, spacing: 12) {
                    sectionTitle("완료", count: vm.completedGoals.count)
                    ForEach(vm.completedGoals) { goal in
                        CompletedGoalRow(goal: goal) { vm.archive(goal) }
                    }
                }
            }
        }
    }

    private func sectionTitle(_ title: String, count: Int) -> some View {
        HStack {
            Text(title.uppercased())
                .font(AriaTheme.label())
                .tracking(1.2)
                .foregroundColor(AriaTheme.textDim)
            Spacer()
            Text("\(count)")
                .font(AriaTheme.mono(10))
                .foregroundColor(AriaTheme.textDim)
        }
    }
}

private struct GoalCard: View {
    let goal: GoalItem
    let isMutating: Bool
    @ObservedObject var vm: GoalsViewModel
    @State private var showArchive = false
    @State private var showDetails = false

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 7) {
                    HStack(spacing: 8) {
                        Text(goal.sourceLabel)
                            .font(AriaTheme.mono(9, weight: .semibold))
                            .tracking(1)
                            .foregroundColor(AriaTheme.gold)
                        if let target = goal.targetLabel {
                            Text(target)
                                .font(.system(size: 10))
                                .foregroundColor(AriaTheme.textDim)
                        }
                    }
                    Text(goal.title)
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundColor(AriaTheme.textPrimary)
                    if let description = goal.description, !description.isEmpty {
                        Text(description)
                            .font(.system(size: 12))
                            .foregroundColor(AriaTheme.textSecondary)
                            .lineLimit(3)
                    }
                }
                Spacer()
                if isMutating {
                    ProgressView().tint(AriaTheme.mint).scaleEffect(0.8)
                } else {
                    Menu {
                        Button("25%로 기록") { vm.setProgress(goal, progress: 25) }
                        Button("50%로 기록") { vm.setProgress(goal, progress: 50) }
                        Button("75%로 기록") { vm.setProgress(goal, progress: 75) }
                        Divider()
                        Button("목표 완료") { vm.complete(goal) }
                        Button("목록에서 삭제", role: .destructive) { showArchive = true }
                    } label: {
                        Image(systemName: "ellipsis")
                            .foregroundColor(AriaTheme.textSecondary)
                            .frame(width: 30, height: 30)
                    }
                }
            }

            VStack(spacing: 7) {
                HStack {
                    Text("진행")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundColor(AriaTheme.textDim)
                    Spacer()
                    Text("\(goal.progress)%")
                        .font(AriaTheme.mono(11, weight: .semibold))
                        .foregroundColor(AriaTheme.mint)
                }
                GeometryReader { proxy in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Color.white.opacity(0.06))
                        Capsule()
                            .fill(LinearGradient(colors: [AriaTheme.mint, AriaTheme.gold], startPoint: .leading, endPoint: .trailing))
                            .frame(width: proxy.size.width * CGFloat(goal.progress) / 100)
                    }
                }
                .frame(height: 5)
            }

            HStack(spacing: 9) {
                GoalActionPill(
                    icon: goal.reminderEnabled ? "bell.fill" : "bell.slash",
                    label: goal.reminderLabel,
                    active: goal.reminderEnabled && !goal.isPaused
                ) { showDetails = true }

                GoalActionPill(
                    icon: goal.isPaused ? "play.fill" : "pause.fill",
                    label: goal.isPaused ? "다시 시작" : "잠시 멈춤",
                    active: false
                ) { vm.togglePause(goal) }
            }
            .disabled(isMutating)

            Button(goal.pendingCheckinAt == nil ? "진행 기록 · 확인 설정" : "오늘 진행은 어땠나요? 기록하기") { showDetails = true }
                .font(.system(size: 13, weight: .medium))
                .foregroundColor(AriaTheme.mint)
                .disabled(isMutating)
                .accessibilityIdentifier("goal-details-\(goal.id)")
        }
        .padding(18)
        .background(
            RoundedRectangle(cornerRadius: 22, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(
                    RoundedRectangle(cornerRadius: 22, style: .continuous)
                        .strokeBorder(goal.isPaused ? AriaTheme.gold.opacity(0.18) : AriaTheme.hairline)
                )
        )
        .confirmationDialog("이 목표를 목록에서 삭제할까요?", isPresented: $showArchive) {
            Button("삭제", role: .destructive) { vm.archive(goal) }
            Button("취소", role: .cancel) {}
        }
        .sheet(isPresented: $showDetails) { GoalDetailSheet(goal: goal, vm: vm) }
    }
}

private struct GoalActionPill: View {
    let icon: String
    let label: String
    let active: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: icon).font(.system(size: 10, weight: .semibold))
                Text(label).font(.system(size: 10, weight: .medium)).lineLimit(1)
            }
            .foregroundColor(active ? .black : AriaTheme.textSecondary)
            .padding(.horizontal, 11)
            .padding(.vertical, 8)
            .background(Capsule().fill(active ? AriaTheme.mint : AriaTheme.surface2))
        }
        .buttonStyle(.plain)
    }
}

private struct CompletedGoalRow: View {
    let goal: GoalItem
    let onArchive: () -> Void

    var body: some View {
        HStack(spacing: 13) {
            Image(systemName: "checkmark.circle.fill")
                .foregroundColor(AriaTheme.mint)
            VStack(alignment: .leading, spacing: 3) {
                Text(goal.title)
                    .font(.system(size: 14, weight: .medium))
                    .foregroundColor(AriaTheme.textPrimary)
                Text("완료 · 상기 종료")
                    .font(.system(size: 10))
                    .foregroundColor(AriaTheme.textDim)
            }
            Spacer()
            Button(action: onArchive) {
                Image(systemName: "archivebox")
                    .foregroundColor(AriaTheme.textDim)
            }
            .buttonStyle(.plain)
        }
        .padding(15)
        .background(RoundedRectangle(cornerRadius: 15).fill(AriaTheme.surface))
    }
}

private struct GoalCreateSheet: View {
    @ObservedObject var vm: GoalsViewModel
    @Binding var isPresented: Bool
    @State private var title = ""
    @State private var hasTarget = false
    @State private var targetDate = Date()
    @State private var reminderEnabled = false
    @State private var intervalDays = 3
    @State private var reminderTime = GoalReminderClock.date("19:00")
    @State private var isSaving = false
    @State private var deliveryMode = "home_voice"

    var body: some View {
        NavigationStack {
            ZStack {
                AriaTheme.bg.ignoresSafeArea()
                ScrollView {
                    VStack(alignment: .leading, spacing: 22) {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("목표 이름")
                                .font(AriaTheme.label())
                                .tracking(1)
                                .foregroundColor(AriaTheme.textDim)
                            TextField("예: 이번 달에 책 한 권 읽기", text: $title, axis: .vertical)
                                .font(.system(size: 16))
                                .foregroundColor(AriaTheme.textPrimary)
                                .padding(16)
                                .background(RoundedRectangle(cornerRadius: 16).fill(AriaTheme.surface2))
                        }

                        settingCard {
                            Toggle("목표일 정하기", isOn: $hasTarget)
                                .tint(AriaTheme.mint)
                            if hasTarget {
                                DatePicker("목표일", selection: $targetDate, displayedComponents: .date)
                                    .datePickerStyle(.compact)
                                    .tint(AriaTheme.mint)
                            }
                        }

                        settingCard {
                            Toggle("ARIA가 진행 상황 확인하기", isOn: $reminderEnabled)
                                .tint(AriaTheme.mint)
                            Text("꺼두면 목표만 기록하고 먼저 알리지 않아요.")
                                .font(.system(size: 11))
                                .foregroundColor(AriaTheme.textDim)
                            if reminderEnabled {
                                Stepper("\(intervalDays)일 간격", value: $intervalDays, in: 1...30)
                                DatePicker("알릴 시각", selection: $reminderTime, displayedComponents: .hourAndMinute)
                                    .tint(AriaTheme.mint)
                                    .environment(\.timeZone, TimeZone(identifier: "Asia/Seoul")!)
                                GoalDeliveryPicker(selection: $deliveryMode)
                            }
                        }

                        Button(action: save) {
                            Group {
                                if isSaving { ProgressView().tint(.black) }
                                else { Text("목표 저장") }
                            }
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundColor(.black)
                            .frame(maxWidth: .infinity)
                            .frame(height: 52)
                            .background(RoundedRectangle(cornerRadius: 16).fill(canSave ? AriaTheme.mint : AriaTheme.textDim))
                        }
                        .buttonStyle(.plain)
                        .disabled(!canSave || isSaving)
                    }
                    .padding(22)
                }
            }
            .navigationTitle("새 목표")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("닫기") { isPresented = false }
                        .foregroundColor(AriaTheme.textSecondary)
                }
            }
        }
        .preferredColorScheme(.dark)
    }

    private var canSave: Bool {
        !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private func settingCard<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 14, content: content)
            .font(.system(size: 14))
            .foregroundColor(AriaTheme.textPrimary)
            .padding(17)
            .background(RoundedRectangle(cornerRadius: 18).fill(AriaTheme.surface))
    }

    private func save() {
        let cleanTitle = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanTitle.isEmpty else { return }
        isSaving = true

        let targetAt: String? = hasTarget ? Self.isoDate(targetDate, endOfDay: true) : nil
        let time = Self.timeString(reminderTime)
        vm.create(
            title: cleanTitle,
            targetAt: targetAt,
            reminderEnabled: reminderEnabled,
            intervalDays: intervalDays,
            preferredTime: time,
            deliveryMode: deliveryMode
        ) { succeeded in
            isSaving = false
            if succeeded { isPresented = false }
        }
    }

    private static func isoDate(_ date: Date, endOfDay: Bool) -> String {
        var components = Calendar.current.dateComponents([.year, .month, .day], from: date)
        components.hour = endOfDay ? 23 : 0
        components.minute = endOfDay ? 59 : 0
        components.second = endOfDay ? 59 : 0
        let resolved = Calendar.current.date(from: components) ?? date
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.string(from: resolved)
    }

    private static func timeString(_ date: Date) -> String {
        GoalReminderClock.string(date)
    }
}
