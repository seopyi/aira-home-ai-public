import SwiftUI

struct PracticeDescriptionPart: Identifiable, Equatable {
    let id: Int
    let title: String
    let body: String

    static func parse(_ description: String) -> [Self] {
        var heading = "계획 · 세부 내용"
        var lines: [String] = []
        var result: [Self] = []
        func append() {
            let body = lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
            if !body.isEmpty { result.append(Self(id: result.count, title: heading, body: body)) }
        }
        for line in description.components(separatedBy: .newlines) {
            if line.hasPrefix("## ") { append(); heading = String(line.dropFirst(3)); lines = [] }
            else { lines.append(line) }
        }
        append()
        return result
    }
}

struct PracticeDescriptionSections: View {
    let description: String
    var body: some View {
        ForEach(PracticeDescriptionPart.parse(description)) { part in
            Section(part.title) {
                Text(part.body).font(.subheadline).lineSpacing(5).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityIdentifier("practice-description-part-\(part.id)")
            }
        }
    }
}

struct GoalPlanGroup: Identifiable, Equatable {
    let id: String
    let goals: [GoalItem]
    var createdOn: String? { goals.compactMap { $0.createdAt.map { String($0.prefix(10)) } }.min() }
    var startsOn: String? { goals.compactMap(\.startsOn).min() }
    var endsOn: String? { goals.compactMap(\.endsOn).max() }
    var today: String { goals.compactMap { $0.summary?.today }.first ?? GoalReminderClock.day(Date()) }
    var title: String { (startsOn ?? createdOn).map { GoalReminderClock.dayLabel($0) + " 한 달 목표" } ?? "한 달 목표" }
    var periodLabel: String {
        guard let startsOn, let endsOn else { return "나의 생활 계획" }
        return GoalReminderClock.dayLabel(startsOn) + " ~ " + GoalReminderClock.dayLabel(endsOn)
    }
    var allStored: Bool { goals.allSatisfy(\.isStored) }
    func entries(on day: String) -> [GoalItem] {
        guard let date = ScheduleClock.parse(day + "T12:00:00") else { return [] }
        let weekday = (GoalReminderClock.calendar.component(.weekday, from: date) + 5) % 7
        return goals.filter {
            $0.status == "active" && ($0.startsOn == nil || $0.startsOn! <= day) && ($0.endsOn == nil || $0.endsOn! >= day)
                && ($0.reminderWeekdays.isEmpty || $0.reminderWeekdays.contains(weekday))
        }
    }
    static func groups(from goals: [GoalItem]) -> [Self] {
        let grouped = Dictionary(grouping: goals.filter { $0.planID != nil }, by: { $0.planID! })
        return grouped.map { id, goals in
            Self(id: id, goals: goals.sorted {
                if $0.preferredTime != $1.preferredTime { return $0.preferredTime < $1.preferredTime }
                return $0.id < $1.id
            })
        }.sorted {
            if $0.createdOn != $1.createdOn { return ($0.createdOn ?? "") > ($1.createdOn ?? "") }
            return $0.id < $1.id
        }
    }
}

enum GoalPlanCategory: String, CaseIterable, Identifiable {
    case meals = "식단", movement = "운동·회복", study = "공부", life = "생활·수면", preparation = "준비·점검", other = "그 밖의 실천"
    var id: String { rawValue }
    static func category(for goal: GoalItem) -> Self {
        switch goal.sourceRef?.components(separatedBy: ":").last {
        case "breakfast", "lunch", "snack", "dinner": return .meals
        case "stretch", "stretching", "walk", "lunch-walk", "exercise": return .movement
        case "english", "study", "japanese": return .study
        case "wake", "care", "wind-down", "bed", "shower", "skincare", "bed-prep", "bedtime", "sleep-prep", "sleep": return .life
        case "shopping", "restock", "review": return .preparation
        default: return .other
        }
    }
}

struct LifestylePlanCard: View {
    let group: GoalPlanGroup
    let open: () -> Void
    var body: some View {
        Button(action: open) {
            HStack(alignment: .top, spacing: 16) {
                Image(systemName: "folder.fill").font(.system(size: 27)).foregroundStyle(AriaTheme.gold)
                    .padding(.top, 3)
                VStack(alignment: .leading, spacing: 9) {
                    Text(group.title).font(.system(size: 20, weight: .semibold)).foregroundStyle(AriaTheme.textPrimary)
                    Text("생활 리셋 · " + group.periodLabel).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                    Text(group.allStored ? "보관한 목표 · 기록과 계획 보기" : "오늘 할 일 · 전체 계획 · \(group.goals.count)개 실천")
                        .font(.system(size: 12)).foregroundStyle(AriaTheme.mint)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.caption).foregroundStyle(AriaTheme.textDim).padding(.top, 6)
            }.frame(maxWidth: .infinity, alignment: .leading).padding(20).ariaSurface()
        }.buttonStyle(.plain).accessibilityIdentifier("lifestyle-plan-details")
    }
}

struct LifestylePlanSheet: View {
    let groupID: String
    @ObservedObject var vm: GoalsViewModel
    @Environment(\.dismiss) private var dismiss
    @State private var section = "today"
    @State private var selected: GoalItem?
    @State private var showingCreate = false
    private var group: GoalPlanGroup? { vm.planGroups.first { $0.id == groupID } }

    var body: some View {
        NavigationStack {
            List {
                if let group {
                    Section {
                        Text(group.periodLabel).font(.subheadline).foregroundStyle(AriaTheme.gold)
                        Picker("목표 안에서 보기", selection: $section) {
                            Text("오늘 할 일").tag("today")
                            Text("전체 계획").tag("all")
                        }.pickerStyle(.segmented).accessibilityIdentifier("plan-sections")
                    }.listRowBackground(AriaTheme.surface)
                    if let error = vm.mutationError { Section { Text(error).foregroundStyle(AriaTheme.rose) } }
                    if section == "today" { todaySections(group) }
                    else { allSections(group) }
                } else {
                    Text("목표를 불러오지 못했어요. 다시 열어 주세요.")
                }
            }.scrollContentBackground(.hidden).background(AriaTheme.bg)
                .navigationTitle(group?.title ?? "한 달 목표").navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button { showingCreate = true } label: { Image(systemName: "plus") }
                            .accessibilityLabel("목표 안에 실천 추가").disabled(group == nil)
                    }
                    ToolbarItem(placement: .topBarTrailing) { Button("닫기") { dismiss() } }
                }
                .sheet(item: $selected) { GoalDetailSheet(goal: $0, vm: vm) }
                .sheet(isPresented: $showingCreate) { GoalCreateSheet(vm: vm, plan: group) }
        }.preferredColorScheme(.dark).tint(AriaTheme.mint)
    }

    @ViewBuilder private func todaySections(_ group: GoalPlanGroup) -> some View {
        let entries = group.entries(on: group.today)
        Section(GoalReminderClock.dayLabel(group.today) + " 오늘 할 일") {
            if entries.isEmpty {
                VStack(alignment: .leading, spacing: 12) {
                    Text("오늘 할 실천이 없어요.").font(.headline).accessibilityIdentifier("plan-today-empty")
                    if let start = group.startsOn, group.today < start {
                        Text(GoalReminderClock.dayLabel(start) + "부터 시작해요. 전체 계획을 먼저 살펴보세요.")
                            .font(.subheadline).foregroundStyle(.secondary)
                    } else { Text("요일과 기간에 맞는 실천을 여기에 모아드려요.").font(.subheadline).foregroundStyle(.secondary) }
                    Button("전체 계획 보기") { section = "all" }.accessibilityIdentifier("plan-open-all")
                }.padding(.vertical, 8)
            } else {
                Text("오늘 \(entries.count)개 · 실천 \(entries.filter(\.practicedToday).count) · 쉬기 \(entries.filter(\.restedToday).count)")
                    .font(.caption).foregroundStyle(.secondary).accessibilityIdentifier("plan-today-summary")
                ForEach(entries) { goal in
                    HStack(spacing: 12) {
                        entryButton(goal)
                        Button {
                            Task { _ = await vm.recordCheckin(goal, rest: false) }
                        } label: {
                            if vm.mutatingIds.contains(goal.id) { ProgressView() }
                            else { Image(systemName: goal.practicedToday ? "checkmark.circle.fill" : goal.restedToday ? "moon.circle" : "circle")
                                    .font(.system(size: 25)).foregroundStyle(goal.practicedToday ? AriaTheme.mint : AriaTheme.textDim) }
                        }.buttonStyle(.borderless).frame(width: 44, height: 44)
                            .disabled(goal.practicedToday || vm.mutatingIds.contains(goal.id) || !goal.canRecordToday)
                            .accessibilityLabel(goal.practicedToday ? goal.title + " 실천 완료" : goal.title + " 오늘 했어요")
                            .accessibilityIdentifier("plan-checkin-" + goal.id)
                    }
                }
            }
        }
    }

    @ViewBuilder private func allSections(_ group: GoalPlanGroup) -> some View {
        Section {
            Text("실천을 누르면 메뉴·운동 세트·공부 내용과 알림 설정을 관리할 수 있어요.")
                .font(.subheadline).foregroundStyle(.secondary)
        }
        ForEach(GoalPlanCategory.allCases) { category in
            let entries = group.goals.filter { !$0.isStored && !$0.isPaused && GoalPlanCategory.category(for: $0) == category }
            if !entries.isEmpty {
                Section {
                    DisclosureGroup(category.rawValue) {
                        ForEach(entries) { entryButton($0) }
                    }
                }
            }
        }
        let paused = group.goals.filter(\.isPaused)
        if !paused.isEmpty { Section("잠시 쉬는 실천") { ForEach(paused) { entryButton($0) } } }
        let stored = group.goals.filter(\.isStored)
        if !stored.isEmpty { Section("보관한 실천") { ForEach(stored) { entryButton($0) } } }
    }

    private func entryButton(_ goal: GoalItem) -> some View {
        Button { selected = goal } label: {
            HStack(alignment: .top, spacing: 12) {
                Text(goal.preferredTime).font(AriaTheme.mono(12)).foregroundStyle(AriaTheme.mint).frame(width: 45, alignment: .leading)
                VStack(alignment: .leading, spacing: 4) {
                    Text(goal.title).font(.subheadline.weight(.semibold)).foregroundStyle(AriaTheme.textPrimary)
                    Text(goal.isStored ? "보관됨" : goal.isPaused ? "잠시 쉬는 중" : goal.practicedToday || goal.restedToday ? goal.checkinLabel : goal.reminderLabel)
                        .font(.caption).foregroundStyle(AriaTheme.textSecondary)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.caption2).foregroundStyle(AriaTheme.textDim)
            }.padding(.vertical, 6).frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
        }.buttonStyle(.borderless)
            .accessibilityIdentifier("lifestyle-entry-\(goal.sourceRef?.components(separatedBy: ":").last ?? goal.id)")
    }
}
