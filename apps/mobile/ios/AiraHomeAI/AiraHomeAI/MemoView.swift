import SwiftUI
import Combine

struct ShoppingItem: Decodable, Identifiable {
    let id: String
    let item: String
    let done: Bool
}

struct ShoppingListResponse: Decodable {
    let items: [ShoppingItem]
}

@MainActor
private final class ShoppingListModel: ObservableObject {
    @Published private(set) var items: [ShoppingItem]?
    @Published private(set) var loading = false
    @Published private(set) var busy = false
    @Published private(set) var error: String?
    private let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)
    private var revision = 0

    func load() async {
        guard !busy, !loading else { return }
        await fetch()
    }

    private func fetch() async {
        revision += 1
        let request = revision
        loading = true
        defer { if request == revision { loading = false } }
        do {
            let result = try await api.shoppingList()
            guard request == revision, !Task.isCancelled else { return }
            items = result
            error = nil
        } catch {
            if request == revision, !Task.isCancelled { self.error = error.localizedDescription }
        }
    }

    private func change(_ operation: () async throws -> Void) async -> Bool {
        guard !busy else { return false }
        busy = true
        revision += 1
        loading = false
        defer { busy = false }
        do {
            try await operation()
            await fetch()
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    func add(_ item: String, requestID: UUID) async -> Bool {
        await change { try await api.addShoppingItem(item, requestID: requestID) }
    }

    func toggle(_ item: ShoppingItem) async {
        _ = await change { try await api.checkShoppingItem(item.id, done: !item.done) }
    }

    func delete(_ item: ShoppingItem) async {
        _ = await change { try await api.deleteShoppingItem(item.id) }
    }
}

struct MemoView: View {
    private enum Filter: String { case all, plan, shopping }
    private enum Destination { case today, tomorrow, shopping, inbox }

    @ObservedObject var ariaVm: AriaViewModel
    let isActive: Bool
    var onCapture: () -> Void = {}
    var onSettings: () -> Void = {}
    @Environment(\.scenePhase) private var scenePhase
    @StateObject private var plan = DailyPlanViewModel()
    @StateObject private var tomorrowPlan = DailyPlanViewModel()
    @StateObject private var shopping = ShoppingListModel()
    @State private var filter: Filter = .all
    @State private var openID: String?
    @State private var showPurchased = false
    @State private var draft: CaptureItem?
    @State private var result: String?
    @State private var choosing = false   // ARIA가 담을 곳을 못 정해 돌려받은 글
    @FocusState private var focused: Bool
    private let store = PendingInputStore()
    private let draftScope = MemoDraft.scope(AppSettings.shared.connectionScope)
    private let timer = Timer.publish(every: 15, on: .main, in: .common).autoconnect()

    private var todayItems: [DayPlanItem] { plan.snapshot?.date == plan.day ? plan.snapshot?.items ?? [] : [] }
    private var tomorrowItems: [DayPlanItem] { tomorrowPlan.snapshot?.date == tomorrowPlan.day ? tomorrowPlan.snapshot?.items ?? [] : [] }
    private var remainingShopping: [ShoppingItem] { (shopping.items ?? []).filter { !$0.done } }
    private var purchased: [ShoppingItem] { (shopping.items ?? []).filter(\.done) }
    private var planCount: Int { todayItems.filter { $0.completedAt == nil }.count + tomorrowItems.count }
    private var busy: Bool { plan.busy || tomorrowPlan.busy || shopping.busy }
    private var text: String { draft?.text.trimmingCharacters(in: .whitespacesAndNewlines) ?? "" }
    private var canSubmit: Bool { !busy && !text.isEmpty && text.count <= 200 }

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    Text("메모").accessibilityAddTraits(.isHeader).frame(width: 1, height: 1).opacity(0.01)
                    entry.padding(.horizontal, AriaTheme.pageInset)
                    ariaLine.padding(.horizontal, AriaTheme.pageInset).padding(.top, 14)
                    filters.padding(.horizontal, 14)
                    list.padding(.horizontal, AriaTheme.pageInset)
                    Spacer().frame(height: 24)
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .refreshable { await refresh() }
        }
        .safeAreaInset(edge: .top, spacing: 0) {
            AriaHeaderBar(onSettings: onSettings).background(AriaTheme.bg).ariaInset(active: isActive)
        }
        .tint(AriaTheme.mint)
        .onAppear {
            draft = store.load(scope: draftScope).first
            takeReturnedDraft()
        }
        .onChange(of: ariaVm.memoChoiceID) { _, _ in takeReturnedDraft() }
        .task(id: "\(isActive)-\(scenePhase == .active)") {
            if isActive, scenePhase == .active { await refresh() }
        }
        .onChange(of: isActive) { _, active in if !active { focused = false } }
        .onChange(of: ariaVm.isSending) { was, sending in
            guard was, !sending, isActive, let card = ariaVm.receipts.first else { return }
            result = card.title + " · " + card.subtitle
            Task { await refresh() }
        }
        .onReceive(timer) { _ in
            if isActive, scenePhase == .active { Task { await refresh() } }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            if isActive, scenePhase == .active { Task { await refresh() } }
        }
    }

    // MARK: 입력

    private var entry: some View {
        VStack(spacing: 0) {
            HStack(alignment: .center, spacing: 2) {
                TextField("뭐든 적어 주세요", text: Binding(get: { draft?.text ?? "" }, set: updateDraft), axis: .vertical)
                    .font(.system(size: 22, weight: .light)).tracking(-0.4)
                    .foregroundStyle(AriaTheme.textPrimary)
                    .lineLimit(1...3)
                    .focused($focused)
                    .padding(.vertical, 12)
                    .frame(minHeight: 54)
                    .accessibilityLabel("메모 입력")
                    .accessibilityIdentifier("memo-draft")
                Button(action: sendToAria) { AriaSendGlyph(enabled: canSubmit && !ariaVm.isSending, busy: ariaVm.isSending) }
                    .buttonStyle(.plain)
                    .disabled(!canSubmit || ariaVm.isSending)
                    .padding(.trailing, -6)
                    .accessibilityLabel("ARIA에게 맡기기")
                    .accessibilityIdentifier("memo-send")
            }
            Rectangle().fill(Color.white.opacity(0.18)).frame(height: 1)
            HStack(spacing: 12) {
                Text(AriaClock.fullDay(Date())).fontWeight(.medium).monospacedDigit().foregroundStyle(Color.white.opacity(0.58))
                Spacer(minLength: 8)
                Text("날짜가 있으면 캘린더로 옮겨요").foregroundStyle(Color.white.opacity(0.45)).lineLimit(1)
            }
            .font(.system(size: 12)).padding(.top, 7)
        }
        .disabled(busy)
    }

    private var ariaLine: some View {
        HStack(alignment: .top, spacing: 10) {
            AriaSmallOrb(diameter: 28, active: ariaVm.isSending)
            VStack(alignment: .leading, spacing: 0) {
                if !text.isEmpty {
                    Text(choosing ? "ARIA가 담을 곳을 정하지 못했어요. 골라 주세요." : "어디에 담을까요? 보내기를 누르면 ARIA가 알아서 나눠요.")
                        .font(.system(size: 15)).tracking(-0.1).lineSpacing(2)
                        .foregroundStyle(AriaTheme.textPrimary).fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 18) {
                        let base: [Destination] = filter == .shopping ? [.shopping, .today, .tomorrow] : [.today, .tomorrow, .shopping]
                        // ARIA가 담을 곳을 못 정했을 때만 '받은 메모'(바탕화면 메모와 같이 보는 곳)를 더한다.
                        let order = choosing ? base + [.inbox] : base
                        ForEach(Array(order.enumerated()), id: \.offset) { index, destination in
                            if index == 0 {
                                Button(label(destination)) { add(to: destination) }
                                    .buttonStyle(AriaCapsuleStyle())
                                    .accessibilityIdentifier("memo-add")
                            } else {
                                Button(label(destination)) { add(to: destination) }
                                    .buttonStyle(AriaTextActionStyle(tint: index == 1 ? AriaTheme.textPrimary : Color.white.opacity(0.55)))
                                    .fontWeight(.semibold)
                                    .accessibilityIdentifier("memo-add-" + key(destination))
                            }
                        }
                    }
                    .disabled(!canSubmit)
                    .padding(.top, 4)
                } else {
                    Text(ariaVm.isSending ? "ARIA가 나누는 중이에요…" : (result ?? "적어 두면 할 일·장보기·일정으로 나눠 담아요."))
                        .font(.system(size: 15)).tracking(-0.1).lineSpacing(2)
                        .foregroundStyle(result == nil && !ariaVm.isSending ? Color.white.opacity(0.7) : AriaTheme.textPrimary)
                        .lineLimit(4).fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("memo-result")
                    if !ariaVm.pendingCaptures.isEmpty {
                        Button("처리 대기 \(ariaVm.pendingCaptures.count)개 확인", action: onCapture)
                            .buttonStyle(AriaTextActionStyle(tint: AriaTheme.amber))
                            .accessibilityIdentifier("open-pending-inputs")
                    } else {
                        Color.clear.frame(height: 10)
                    }
                }
            }
            .padding(.top, 3)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var filters: some View {
        HStack(spacing: 2) {
            filterTab("전체", .all, count: planCount + remainingShopping.count)
            filterTab("할 일", .plan, count: planCount)
            filterTab("장보기", .shopping, count: remainingShopping.count)
            Spacer(minLength: 0)
        }
    }

    private func filterTab(_ label: String, _ value: Filter, count: Int) -> some View {
        AriaUnderlineTab(label: label, count: count, selected: filter == value) { filter = value; openID = nil }
            .padding(.horizontal, 10)
            .accessibilityIdentifier("memo-filter-" + value.rawValue)
    }

    // MARK: 목록

    @ViewBuilder private var list: some View {
        if filter != .shopping {
            section("오늘 할 일", note: GoalReminderClock.dayLabel(plan.day))
            status(error: plan.error, loading: plan.loading && plan.snapshot == nil)
            if todayItems.isEmpty, plan.snapshot != nil { empty("오늘 적어둔 할 일이 없어요.") }
            ForEach(todayItems) { item in
                MemoRow(
                    title: item.title, done: item.completedAt != nil, meta: item.checkLabel, color: AriaTheme.kindTodo,
                    checkLabel: item.title + " 완료", identifier: "memo-plan-" + item.id,
                    checkDisabled: busy || item.completedAt != nil, isOpen: openID == item.id,
                    actions: item.completedAt == nil ? [("내일로 옮기기", { move(item, toTomorrow: true) })] : [],
                    onCheck: { Task { await plan.check(item) } },
                    onToggle: { toggle(item.id) },
                    onDelete: { Task { await plan.delete(item) } }
                )
            }
            if !tomorrowItems.isEmpty || filter == .plan {
                section("내일 할 일", note: GoalReminderClock.dayLabel(tomorrowPlan.day))
                status(error: tomorrowPlan.error, loading: tomorrowPlan.loading && tomorrowPlan.snapshot == nil)
                if tomorrowItems.isEmpty, tomorrowPlan.snapshot != nil { empty("내일 적어둔 할 일이 없어요.") }
                ForEach(tomorrowItems) { item in
                    MemoRow(
                        title: item.title, done: false, meta: nil, color: AriaTheme.kindTodo,
                        checkLabel: item.title + " 완료", identifier: "memo-plan-" + item.id,
                        checkDisabled: true, isOpen: openID == item.id,
                        actions: [("오늘로 옮기기", { move(item, toTomorrow: false) })],
                        onCheck: {}, onToggle: { toggle(item.id) },
                        onDelete: { Task { await tomorrowPlan.delete(item) } }
                    )
                }
            }
        }
        if filter != .plan {
            section("장보기", note: shopping.items == nil ? nil : "\(remainingShopping.count)개 남음")
            status(error: shopping.error, loading: shopping.loading && shopping.items == nil)
            if shopping.items != nil, remainingShopping.isEmpty { empty("장보기 목록이 비었어요.") }
            ForEach(remainingShopping) { item in shoppingRow(item) }
            if !purchased.isEmpty {
                Button { withAnimation(.easeOut(duration: 0.18)) { showPurchased.toggle() } } label: {
                    HStack(spacing: 6) {
                        Text("구매 완료").font(.system(size: 13, weight: .semibold))
                        Text("\(purchased.count)").font(.system(size: 12, weight: .medium)).monospacedDigit().opacity(0.6)
                        Spacer(minLength: 8)
                        Image(systemName: showPurchased ? "chevron.up" : "chevron.down").font(.system(size: 10, weight: .medium)).opacity(0.5)
                    }
                    .foregroundStyle(Color.white.opacity(0.6))
                    .frame(minHeight: 44).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("구매 완료")
                .accessibilityValue(showPurchased ? "펼침" : "접힘")
                .accessibilityIdentifier("memo-purchased")
                if showPurchased { ForEach(purchased) { item in shoppingRow(item) } }
            }
        }
    }

    private func shoppingRow(_ item: ShoppingItem) -> some View {
        MemoRow(
            title: item.item, done: item.done, meta: nil, color: AriaTheme.kindShop,
            checkLabel: item.item + (item.done ? " 구매 완료 취소" : " 구매 완료"), identifier: "memo-shopping-" + item.id,
            checkDisabled: busy, isOpen: openID == item.id, actions: [],
            onCheck: { Task { await shopping.toggle(item) } },
            onToggle: { toggle(item.id) },
            onDelete: { Task { await shopping.delete(item) } }
        )
    }

    private func section(_ title: String, note: String?) -> some View {
        AriaSectionLabel(title: title, detail: note)
            .padding(.top, 10).padding(.bottom, 8)
            .overlay(alignment: .bottom) { Rectangle().fill(Color.white.opacity(0.08)).frame(height: 1) }
            .padding(.bottom, 4)
    }

    private func empty(_ text: String) -> some View {
        Text(text).font(.system(size: 13)).foregroundStyle(Color.white.opacity(0.55))
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
    }

    @ViewBuilder private func status(error: String?, loading: Bool) -> some View {
        if let error {
            HStack {
                Text(error).font(.system(size: 12)).foregroundStyle(AriaTheme.rose)
                Spacer(minLength: 8)
                Button("다시 불러오기") { Task { await refresh() } }.buttonStyle(AriaTextActionStyle(primary: true))
            }
        } else if loading {
            ProgressView().tint(AriaTheme.mint).frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
        }
    }

    // MARK: 동작

    private func label(_ destination: Destination) -> String {
        switch destination {
        case .today: return "오늘 할 일"
        case .tomorrow: return "내일 할 일"
        case .shopping: return "장보기"
        case .inbox: return "받은 메모"
        }
    }

    private func key(_ destination: Destination) -> String {
        switch destination {
        case .today: return "today"
        case .tomorrow: return "tomorrow"
        case .shopping: return "shopping"
        case .inbox: return "inbox"
        }
    }

    private func toggle(_ id: String) {
        withAnimation(.easeOut(duration: 0.18)) { openID = openID == id ? nil : id }
    }

    private func updateDraft(_ value: String) {
        // 글자가 그대로인데 다시 불리는 경우(한글 조합 확정, 포커스 이동)에는 같은 메모로 둔다.
        guard value != (draft?.text ?? "") else { return }
        draft = value.isEmpty ? nil : CaptureItem(text: value, createdAt: Date())
        store.save(draft.map { [$0] } ?? [], scope: draftScope)
        choosing = false
    }

    /// 뷰모델이 입력칸 저장소에 돌려놓은 글을 화면에 올린다.
    private func takeReturnedDraft() {
        guard ariaVm.memoChoiceID != nil else { return }
        ariaVm.memoChoiceID = nil
        draft = store.load(scope: draftScope).first
        choosing = draft != nil
    }

    private func add(to destination: Destination) {
        guard canSubmit, let item = draft else { return }
        let value = text
        Task {
            let saved: Bool
            switch destination {
            case .today: saved = await plan.add(value, requestID: item.id)
            case .tomorrow: saved = await tomorrowPlan.add(value, requestID: item.id)
            case .shopping: saved = await shopping.add(value, requestID: item.id)
            case .inbox: saved = await Self.appendToInbox(value, requestID: item.id)
            }
            guard saved else {
                result = "담지 못했어요. 연결을 확인하고 다시 눌러 주세요."
                return
            }
            if draft?.id == item.id { updateDraft("") }
            focused = false
            result = "‘\(value)’ → \(label(destination))에 담았어요."
            AriaHaptics.success()
        }
    }

    private static func appendToInbox(_ value: String, requestID: UUID) async -> Bool {
        do {
            _ = try await AriaAPI(baseUrl: AppSettings.shared.serverUrl)
                .appendDeskNote(key: "inbox", text: value, requestId: requestID.uuidString)
            return true
        } catch {
            return false
        }
    }

    private func sendToAria() {
        guard canSubmit, !ariaVm.isSending, let item = ariaVm.addPendingCapture(text) else { return }
        updateDraft("")
        focused = false
        result = nil
        ariaVm.sendCapture(item)
    }

    private func move(_ item: DayPlanItem, toTomorrow: Bool) {
        Task {
            let target = toTomorrow ? tomorrowPlan : plan
            let source = toTomorrow ? plan : tomorrowPlan
            // 서버에 옮기기가 없어 새로 넣은 뒤 원래 것을 지운다.
            guard await target.add(item.title, requestID: UUID()) else { return }
            await source.delete(item)
            openID = nil
        }
    }

    private func refresh() async {
        let now = Date()
        let next = GoalReminderClock.calendar.date(byAdding: .day, value: 1, to: now) ?? now
        if plan.day != GoalReminderClock.day(now) { plan.date = now }
        if tomorrowPlan.day != GoalReminderClock.day(next) { tomorrowPlan.date = next }
        if !plan.busy, !plan.loading { await plan.load() }
        if !tomorrowPlan.busy, !tomorrowPlan.loading { await tomorrowPlan.load() }
        await shopping.load()
    }
}

private struct MemoRow: View {
    let title: String
    let done: Bool
    let meta: String?
    let color: Color
    let checkLabel: String
    let identifier: String
    let checkDisabled: Bool
    let isOpen: Bool
    let actions: [(label: String, run: () -> Void)]
    let onCheck: () -> Void
    let onToggle: () -> Void
    let onDelete: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 12) {
                Button(action: onCheck) {
                    AriaCheckCircle(done: done, color: color).frame(width: 26, height: 44).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(checkDisabled)
                .accessibilityLabel(checkLabel)
                .accessibilityValue(meta ?? (done ? "완료" : ""))
                .accessibilityAddTraits(done ? .isSelected : [])
                .accessibilityIdentifier(identifier)

                Button(action: onToggle) {
                    HStack(spacing: 10) {
                        Text(title).font(.system(size: 15, weight: done ? .regular : .medium)).tracking(-0.1)
                            .strikethrough(done)
                            .foregroundStyle(done ? Color.white.opacity(0.45) : AriaTheme.textPrimary)
                            .multilineTextAlignment(.leading)
                        Spacer(minLength: 8)
                        if let meta {
                            Text(meta).font(.system(size: 12, weight: .medium)).monospacedDigit()
                                .foregroundStyle(Color.white.opacity(0.45)).lineLimit(1)
                        }
                        Image(systemName: isOpen ? "chevron.up" : "chevron.down")
                            .font(.system(size: 10, weight: .medium)).foregroundStyle(Color.white.opacity(0.3))
                    }
                    .frame(minHeight: 48).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(title + (isOpen ? " 접기" : " 더 보기"))
            }
            if isOpen {
                HStack(spacing: 22) {
                    ForEach(Array(actions.enumerated()), id: \.offset) { index, action in
                        Button(action.label, action: action.run).buttonStyle(AriaTextActionStyle(primary: index == 0))
                    }
                    Button("삭제", action: onDelete).buttonStyle(AriaTextActionStyle(primary: actions.isEmpty))
                }
                .padding(.leading, 38)
            }
        }
        .overlay(alignment: .bottom) { Rectangle().fill(AriaTheme.hairline).frame(height: 1) }
    }
}
