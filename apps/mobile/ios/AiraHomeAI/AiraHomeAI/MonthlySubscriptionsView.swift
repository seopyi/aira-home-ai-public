import SwiftUI

private struct MonthlySubscription: Codable, Hashable, Identifiable {
    let id: UUID
    let name: String
    let amount: Int
    let billingDay: Int?
    let note: String
    // 바탕화면에서 정하는 값. 이 화면은 보여 주기만 하고 고치지 않는다 (서버와 맞추기 전에 저장한 항목에는 없다).
    var currency: String? = nil
    var cycle: String? = nil
    var active: Bool? = nil

    var billingLabel: String {
        let every = cycle == "year" ? "매년" : "매월"
        return (billingDay.map { "\(every) \($0)일" } ?? "결제일 미정") + (active == false ? " · 중지" : "")
    }

    var priceLabel: String {
        guard let currency, currency != "KRW" else { return Self.won(amount) }
        return "\(amount.formatted()) \(currency)"
    }

    /// 매달 나가는 원화 금액. 중지했거나 원화가 아닌 구독은 합계에 넣지 않고, 연간 결제는 12로 나눈다.
    var monthlyWon: Int {
        guard active != false, currency == nil || currency == "KRW" else { return 0 }
        return cycle == "year" ? amount / 12 : amount
    }

    /// 서버와 견줄 때 쓰는 모습. 이 값이 같으면 같은 내용이다.
    var fingerprint: String {
        [name, String(amount), String(billingDay ?? 0), note, currency ?? "KRW", cycle ?? "month", active == false ? "0" : "1"]
            .joined(separator: "\u{1F}")
    }

    static func won(_ amount: Int) -> String {
        "\(amount.formatted(.number.locale(Locale(identifier: "ko_KR"))))원"
    }
}

private extension MonthlySubscription {
    /// 서버가 준 한 줄. 금액은 이 화면이 다루는 정수로 맞춘다.
    init?(server row: [String: Any]) {
        guard let text = row["id"] as? String, let id = UUID(uuidString: text), let name = row["name"] as? String,
              let amount = (row["amount"] as? NSNumber)?.doubleValue else { return nil }
        self.init(id: id, name: name, amount: Int(amount.rounded()), billingDay: row["billing_day"] as? Int,
                  note: row["note"] as? String ?? "", currency: row["currency"] as? String,
                  cycle: row["cycle"] as? String, active: row["active"] as? Bool)
    }
}

struct MonthlySubscriptionsView: View {
    private enum EditorRoute: Hashable {
        case add
        case edit(MonthlySubscription)
    }

    @Environment(\.dismiss) private var dismiss
    @AppStorage private var stored: Data
    // 항목마다 서버와 마지막으로 맞춘 모습. 어느 쪽에서 더하고 고치고 지웠는지 가리는 데 쓴다.
    @AppStorage private var synced: Data
    @State private var editor: EditorRoute?
    @State private var syncing = false
    @State private var again = false
    @State private var inStep = false
    private let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)

    init(connectionScope: String) {
        _stored = AppStorage(wrappedValue: Data(), "aria_monthly_subscriptions_v1." + connectionScope)
        _synced = AppStorage(wrappedValue: Data(), "aria_monthly_subscriptions_synced_v1." + connectionScope)
    }

    private var subscriptions: [MonthlySubscription]? {
        stored.isEmpty ? [] : try? JSONDecoder().decode([MonthlySubscription].self, from: stored)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let subscriptions {
                        summary(subscriptions)
                        if subscriptions.isEmpty {
                            Text("아직 등록한 월정액이 없어요.")
                                .font(.subheadline)
                                .foregroundStyle(AriaTheme.textSecondary)
                        } else {
                            ForEach(ordered(subscriptions)) { subscription in
                                Button { editor = .edit(subscription) } label: {
                                    subscriptionRow(subscription)
                                }
                                .buttonStyle(.plain)
                                .accessibilityIdentifier("monthly-subscription-row")
                            }
                        }
                        Text(inStep ? "바탕화면과 같은 목록이에요." : "이 iPhone에 저장돼요. 서버에 연결되면 바탕화면과 맞춰요.")
                            .accessibilityIdentifier("monthly-subscription-sync")
                            .font(.footnote)
                            .foregroundStyle(AriaTheme.textSecondary)
                    } else {
                        Text("저장된 월정액을 불러오지 못했어요.")
                            .foregroundStyle(AriaTheme.textSecondary)
                    }
                }
                .padding(AriaTheme.pageInset)
                .frame(maxWidth: 620)
                .frame(maxWidth: .infinity)
            }
            .background(AriaTheme.bg)
            .navigationTitle("월정액")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("닫기") { dismiss() } }
                ToolbarItem(placement: .primaryAction) {
                    Button("추가", systemImage: "plus") { editor = .add }
                        .accessibilityIdentifier("add-monthly-subscription")
                        .disabled(subscriptions == nil)
                }
            }
            .navigationDestination(item: $editor) { route in
                switch route {
                case .add:
                    MonthlySubscriptionEditor(subscription: nil, save: save, remove: remove)
                case .edit(let subscription):
                    MonthlySubscriptionEditor(subscription: subscription, save: save, remove: remove)
                }
            }
        }
        .tint(AriaTheme.mint)
        .task { await sync() }
    }

    /// 서버(바탕화면과 함께 쓰는 목록)와 맞춘다. 실패하면 이 iPhone의 목록은 그대로 두고 다음에 다시 맞춘다.
    private func sync() async {
        // 맞추는 중에 또 불리면(방금 저장·삭제) 끝난 뒤 한 번 더 맞춘다.
        if syncing { again = true; return }
        syncing = true
        defer { syncing = false }
        for _ in 0..<4 {
            again = false
            if await syncOnce(), !again { return }
        }
    }

    /// 한 번 맞춘다. 맞추는 사이에 이 iPhone의 목록이 바뀌었으면 아무것도 저장하지 않고 false를 돌려준다.
    private func syncOnce() async -> Bool {
        let before = stored
        guard var mine = subscriptions else { return true }
        let rows: [[String: Any]]
        do { rows = try await api.deskSubscriptions() } catch {
            inStep = false
            return true
        }
        var theirs: [UUID: MonthlySubscription] = [:]
        for row in rows {
            if let item = MonthlySubscription(server: row) { theirs[item.id] = item }
        }
        var known = (try? JSONDecoder().decode([String: String].self, from: synced)) ?? [:]
        let local = Dictionary(mine.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        let ids = Set(theirs.keys).union(local.keys).union(known.keys.compactMap { UUID(uuidString: $0) })
        var failed = false
        for id in ids {
            let key = id.uuidString.lowercased()
            let was = known[key]
            do {
                switch (theirs[id], local[id]) {
                case (let server?, nil):
                    if was != nil {                       // 여기서 지웠다
                        try await api.deleteDeskSubscription(id: key)
                        known[key] = nil
                    } else {                              // 바탕화면에서 새로 등록했다
                        mine.append(server)
                        known[key] = server.fingerprint
                    }
                case (nil, let item?):
                    if was != nil {                       // 바탕화면에서 지웠다
                        mine.removeAll { $0.id == id }
                        known[key] = nil
                    } else {                              // 여기서 새로 등록했다
                        try await api.saveDeskSubscription(id: key, name: item.name, amount: item.amount, billingDay: item.billingDay, note: item.note)
                        known[key] = item.fingerprint
                    }
                case (let server?, let item?):
                    if server.fingerprint == item.fingerprint {
                        known[key] = server.fingerprint
                    } else if was == server.fingerprint {  // 여기서 고쳤다
                        // 서버의 금액이 소수(예: 9.99달러)일 수 있어, 금액을 바꾸지 않았으면 보내지 않는다.
                        try await api.saveDeskSubscription(id: key, name: item.name, amount: item.amount == server.amount ? nil : item.amount,
                                                           billingDay: item.billingDay, note: item.note)
                        known[key] = item.fingerprint
                    } else {                              // 바탕화면에서 고쳤다 (양쪽에서 고쳤으면 서버 것을 따른다)
                        mine = mine.map { $0.id == id ? server : $0 }
                        known[key] = server.fingerprint
                    }
                case (nil, nil):
                    known[key] = nil
                }
            } catch {
                // 이 항목만 다음으로 미룬다 (예: 서버가 받지 않는 긴 이름). 나머지는 계속 맞춘다.
                failed = true
            }
        }
        // 서버에 이미 보낸 것은 다음 번에 "같은 내용"으로 확인되므로, 여기서 버려도 다시 보내지 않는다.
        guard stored == before else { return false }
        if mine != subscriptions { _ = persist(mine) }
        if let data = try? JSONEncoder().encode(known) { synced = data }
        inStep = !failed
        return true
    }

    private func summary(_ items: [MonthlySubscription]) -> some View {
        AriaCard {
            VStack(alignment: .leading, spacing: 6) {
                Text("매달 나가는 금액")
                    .font(.subheadline)
                    .foregroundStyle(AriaTheme.textSecondary)
                Text(MonthlySubscription.won(items.reduce(0) { $0 + $1.monthlyWon }))
                    .font(.title.bold().monospacedDigit())
                    .foregroundStyle(AriaTheme.mint)
                    .accessibilityIdentifier("monthly-subscription-total")
                Text("등록한 월정액 \(items.count)개")
                    .font(.footnote)
                    .foregroundStyle(AriaTheme.textSecondary)
            }
        }
    }

    private func subscriptionRow(_ item: MonthlySubscription) -> some View {
        AriaCard {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 5) {
                    Text(item.name).font(.headline).foregroundStyle(AriaTheme.textPrimary)
                    Text("\(item.priceLabel) · \(item.billingLabel)")
                        .font(.subheadline)
                        .foregroundStyle(AriaTheme.textSecondary)
                    if !item.note.isEmpty {
                        Text(item.note).font(.footnote).foregroundStyle(AriaTheme.textSecondary)
                    }
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(AriaTheme.textDim)
                    .accessibilityHidden(true)
            }
        }
        .contentShape(Rectangle())
    }

    private func ordered(_ items: [MonthlySubscription]) -> [MonthlySubscription] {
        items.sorted {
            let left = $0.billingDay ?? 32
            let right = $1.billingDay ?? 32
            if left != right { return left < right }
            return $0.name.localizedStandardCompare($1.name) == .orderedAscending
        }
    }

    private func save(_ item: MonthlySubscription) -> Bool {
        guard var items = subscriptions else { return false }
        if let index = items.firstIndex(where: { $0.id == item.id }) {
            items[index] = item
        } else {
            items.append(item)
        }
        guard persist(items) else { return false }
        Task { await sync() }
        return true
    }

    private func remove(_ id: UUID) -> Bool {
        guard let items = subscriptions else { return false }
        guard persist(items.filter { $0.id != id }) else { return false }
        Task { await sync() }
        return true
    }

    private func persist(_ items: [MonthlySubscription]) -> Bool {
        guard let data = try? JSONEncoder().encode(items) else { return false }
        stored = data
        return true
    }
}

private struct MonthlySubscriptionEditor: View {
    @Environment(\.dismiss) private var dismiss
    let subscription: MonthlySubscription?
    let save: (MonthlySubscription) -> Bool
    let remove: (UUID) -> Bool

    @State private var name: String
    @State private var amount: String
    @State private var billingDay: String
    @State private var note: String
    @State private var confirmingDelete = false
    @State private var showError = false

    init(subscription: MonthlySubscription?, save: @escaping (MonthlySubscription) -> Bool, remove: @escaping (UUID) -> Bool) {
        self.subscription = subscription
        self.save = save
        self.remove = remove
        _name = State(initialValue: subscription?.name ?? "")
        _amount = State(initialValue: subscription.map { String($0.amount) } ?? "")
        _billingDay = State(initialValue: subscription?.billingDay.map { String($0) } ?? "")
        _note = State(initialValue: subscription?.note ?? "")
    }

    private var cleanName: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var cleanDay: String { billingDay.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var parsedDay: Int? { Int(cleanDay).flatMap { (1...31).contains($0) ? $0 : nil } }
    private var parsedAmount: Int? {
        let raw = amount.trimmingCharacters(in: .whitespacesAndNewlines)
        let value = raw.replacingOccurrences(of: ",", with: "")
        guard value.utf8.allSatisfy({ (48...57).contains($0) }),
              let number = Int(value), number <= 1_000_000_000_000,
              !raw.contains(",") || raw == number.formatted(.number.locale(Locale(identifier: "ko_KR"))) else { return nil }
        return number
    }

    var body: some View {
        Form {
            Section("구독 이름") {
                TextField("예: 넷플릭스", text: $name)
                    .accessibilityLabel("구독 이름")
                    .accessibilityIdentifier("monthly-subscription-name")
            }
            Section("월 결제 금액") {
                HStack {
                    TextField("예: 17000", text: $amount)
                        .keyboardType(.numberPad)
                        .accessibilityLabel("월 결제 금액")
                        .accessibilityIdentifier("monthly-subscription-amount")
                    Text("원").foregroundStyle(AriaTheme.textSecondary)
                }
                if !amount.isEmpty && parsedAmount == nil {
                    Text("금액을 원 단위 숫자로 입력해 주세요.").foregroundStyle(AriaTheme.rose)
                }
            }
            Section("매월 결제일 (선택)") {
                HStack {
                    TextField("예: 15", text: $billingDay)
                        .keyboardType(.numberPad)
                        .accessibilityLabel("매월 결제일")
                        .accessibilityIdentifier("monthly-subscription-day")
                    Text("일").foregroundStyle(AriaTheme.textSecondary)
                }
                if !cleanDay.isEmpty && parsedDay == nil {
                    Text("1일부터 31일 사이로 입력해 주세요.").foregroundStyle(AriaTheme.rose)
                }
            }
            Section("메모 (선택)") {
                TextField("예: 가족과 함께 쓰는 요금제", text: $note, axis: .vertical)
                    .lineLimit(2...5)
                    .accessibilityLabel("메모")
            }
            if subscription != nil {
                Section {
                    Button("월정액 삭제", role: .destructive) { confirmingDelete = true }
                        .foregroundStyle(AriaTheme.rose)
                }
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .scrollContentBackground(.hidden)
        .background(AriaTheme.bg)
        .navigationTitle(subscription == nil ? "월정액 추가" : "월정액 수정")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                Button("저장") {
                    guard let parsedAmount else { return }
                    let item = MonthlySubscription(id: subscription?.id ?? UUID(), name: cleanName,
                        amount: parsedAmount, billingDay: parsedDay,
                        note: note.trimmingCharacters(in: .whitespacesAndNewlines),
                        currency: subscription?.currency, cycle: subscription?.cycle, active: subscription?.active)
                    if save(item) { dismiss() } else { showError = true }
                }
                .disabled(cleanName.isEmpty || parsedAmount == nil || (!cleanDay.isEmpty && parsedDay == nil))
                .accessibilityIdentifier("monthly-subscription-save")
            }
        }
        .alert("이 월정액을 삭제할까요?", isPresented: $confirmingDelete) {
            Button("취소", role: .cancel) {}
            Button("삭제", role: .destructive) {
                guard let subscription else { return }
                if remove(subscription.id) { dismiss() } else { showError = true }
            }
        }
        .alert("변경 내용을 저장하지 못했어요.", isPresented: $showError) {
            Button("확인", role: .cancel) {}
        }
    }
}
