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
    private enum Section: String {
        case plan, shopping
    }

    let isActive: Bool
    @Environment(\.scenePhase) private var scenePhase
    @StateObject private var plan = DailyPlanViewModel()
    @StateObject private var shopping = ShoppingListModel()
    @State private var section: Section = .plan
    @State private var tomorrow = false
    @State private var showPurchased = false
    private let scope = AppSettings.shared.connectionScope
    private let timer = Timer.publish(every: 15, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(spacing: 0) {
            AriaTopBar()
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text("메모")
                        .font(AriaTheme.editorial(32))
                        .foregroundStyle(AriaTheme.textPrimary)
                        .accessibilityAddTraits(.isHeader)
                    Picker("목록", selection: $section) {
                        Text("할 일").tag(Section.plan)
                        Text("장보기").tag(Section.shopping)
                    }
                    .pickerStyle(.segmented)
                    .accessibilityIdentifier("memo-section")

                    if section == .plan { planList } else { shoppingList }
                }
                .padding(AriaTheme.pageInset)
                .padding(.bottom, 16)
            }
            .scrollDismissesKeyboard(.interactively)
            .refreshable { await refresh() }
        }
        .background(AriaTheme.bg.ignoresSafeArea())
        .tint(AriaTheme.mint)
        .task(id: "\(isActive)-\(section.rawValue)-\(scenePhase == .active)") {
            if isActive, scenePhase == .active { await refresh() }
        }
        .onReceive(timer) { _ in
            if isActive, scenePhase == .active { Task { await refresh() } }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            if isActive, scenePhase == .active { Task { await refresh() } }
        }
    }

    private var planList: some View {
        let items = plan.snapshot?.date == plan.day ? plan.snapshot?.items : nil
        let draftScope = scope + "/memo/plan/" + plan.day
        return VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 8) {
                dayButton("오늘", isTomorrow: false)
                dayButton("내일", isTomorrow: true)
                Spacer()
                Text(GoalReminderClock.dayLabel(plan.day))
                    .font(.subheadline).foregroundStyle(AriaTheme.textSecondary)
            }
            .disabled(plan.busy)

            MemoEntry(scope: draftScope, placeholder: tomorrow ? "내일 할 일 적기" : "오늘 할 일 적기",
                      busy: plan.busy, add: plan.add)
                .id(draftScope)

            listStatus(error: plan.error, loading: plan.loading && items == nil)
            if let items {
                if items.isEmpty {
                    emptyText(tomorrow ? "내일 적어둔 할 일이 없어요." : "오늘 적어둔 할 일이 없어요.")
                }
                if !items.isEmpty {
                    AriaCard {
                        VStack(spacing: 2) {
                            ForEach(items) { item in
                                MemoChecklistRow(
                                    title: item.title, done: item.completedAt != nil, detail: item.checkLabel,
                                    checkLabel: item.title + " 완료", identifier: "memo-plan-" + item.id,
                                    checkDisabled: plan.busy || plan.isFuture || item.completedAt != nil,
                                    busy: plan.busy,
                                    onCheck: { Task { await plan.check(item) } },
                                    onDelete: { Task { await plan.delete(item) } }
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    private var shoppingList: some View {
        let draftScope = scope + "/memo/shopping"
        return VStack(alignment: .leading, spacing: 16) {
            MemoEntry(scope: draftScope, placeholder: "살 것 적기", busy: shopping.busy, add: shopping.add)
                .id(draftScope)
            listStatus(error: shopping.error, loading: shopping.loading && shopping.items == nil)
            if let items = shopping.items {
                let remaining = items.filter { !$0.done }
                let purchased = items.filter(\.done)
                if remaining.isEmpty {
                    emptyText("장보기 목록이 비었어요.")
                } else {
                    shoppingRows(remaining)
                }
                if !purchased.isEmpty {
                    DisclosureGroup("구매 완료", isExpanded: $showPurchased) {
                        shoppingRows(purchased).padding(.top, 12)
                    }
                    .font(.subheadline)
                    .accessibilityIdentifier("memo-purchased")
                }
            }
        }
    }

    private func shoppingRows(_ items: [ShoppingItem]) -> some View {
        AriaCard {
            VStack(spacing: 2) {
                ForEach(items) { item in
                    MemoChecklistRow(
                        title: item.item, done: item.done,
                        checkLabel: item.item + (item.done ? " 구매 완료 취소" : " 구매 완료"),
                        identifier: "memo-shopping-" + item.id, checkDisabled: shopping.busy, busy: shopping.busy,
                        onCheck: { Task { await shopping.toggle(item) } },
                        onDelete: { Task { await shopping.delete(item) } }
                    )
                }
            }
        }
    }

    private func dayButton(_ label: String, isTomorrow: Bool) -> some View {
        Button(label) {
            tomorrow = isTomorrow
            Task { await refresh() }
        }
        .buttonStyle(AriaPillButtonStyle(prominent: tomorrow == isTomorrow))
        .accessibilityAddTraits(tomorrow == isTomorrow ? .isSelected : [])
    }

    @ViewBuilder
    private func listStatus(error: String?, loading: Bool) -> some View {
        if let error {
            HStack {
                Text(error).font(.caption).foregroundStyle(AriaTheme.rose)
                Spacer()
                Button("다시 불러오기") { Task { await refresh() } }
                    .font(.caption)
            }
        } else if loading {
            ProgressView().frame(maxWidth: .infinity)
        }
    }

    private func emptyText(_ text: String) -> some View {
        Text(text).font(.subheadline).foregroundStyle(AriaTheme.textSecondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(16).ariaSurface()
    }

    private func refresh() async {
        if section == .shopping {
            await shopping.load()
        } else if !plan.busy {
            let now = Date()
            let date = GoalReminderClock.calendar.date(byAdding: .day, value: tomorrow ? 1 : 0, to: now) ?? now
            let changedDay = plan.day != GoalReminderClock.day(date)
            if changedDay { plan.date = date }
            if changedDay || !plan.loading { await plan.load() }
        }
    }
}

private struct MemoEntry: View {
    let scope: String
    let placeholder: String
    let busy: Bool
    let add: (String, UUID) async -> Bool
    private let store = PendingInputStore()
    @State private var draft: CaptureItem?
    @FocusState private var focused: Bool

    init(scope: String, placeholder: String, busy: Bool, add: @escaping (String, UUID) async -> Bool) {
        self.scope = scope
        self.placeholder = placeholder
        self.busy = busy
        self.add = add
        _draft = State(initialValue: PendingInputStore().load(scope: scope).first)
    }

    var body: some View {
        HStack(alignment: .bottom, spacing: 10) {
            TextField(placeholder, text: Binding(get: { draft?.text ?? "" }, set: updateDraft), axis: .vertical)
                .font(.body)
                .lineLimit(1...4)
                .focused($focused)
                .padding(.vertical, 11)
                .accessibilityIdentifier("memo-draft")
            Button("추가", action: submit)
                .buttonStyle(AriaPillButtonStyle(prominent: true))
                .disabled(!canSubmit)
                .accessibilityIdentifier("memo-add")
        }
        .padding(12)
        .ariaSurface()
        .disabled(busy)
    }

    private var canSubmit: Bool {
        let text = draft?.text.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return !busy && !text.isEmpty && text.count <= 200
    }

    private func updateDraft(_ text: String) {
        draft = text.isEmpty ? nil : CaptureItem(text: text, createdAt: Date())
        store.save(draft.map { [$0] } ?? [], scope: scope)
    }

    private func submit() {
        guard canSubmit, let item = draft else { return }
        Task {
            if await add(item.text.trimmingCharacters(in: .whitespacesAndNewlines), item.id),
               draft?.id == item.id {
                updateDraft("")
                focused = false
                AriaHaptics.success()
            }
        }
    }
}

private struct MemoChecklistRow: View {
    let title: String
    let done: Bool
    var detail: String? = nil
    let checkLabel: String
    let identifier: String
    let checkDisabled: Bool
    let busy: Bool
    let onCheck: () -> Void
    let onDelete: () -> Void

    var body: some View {
        HStack(spacing: 4) {
            Button(action: onCheck) {
                HStack(spacing: 12) {
                    Image(systemName: done ? "checkmark.circle.fill" : "circle")
                        .font(.system(size: 23))
                        .foregroundStyle(done ? AriaTheme.mint : AriaTheme.textSecondary)
                        .frame(width: 44, height: 44)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(title).font(.body).strikethrough(done)
                            .foregroundStyle(done ? AriaTheme.textSecondary : AriaTheme.textPrimary)
                            .multilineTextAlignment(.leading)
                        if let detail {
                            Text(detail).font(.caption).foregroundStyle(AriaTheme.textSecondary)
                        }
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(checkDisabled)
            .accessibilityLabel(checkLabel)
            .accessibilityValue(detail ?? (done ? "완료" : ""))
            .accessibilityAddTraits(done ? .isSelected : [])
            .accessibilityIdentifier(identifier)

            Menu {
                Button("삭제", role: .destructive, action: onDelete)
            } label: {
                Image(systemName: "ellipsis")
                    .foregroundStyle(AriaTheme.textSecondary)
                    .frame(width: 44, height: 44)
            }
            .disabled(busy)
            .accessibilityLabel(title + " 더 보기")
        }
    }
}
