import SwiftUI
import Combine

struct HomeTodo: Identifiable {
    let id: String
    let title: String
    let done: Bool
    var badge: String? = nil
    var plan: DayPlanItem? = nil
    var task: [String: Any]? = nil
}

struct HomeView: View {
    @ObservedObject var vm: AriaViewModel
    var isActive = true
    var onOpenSchedule: () -> Void
    var onCapture: () -> Void
    var onSettings: () -> Void

    @StateObject private var flow = HomeFlowModel()
    @StateObject private var todayPlan = DailyPlanViewModel()
    @StateObject private var tomorrowPlan = DailyPlanViewModel()
    @State private var night = HomeView.isNightHour(Date())
    @State private var now = Date()
    @State private var openChoice: String? = nil      // nil = 자동, "" = 모두 접음
    @State private var reply: String?
    @State private var replyAt = Date.distantPast
    @State private var showHistory = false
    @State private var editingEvent: ScheduleEvent?
    @State private var showWake = false
    @State private var nightDraft = ""
    @State private var nightRequest = UUID()
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openURL) private var openURL
    private let refreshTimer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()
    private let planTimer = Timer.publish(every: 15, on: .main, in: .common).autoconnect()

    static func isNightHour(_ date: Date) -> Bool {
        #if DEBUG
        // 디버그 빌드에서만: `-aria_home_mode night|day` 실행 인자로 화면을 고정한다.
        if let mode = UserDefaults.standard.string(forKey: "aria_home_mode") { return mode == "night" }
        #endif
        let hour = ScheduleClock.calendar.component(.hour, from: date)
        return hour >= 21 || hour < dawnEndHour
    }

    /// 이 시각 전까지 아직 일어난 기록이 없으면 "안 자고 있는 전날 밤"으로 본다. 서버 planning_service와 같은 값.
    static let dawnEndHour = 5

    /// 밤 화면이 돌아보는 날. 새벽이고 오늘 기상 기록이 없으면 전날, 아니면 달력 오늘.
    static func reviewDay(now: Date, wokeToday: Bool) -> Date {
        let calendar = GoalReminderClock.calendar
        guard calendar.component(.hour, from: now) < dawnEndHour, !wokeToday else { return now }
        return calendar.date(byAdding: .day, value: -1, to: now) ?? now
    }

    // MARK: 데이터

    private var nowMinute: Int { AriaClock.minuteOfDay(now) }

    private var items: [HomeFlowItem] {
        guard let snapshot = vm.homeSnapshot else { return [] }
        return HomeFlowBuilder.items(
            events: snapshot.events, lifelog: flow.lifelog,
            alarms: ScheduleDisplayData.alarms(["alarms": snapshot.alarms]),
            planning: flow.planning, now: now
        )
    }

    private var wokeToday: Bool { flow.lifelog.contains { $0["kind"] as? String == "wake" } }
    /// todayPlan이 다루는 날. 밤 화면은 새벽이면 전날, 낮 화면은 늘 달력 오늘.
    private var planDay: Date { night ? HomeView.reviewDay(now: now, wokeToday: wokeToday) : now }
    private var nextDay: Date { GoalReminderClock.calendar.date(byAdding: .day, value: 1, to: planDay) ?? planDay }
    /// 새벽인데 아직 전날을 이어서 보는 중.
    private var lateNight: Bool { !GoalReminderClock.calendar.isDate(planDay, inSameDayAs: now) }
    private var nextDayLabel: String { "내일(" + GoalReminderClock.format(nextDay, pattern: "M월 d일") + ")" }

    private var todayItems: [DayPlanItem] { todayPlan.snapshot?.date == todayPlan.day ? todayPlan.snapshot?.items ?? [] : [] }
    private var tomorrowSnapshot: DayPlanResponse? { tomorrowPlan.snapshot?.date == tomorrowPlan.day ? tomorrowPlan.snapshot : nil }

    private var todos: [HomeTodo] {
        var list = todayItems.map { HomeTodo(id: "plan:" + $0.id, title: $0.title, done: $0.completedAt != nil, plan: $0) }
        for task in vm.homeSnapshot?.tasks ?? [] {
            guard let id = task["id"] as? String, let title = DayDataTools.title(task), !title.hasPrefix("[캡처]") else { continue }
            var badge: String?
            if let created = (task["created_at"] as? String).flatMap({ ScheduleClock.parse($0) }) {
                let days = ScheduleClock.calendar.dateComponents(
                    [.day], from: ScheduleClock.calendar.startOfDay(for: created), to: ScheduleClock.calendar.startOfDay(for: now)
                ).day ?? 0
                if days >= 1 { badge = "\(days + 1)일째" }
            }
            list.append(HomeTodo(id: "task:" + id, title: title, done: false, badge: badge, task: task))
        }
        return list.filter { !$0.done } + list.filter(\.done)
    }

    private var defaultOpenID: String? {
        let future = items.filter { !$0.isPast(at: nowMinute) && $0.minute != nil }
        if let leaving = future.first(where: { $0.kind == .event && $0.departure != nil && !$0.isOngoing(at: nowMinute) }) { return leaving.id }
        if let event = future.first(where: { $0.kind == .event && !$0.isOngoing(at: nowMinute) }) { return event.id }
        return future.first(where: { !$0.isOngoing(at: nowMinute) })?.id
    }

    private var openID: String? { openChoice == nil ? defaultOpenID : (openChoice?.isEmpty == true ? nil : openChoice) }

    private var dayPart: String {
        if night { return "밤" }
        return nowMinute < 660 ? "아침" : nowMinute < 1020 ? "낮" : "저녁"
    }

    private var heroLine: String {
        if vm.isSending { return vm.streamingText.isEmpty ? "생각하는 중이에요…" : vm.streamingText }
        if let reply, now.timeIntervalSince(replyAt) < 180 { return reply }
        if vm.connectionState != .connected || vm.homeSnapshot == nil { return vm.homeStatusMessage }
        return night ? nightLine : morningLine
    }

    private var morningLine: String {
        let upcoming = items.filter { $0.kind == .event && $0.minute != nil && !$0.isPast(at: nowMinute) && !$0.isOngoing(at: nowMinute) }
        if let next = upcoming.first {
            if let departure = next.departure {
                let leave = String(format: "%02d:%02d", departure.minute / 60, departure.minute % 60)
                return departure.minute > nowMinute
                    ? "\(next.timeLabel) \(AriaKorean.attach(next.title, "이", "가")) 먼저예요. \(leave)에 나서면 돼요."
                    : "\(next.timeLabel) \(next.title), 지금 나설 시간이에요."
            }
            return "다음은 \(next.timeLabel) \(AriaKorean.attach(next.title, "이에요", "예요"))."
        }
        if let ongoing = items.first(where: { $0.kind == .event && $0.isOngoing(at: nowMinute) }) {
            return "지금은 \(ongoing.title) 시간이에요."
        }
        if items.contains(where: { $0.kind == .event }) {
            if let bedtime = items.first(where: { $0.kind == .bedtime }) {
                return "오늘 일정은 끝났어요. \(bedtime.timeLabel)쯤 쉬는 걸 권해요."
            }
            return "오늘 일정은 끝났어요."
        }
        return vm.homeStatusMessage
    }

    private var nightLine: String {
        let done = todayItems.filter { $0.completedAt != nil }.count
        var line = todayItems.isEmpty ? "오늘 적어둔 할 일은 없었어요." : "할 일 \(todayItems.count)개 중 \(done)개를 끝냈어요."
        if let sleep = flow.planning["sleep_plan"] as? [String: Any],
           let wake = (sleep["recommended_wake_at"] as? String).flatMap({ ScheduleClock.parse($0) }) {
            let title = sleep["event_title"] as? String ?? "일정"
            let start = (sleep["event_start_at"] as? String).flatMap { ScheduleClock.parse($0) }.map(AriaClock.hhmm) ?? ""
            line += " 내일은 \(start) \(AriaKorean.attach(title, "이라", "라")) \(AriaClock.hhmm(wake)) 기상을 권해요."
        }
        return line
    }

    // MARK: 화면

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    hero.padding(.top, 4)
                    links
                    if night {
                        HomeNightSection(
                            flow: flow, todayPlan: todayPlan, tomorrowPlan: tomorrowPlan,
                            doneEvents: lateNight
                                ? (todayPlan.snapshot?.date == todayPlan.day ? todayPlan.snapshot?.events.map(\.title) ?? [] : [])
                                : items.filter { $0.kind == .event && $0.isPast(at: nowMinute) }.map(\.title),
                            tomorrowSnapshot: tomorrowSnapshot,
                            nextDayLabel: nextDayLabel,
                            moodDate: lateNight ? GoalReminderClock.day(planDay) : nil,
                            onChangeWake: { showWake = true }, onOpenSchedule: onOpenSchedule
                        )
                        .padding(.horizontal, AriaTheme.pageInset).padding(.top, 16)
                    } else {
                        flowSection.padding(.horizontal, AriaTheme.pageInset).padding(.top, 16)
                        todoRow.padding(.horizontal, AriaTheme.pageInset).padding(.top, 6)
                    }
                    Spacer().frame(height: 20)
                }
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .safeAreaInset(edge: .top, spacing: 0) { header.background(AriaTheme.bg).ariaInset(active: isActive) }
        .safeAreaInset(edge: .bottom, spacing: 0) { composer.ariaInset(active: isActive) }
        .sheet(isPresented: $showHistory) {
            ConversationHistoryView(vm: vm, initialMessageID: nil).presentationDragIndicator(.visible)
        }
        .sheet(item: $editingEvent) { event in
            EventEditorView(event: event, selectedDate: event.start) { _ in vm.refreshTodayLine(force: true); refreshFlow(force: true) }
        }
        .sheet(isPresented: $showWake) { DayPlanWakeSheet(vm: tomorrowPlan) }
        .onAppear { refreshAll(force: true) }
        .onChange(of: isActive) { _, active in if active { refreshAll(force: true) } }
        .onChange(of: night) { _, _ in refreshAll(force: true) }
        // 기상 기록이 들어오거나 5시를 넘기면 돌아보는 날이 바뀐다.
        .onChange(of: GoalReminderClock.day(planDay)) { _, _ in reloadPlans(); refreshFlow(force: true) }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { refreshAll(force: true) } }
        .onChange(of: vm.isSending) { was, sending in
            if was, !sending, let card = vm.receipts.first, card.subtitle != "…" { reply = card.subtitle; replyAt = Date() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaConnectionChanged)) { _ in refreshAll(force: true) }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            vm.refreshTodayLine(force: true)
            refreshFlow(force: true)
            reloadPlans()
        }
        .onReceive(refreshTimer) { _ in
            guard scenePhase == .active, isActive else { return }
            now = Date()
            vm.refreshTodayLine()
            refreshFlow()
        }
        .onReceive(planTimer) { _ in if scenePhase == .active, isActive { reloadPlans() } }
    }

    private var header: some View {
        AriaHeaderBar(onSettings: onSettings) {
            HStack(spacing: 0) {
                modeButton("sun.max", label: "아침 화면", selected: !night) { night = false }
                modeButton("moon", label: "밤 화면", selected: night) { night = true }
            }
        }
    }

    private func modeButton(_ symbol: String, label: String, selected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol).font(.system(size: 16))
                .foregroundStyle(selected ? AriaTheme.mint : Color.white.opacity(0.5))
                .frame(width: 40, height: 44).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityIdentifier(symbol == "moon" ? "home-night" : "home-day")
    }

    private var hero: some View {
        Button { showHistory = true } label: {
            HStack(alignment: .center, spacing: 12) {
                AriaSmallOrb(diameter: 64, active: vm.isSending)
                VStack(alignment: .leading, spacing: 4) {
                    Text(lateNight ? AriaClock.fullDay(planDay) + " · 늦은 밤" : AriaClock.fullDay(now) + " · " + dayPart)
                        .font(.system(size: 12, weight: .semibold)).foregroundStyle(AriaTheme.gold)
                    Text(heroLine)
                        .font(.system(size: 17, weight: .medium)).tracking(-0.2).lineSpacing(4)
                        .foregroundStyle(AriaTheme.textPrimary)
                        .multilineTextAlignment(.leading).lineLimit(6)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("home-line")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal, AriaTheme.pageInset)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityHint("대화 기록 열기")
        .accessibilityIdentifier("open-conversation-history")
    }

    @ViewBuilder private var links: some View {
        if vm.connectionState == .authenticationRequired || !vm.pendingCaptures.isEmpty {
            HStack(spacing: 22) {
                if vm.connectionState == .authenticationRequired {
                    Button("연결 설정 열기", action: onSettings)
                        .buttonStyle(AriaTextActionStyle(primary: true))
                        .accessibilityIdentifier("open-connection-settings")
                }
                if !vm.pendingCaptures.isEmpty {
                    Button("처리 대기 \(vm.pendingCaptures.count)개 확인", action: onCapture)
                        .buttonStyle(AriaTextActionStyle(tint: AriaTheme.amber))
                        .accessibilityIdentifier("open-pending-inputs")
                }
            }
            .padding(.leading, AriaTheme.pageInset + 76).padding(.top, 2)
        }
    }

    // MARK: 오늘 흐름

    private var dayProgress: (label: String, fraction: Double?) {
        let clock = AriaClock.hhmm(now)
        let timed = items.compactMap(\.minute)
        let start = items.first(where: { $0.kind == .wake })?.minute ?? timed.first
        if let bedtime = items.first(where: { $0.kind == .bedtime })?.minute, let start, bedtime > start {
            let fraction = Double(nowMinute - start) / Double(bedtime - start)
            return (clock + " · 취침까지 " + AriaClock.duration(bedtime - nowMinute), min(1, max(0, fraction)))
        }
        let remaining = items.filter { $0.kind == .event && !$0.isPast(at: nowMinute) }.count
        let label = remaining > 0 ? clock + " · 남은 일정 \(remaining)개" : clock
        if let start, let end = timed.last, end > start {
            return (label, min(1, max(0, Double(nowMinute - start) / Double(end - start))))
        }
        return (label, nil)
    }

    private var flowSection: some View {
        let progress = dayProgress
        // 지금 비어 있는 구간은 "지금" 줄 바로 아래에 둔다.
        let free = items.filter { $0.kind == .free && $0.isOngoing(at: nowMinute) }
        let others = items.filter { !($0.kind == .free && $0.isOngoing(at: nowMinute)) }
        let firstFuture = others.firstIndex { ($0.minute ?? -1) > nowMinute } ?? others.count
        let rows = Array(others[..<firstFuture]) + free + Array(others[firstFuture...])
        let total = rows.count + 1
        return VStack(alignment: .leading, spacing: 0) {
            AriaSectionLabel(title: "오늘 흐름", detail: progress.label)
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.white.opacity(0.09))
                    Capsule().fill(AriaTheme.mint).frame(width: proxy.size.width * (progress.fraction ?? 0))
                }
            }
            .frame(height: 2).padding(.top, 8).padding(.bottom, 6)
            .opacity(progress.fraction == nil ? 0 : 1)
            .accessibilityHidden(true)

            if vm.homeSnapshot == nil {
                Text(vm.connectionState == .checking ? "오늘 흐름을 불러오는 중이에요." : "연결되면 오늘 흐름을 보여드려요.")
                    .font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.55)).padding(.vertical, 14)
            } else {
                ForEach(Array(rows.enumerated()), id: \.element.id) { index, item in
                    if index == firstFuture { nowRow(position: index, total: total) }
                    let position = index < firstFuture ? index : index + 1
                    HomeFlowRow(
                        item: item, now: nowMinute, isOpen: item.id == openID,
                        isFirst: position == 0, isLast: position == total - 1, before: index < firstFuture,
                        isNext: item.id == defaultOpenID && item.kind == .event,
                        onToggle: { withAnimation(.easeOut(duration: 0.18)) { openChoice = item.id == openID ? "" : item.id } },
                        onDirections: { openMaps(item) },
                        onEdit: { if let source = item.source { editingEvent = ScheduleEvent(dictionary: source) } },
                        onSetWake: { clock in Task { await setWake(clock) } }
                    )
                }
                if firstFuture == rows.count { nowRow(position: rows.count, total: total) }
                if rows.isEmpty {
                    Text("오늘은 잡힌 일정이 없어요.")
                        .font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.55))
                        .padding(.leading, 76).padding(.vertical, 6)
                }
            }
        }
    }

    private func nowRow(position: Int, total: Int) -> some View {
        HStack(spacing: 8) {
            Text(AriaClock.hhmm(now)).font(.system(size: 12, weight: .semibold)).monospacedDigit()
                .foregroundStyle(AriaTheme.mint).frame(width: 38, alignment: .trailing)
                .accessibilityIdentifier("home-now")
            VStack(spacing: 0) {
                Rectangle().fill(position == 0 ? Color.clear : AriaTheme.mint.opacity(0.55)).frame(width: 1).frame(maxHeight: .infinity)
                Circle().fill(AriaTheme.mint).frame(width: 7, height: 7)
                    .background(Circle().fill(AriaTheme.mint.opacity(0.16)).frame(width: 15, height: 15))
                    .padding(.vertical, 5)
                Rectangle().fill(position == total - 1 ? Color.clear : Color.white.opacity(0.12)).frame(width: 1).frame(maxHeight: .infinity)
            }
            .frame(width: 22)
            Text("지금").font(.system(size: 12, weight: .semibold)).foregroundStyle(AriaTheme.mint)
            Rectangle()
                .fill(LinearGradient(colors: [AriaTheme.mint.opacity(0.45), AriaTheme.mint.opacity(0)], startPoint: .leading, endPoint: .trailing))
                .frame(height: 1)
        }
        .frame(height: 30)
    }

    // MARK: 할 일

    private var todoRow: some View {
        HStack(alignment: .top, spacing: 8) {
            Text("할 일").font(.system(size: 12, weight: .semibold)).foregroundStyle(AriaTheme.gold)
                .frame(width: 38, alignment: .trailing).padding(.top, 16)
            Color.clear.frame(width: 22, height: 1)
            if todos.isEmpty {
                Text(todayPlan.loading ? "불러오는 중이에요." : "오늘 적어둔 할 일이 없어요.")
                    .font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.55))
                    .frame(maxWidth: .infinity, minHeight: 48, alignment: .leading)
            } else {
                AriaFlowLayout(spacing: 18) {
                    ForEach(todos) { todo in
                        Button { check(todo) } label: {
                            HStack(spacing: 8) {
                                AriaCheckCircle(done: todo.done)
                                Text(todo.title).font(.system(size: 15, weight: todo.done ? .regular : .medium)).tracking(-0.1)
                                    .strikethrough(todo.done)
                                    .foregroundStyle(todo.done ? Color.white.opacity(0.45) : AriaTheme.textPrimary)
                                    .lineLimit(1)
                                if let badge = todo.badge {
                                    Text(badge).font(.system(size: 12, weight: .medium)).foregroundStyle(AriaTheme.amber)
                                }
                            }
                            .frame(minHeight: 44).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .disabled(todo.done || todayPlan.busy)
                        .accessibilityLabel(todo.title + (todo.done ? " 완료됨" : " 완료로 표시"))
                        .accessibilityIdentifier("home-todo-" + todo.id)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .frame(minHeight: 48, alignment: .top)
        .overlay(alignment: .top) { Rectangle().fill(Color.white.opacity(0.08)).frame(height: 1) }
    }

    // MARK: 입력

    @ViewBuilder private var composer: some View {
        if night {
            AriaComposerBar(
                text: $nightDraft, placeholder: nextDayLabel + " 할 일 적기", isSending: tomorrowPlan.busy, isActive: isActive,
                inputID: "tomorrow-draft", sendID: "tomorrow-add", note: tomorrowPlan.error ?? flow.message
            ) {
                let text = nightDraft.trimmingCharacters(in: .whitespacesAndNewlines)
                guard !text.isEmpty, text.count <= 200 else { return }
                Task {
                    if await tomorrowPlan.add(text, requestID: nightRequest) { nightDraft = ""; nightRequest = UUID(); AriaHaptics.success() }
                }
            }
        } else {
            AriaComposerBar(
                text: $vm.composerDraft, placeholder: "ARIA에게 한 줄 남기기", isSending: vm.isSending, isActive: isActive,
                note: todayPlan.error
            ) {
                let text = vm.composerDraft.trimmingCharacters(in: .whitespacesAndNewlines)
                guard !text.isEmpty else { return }
                if vm.send(text) { vm.composerDraft = "" }
            }
        }
    }

    // MARK: 동작

    private func refreshAll(force: Bool) {
        now = Date()
        vm.refreshTodayLine(force: force)
        vm.loadChatHistory()
        refreshFlow(force: force)
        reloadPlans()
    }

    private func refreshFlow(force: Bool = false) {
        flow.refresh(force: force, night: night, conditionDate: lateNight ? GoalReminderClock.day(planDay) : nil)
    }

    private func reloadPlans() {
        let today = planDay
        let tomorrow = nextDay
        if todayPlan.day != GoalReminderClock.day(today) { todayPlan.date = today }
        if tomorrowPlan.day != GoalReminderClock.day(tomorrow) { tomorrowPlan.date = tomorrow }
        if !todayPlan.busy, !todayPlan.loading { Task { await todayPlan.load() } }
        if !tomorrowPlan.busy, !tomorrowPlan.loading { Task { await tomorrowPlan.load() } }
    }

    private func check(_ todo: HomeTodo) {
        if let plan = todo.plan { Task { await todayPlan.check(plan); AriaHaptics.success() } }
        else if let task = todo.task { vm.completeTask(task) }
    }

    private func openMaps(_ item: HomeFlowItem) {
        guard let place = item.source?["location"] as? String,
              let query = place.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed),
              let url = URL(string: "maps://?q=" + query) else { return }
        openURL(url)
    }

    private func setWake(_ clock: String) async {
        if await tomorrowPlan.saveWake(enabled: true, time: clock) {
            reply = "내일 \(clock) 기상으로 맞췄어요."
            replyAt = Date()
            AriaHaptics.success()
        } else {
            reply = "기상 시각을 저장하지 못했어요. " + (tomorrowPlan.error ?? "")
            replyAt = Date()
        }
    }
}

// MARK: - 흐름 한 줄

/// 시각(38) + 선과 아이콘(22) + 내용. 선은 내용 높이만큼 이어진다.
struct AriaRailRow<Node: View, Content: View>: View {
    let time: String
    var timeColor: Color = Color.white.opacity(0.55)
    var timeWeight: Font.Weight = .medium
    var timeTop: CGFloat = 7
    var topHeight: CGFloat = 2
    var topColor: Color = Color.white.opacity(0.12)
    var bottomColor: Color = Color.white.opacity(0.12)
    var nodeSize: CGFloat = 16
    var nodeGap: CGFloat = 5
    var minHeight: CGFloat = 48
    @ViewBuilder var node: () -> Node
    @ViewBuilder var content: () -> Content

    var body: some View {
        content()
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, 76)
            .frame(minHeight: minHeight, alignment: .top)
            .overlay(alignment: .topLeading) {
                HStack(alignment: .top, spacing: 8) {
                    Text(time).font(.system(size: 12, weight: timeWeight)).monospacedDigit()
                        .foregroundStyle(timeColor).lineLimit(1).minimumScaleFactor(0.8)
                        .frame(width: 38, alignment: .trailing).padding(.top, timeTop)
                    VStack(spacing: 0) {
                        Rectangle().fill(topColor).frame(width: 1, height: topHeight)
                        node().frame(width: nodeSize, height: nodeSize).padding(.vertical, nodeGap)
                        Rectangle().fill(bottomColor).frame(width: 1).frame(maxHeight: .infinity)
                    }
                    .frame(width: 22)
                }
                .accessibilityHidden(true)
            }
    }
}

private struct HomeFlowRow: View {
    let item: HomeFlowItem
    let now: Int
    let isOpen: Bool
    let isFirst: Bool
    let isLast: Bool
    let before: Bool
    let isNext: Bool
    let onToggle: () -> Void
    let onDirections: () -> Void
    let onEdit: () -> Void
    let onSetWake: (String) -> Void

    private var ongoing: Bool { item.isOngoing(at: now) }
    /// 지금 비어 있는 구간은 바로 위 "지금" 줄이 시각을 말해 주므로 비운다.
    private var time: String { item.kind == .free && ongoing ? "" : item.timeLabel }
    private var past: Bool { before && !ongoing }
    private var line: Color { before ? AriaTheme.mint.opacity(0.55) : Color.white.opacity(0.12) }
    private var topColor: Color { isFirst ? .clear : line }
    private var bottomColor: Color { isLast ? .clear : line }

    private var countdown: String {
        if ongoing { return item.kind == .free ? "비어 있는 중" : "진행 중" }
        guard let minute = item.minute else { return "" }
        if let departure = item.departure {
            return departure.minute > now ? "출발까지 " + AriaClock.duration(departure.minute - now) : "지금 출발"
        }
        return AriaClock.duration(minute - now) + " 뒤"
    }

    var body: some View {
        if past {
            AriaRailRow(
                time: item.timeLabel, timeColor: Color.white.opacity(0.4), timeTop: 10, topHeight: 8,
                topColor: topColor, bottomColor: bottomColor, nodeSize: 12, nodeGap: 4, minHeight: 36
            ) {
                Image(systemName: "checkmark").font(.system(size: 9, weight: .bold)).foregroundStyle(Color.white.opacity(0.36))
            } content: {
                HStack(spacing: 10) {
                    Text(item.title).font(.system(size: 15)).foregroundStyle(Color.white.opacity(0.55)).lineLimit(1)
                    Spacer(minLength: 8)
                    Text(item.sub.hasPrefix("수면") ? item.sub : item.pastLabel)
                        .font(.system(size: 12)).monospacedDigit().foregroundStyle(Color.white.opacity(0.42)).lineLimit(1)
                }
                .padding(.vertical, 8)
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("home-flow-" + item.id)
        } else if isOpen {
            AriaRailRow(
                time: time, timeColor: ongoing ? AriaTheme.mint : AriaTheme.textPrimary, timeWeight: .semibold,
                timeTop: 30, topHeight: 25, topColor: topColor, bottomColor: bottomColor, minHeight: 0
            ) { icon } content: { openContent }
        } else {
            AriaRailRow(
                time: time, timeColor: ongoing ? AriaTheme.mint : Color.white.opacity(0.55),
                topColor: topColor, bottomColor: bottomColor
            ) { icon } content: {
                if item.canExpand {
                    Button(action: onToggle) { closedLabel }
                        .buttonStyle(.plain)
                        .accessibilityLabel(item.timeLabel + " " + item.title + " 펼치기")
                        .accessibilityIdentifier("home-flow-" + item.id)
                } else {
                    closedLabel
                        .accessibilityElement(children: .combine)
                        .accessibilityIdentifier("home-flow-" + item.id)
                }
            }
        }
    }

    private var closedLabel: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 0) {
                Text(item.title).font(.system(size: 15, weight: .medium)).tracking(-0.1)
                    .foregroundStyle(AriaTheme.textPrimary).lineLimit(1)
                if !item.sub.isEmpty {
                    Text(item.sub).font(.system(size: 13)).monospacedDigit()
                        .foregroundStyle(Color.white.opacity(0.58)).lineLimit(1)
                }
            }
            Spacer(minLength: 8)
            if ongoing {
                Text(countdown).font(.system(size: 12, weight: .semibold)).foregroundStyle(AriaTheme.mint)
            }
            if item.canExpand {
                Image(systemName: "chevron.down").font(.system(size: 10, weight: .medium)).foregroundStyle(Color.white.opacity(0.3))
            }
        }
        .frame(minHeight: 48).contentShape(Rectangle())
    }

    private var icon: some View {
        Image(systemName: item.symbol).font(.system(size: 14, weight: .medium))
            .foregroundStyle(ongoing ? AriaTheme.mint : item.color)
    }

    private var openContent: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button(action: onToggle) {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(isNext ? "다음 일정" : item.kindLabel)
                            .font(.system(size: 12, weight: .semibold)).foregroundStyle(item.color)
                        Spacer(minLength: 8)
                        Text(countdown).font(.system(size: 12, weight: .semibold)).monospacedDigit().foregroundStyle(AriaTheme.mint)
                    }
                    HStack(spacing: 10) {
                        Text(item.title).font(.system(size: 22, weight: .light)).tracking(-0.4)
                            .foregroundStyle(AriaTheme.textPrimary).multilineTextAlignment(.leading)
                        Spacer(minLength: 8)
                        Image(systemName: "chevron.up").font(.system(size: 10, weight: .medium)).foregroundStyle(Color.white.opacity(0.4))
                    }
                    .padding(.top, 2)
                    if !item.sub.isEmpty {
                        Text(item.sub).font(.system(size: 13)).monospacedDigit().foregroundStyle(Color.white.opacity(0.62))
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(item.timeLabel + " " + item.title + " 접기")
            .accessibilityIdentifier("home-flow-" + item.id)

            if let departure = item.departure, let start = item.minute, departure.minute > now {
                departureBar(departure, start: start)
            }
            if !item.facts.isEmpty {
                VStack(spacing: 0) {
                    ForEach(Array(item.facts.enumerated()), id: \.offset) { _, fact in AriaFactRow(key: fact.key, value: fact.value) }
                }
                .padding(.top, 8)
            }
            actions.padding(.top, 2)
        }
        .padding(.top, 6).padding(.bottom, 10)
    }

    private func departureBar(_ departure: HomeFlowItem.Departure, start: Int) -> some View {
        let wait = max(departure.prepStart - now, 0)
        let prep = max(departure.minute - max(departure.prepStart, now), 1)
        let travel = max(departure.commute, 1)
        let arrive = departure.minute + departure.commute
        return VStack(spacing: 6) {
            GeometryReader { proxy in
                let total = CGFloat(wait + prep + travel)
                let width = proxy.size.width - (wait > 0 ? 4 : 2)
                HStack(spacing: 2) {
                    if wait > 0 { Capsule().fill(Color.white.opacity(0.22)).frame(width: width * CGFloat(wait) / total) }
                    Capsule().fill(AriaTheme.mint.opacity(0.28)).frame(width: width * CGFloat(prep) / total)
                    Capsule().fill(AriaTheme.mint).frame(width: width * CGFloat(travel) / total)
                }
            }
            .frame(height: 4)
            HStack(spacing: 8) {
                Text(wait > 0 ? String(format: "%02d:%02d부터 준비", departure.prepStart / 60, departure.prepStart % 60) : "준비 " + AriaClock.duration(prep))
                    .foregroundStyle(Color.white.opacity(0.55))
                Spacer(minLength: 8)
                Text(String(format: "%02d:%02d 출발 → %02d:%02d 도착", departure.minute / 60, departure.minute % 60, (arrive / 60) % 24, arrive % 60))
                    .foregroundStyle(Color.white.opacity(0.82)).lineLimit(1)
            }
            .font(.system(size: 12)).monospacedDigit()
        }
        .padding(.top, 12)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel((wait > 0 ? "여유 \(AriaClock.duration(wait)), " : "") + "준비 \(AriaClock.duration(prep)), \(departure.transport) \(travel)분")
    }

    @ViewBuilder private var actions: some View {
        let place = (item.source?["location"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        HStack(spacing: 22) {
            if item.kind == .event {
                if !place.isEmpty {
                    Button("길찾기", action: onDirections).buttonStyle(AriaTextActionStyle(primary: true))
                }
                if item.source.flatMap({ ScheduleEvent(dictionary: $0) }) != nil {
                    Button("수정", action: onEdit).buttonStyle(AriaTextActionStyle(primary: place.isEmpty))
                }
            } else if item.kind == .bedtime, let clock = item.wakeClock {
                Button(clock + " 기상 맞추기") { onSetWake(clock) }.buttonStyle(AriaTextActionStyle(primary: true))
                    .accessibilityIdentifier("home-set-wake")
            }
        }
    }
}
