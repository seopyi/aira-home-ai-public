import SwiftUI

private struct MonthlySubscription: Codable, Hashable, Identifiable {
    let id: UUID
    let name: String
    let amount: Int
    let billingDay: Int?
    let note: String

    var billingLabel: String {
        billingDay.map { "매월 \($0)일" } ?? "결제일 미정"
    }

    static func won(_ amount: Int) -> String {
        "\(amount.formatted(.number.locale(Locale(identifier: "ko_KR"))))원"
    }
}

struct MonthlySubscriptionsView: View {
    private enum EditorRoute: Hashable {
        case add
        case edit(MonthlySubscription)
    }

    @Environment(\.dismiss) private var dismiss
    @AppStorage private var stored: Data
    @State private var editor: EditorRoute?

    init(connectionScope: String) {
        _stored = AppStorage(wrappedValue: Data(), "aria_monthly_subscriptions_v1." + connectionScope)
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
                        Text("이 iPhone에 저장돼요.")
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
    }

    private func summary(_ items: [MonthlySubscription]) -> some View {
        AriaCard {
            VStack(alignment: .leading, spacing: 6) {
                Text("매달 나가는 금액")
                    .font(.subheadline)
                    .foregroundStyle(AriaTheme.textSecondary)
                Text(MonthlySubscription.won(items.reduce(0) { $0 + $1.amount }))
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
                    Text("\(MonthlySubscription.won(item.amount)) · \(item.billingLabel)")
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
        return persist(items)
    }

    private func remove(_ id: UUID) -> Bool {
        guard let items = subscriptions else { return false }
        return persist(items.filter { $0.id != id })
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
                        note: note.trimmingCharacters(in: .whitespacesAndNewlines))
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
