import Foundation
import Combine

struct ChatMessage: Identifiable {
    let id: UUID
    let role: String
    let content: String
    let createdAt: String

    var isUser: Bool { role == "user" }

    // The current API omits message IDs. Reuse identities across polling without
    // collapsing repeated messages that have the same text and timestamp.
    static func decodeHistory(_ rows: [[String: Any]], reusing previous: [ChatMessage]) -> [ChatMessage] {
        var reused = Set<UUID>()
        return rows.compactMap { row in
            guard let role = row["role"] as? String,
                  ["user", "assistant"].contains(role),
                  let content = row["content"] as? String,
                  !content.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
            let createdAt = row["created_at"] as? String ?? ""
            let existing = previous.first {
                !reused.contains($0.id) && $0.role == role && $0.content == content && $0.createdAt == createdAt
            }
            let id = existing?.id ?? UUID()
            reused.insert(id)
            return ChatMessage(id: id, role: role, content: content, createdAt: createdAt)
        }
    }
    var dayKey: String {
        guard let date = ScheduleClock.parse(createdAt) else { return "" }
        return GoalReminderClock.day(date)
    }

    var dateAndTime: String {
        if let date = ScheduleClock.parse(createdAt) {
            return GoalReminderClock.day(date).replacingOccurrences(of: "-", with: ".") + " · " + shortTime
        }
        guard createdAt.count >= 16 else { return createdAt }
        let date = String(createdAt.prefix(10)).replacingOccurrences(of: "-", with: ".")
        return "\(date) · \(shortTime)"
    }

    var shortTime: String {
        if let date = ScheduleClock.parse(createdAt) { return GoalReminderClock.string(date) }
        guard createdAt.count >= 16 else { return "" }
        let idx = createdAt.index(createdAt.startIndex, offsetBy: 11)
        let end = createdAt.index(idx, offsetBy: 5, limitedBy: createdAt.endIndex) ?? createdAt.endIndex
        return String(createdAt[idx..<end])
    }
}

struct ReceiptCard: Identifiable {
    let id: UUID
    let title: String
    let subtitle: String

    init(title: String, subtitle: String, id: UUID = UUID()) {
        self.id = id
        self.title = title
        self.subtitle = subtitle
    }
}

struct UrgentItem {
    let title: String
    let timeDescription: String
}

enum AriaConnectionState: Equatable {
    case checking
    case connected
    case offline
    case authenticationRequired

    var label: String {
        switch self {
        case .checking: return "서버 확인 중"
        case .connected: return "서버 연결됨"
        case .offline: return "오프라인"
        case .authenticationRequired: return "연결 키 확인 필요"
        }
    }
}

struct TodayHomeSnapshot {
    let eventCount: Int
    let taskCount: Int
    let alarmCount: Int
    let scheduleLine: String
    let remindersLine: String
    let notesLine: String
    let tasks: [[String: Any]]
    let events: [[String: Any]]
    let alarms: [[String: Any]]
    let condition: ConditionSummary?
    var conditionScore: Int? { condition?.estimatedTotal }
    let waterCups: Int
    let waterMl: Int?
    let latestWeightKg: Double?
    let lastSleepMinutes: Int?
}

@MainActor
class AriaViewModel: ObservableObject {
    @Published var homeSnapshot: TodayHomeSnapshot?
    @Published var homeStatusMessage = "ARIA와 연결하는 중이에요."
    @Published var receipts: [ReceiptCard] = []
    @Published var isSending = false
    @Published var streamingText = ""
    @Published var urgentItem: UrgentItem? = nil
    @Published var pendingCaptures: [CaptureItem] = []
    /// ARIA가 담을 곳을 정하지 못해 메모 입력칸으로 돌려보낸 글. 메모 탭이 받아 가면 nil로 비운다.
    @Published var memoChoiceID: UUID?
    @Published var composerDraft = "" {
        didSet { pendingStore.saveDraft(composerDraft, scope: scope, channel: .conversation) }
    }
    @Published var captureDraft = "" {
        didSet { pendingStore.saveDraft(captureDraft, scope: scope, channel: .capture) }
    }
    @Published var chatHistory: [ChatMessage] = []
    @Published var connectionState: AriaConnectionState = .checking
    @Published var dailyQuote: DailyQuoteResponse?
    @Published var dailyQuoteError: String?

    private let settings: AppSettings
    private var isLoadingToday = false
    private var todayRevision = 0
    private var refreshTodayAfterCurrent = false
    private var isLoadingHistory = false
    private var isLoadingQuote = false
    private var nextQuoteRefreshAt = Date.distantPast
    private var scope: String
    private let pendingStore: PendingInputStore
    private var sendTask: Task<Void, Never>?
    private var activeRequestId: UUID?
    private var settingsSubscription: AnyCancellable?
    private var nextRefreshAt = Date.distantPast
    private var connectionFailures = 0
    private var taskWrites: Set<String> = []
    let sessionId = UUID().uuidString

    init(settings: AppSettings? = nil, pendingStore: PendingInputStore? = nil) {
        let settings = settings ?? .shared
        let pendingStore = pendingStore ?? PendingInputStore()
        self.settings = settings
        self.scope = settings.connectionScope
        self.pendingStore = pendingStore
        self.pendingCaptures = pendingStore.load(scope: scope)
        self.composerDraft = pendingStore.loadDraft(scope: scope, channel: .conversation)
        self.captureDraft = pendingStore.loadDraft(scope: scope, channel: .capture)
        settingsSubscription = settings.$serverUrl.combineLatest(settings.$userId)
            .sink { [weak self] url, user in self?.changeScope(url + "\n" + user) }
    }

    var api: AriaAPI { AriaAPI(baseUrl: settings.serverUrl, userId: settings.userId) }

    private func changeScope(_ next: String) {
        guard next != scope else { return }
        sendTask?.cancel()
        activeRequestId = nil
        isSending = false
        streamingText = ""
        scope = next
        pendingCaptures = pendingStore.load(scope: next)
        composerDraft = pendingStore.loadDraft(scope: next, channel: .conversation)
        captureDraft = pendingStore.loadDraft(scope: next, channel: .capture)
        nextRefreshAt = .distantPast
        connectionFailures = 0
        homeSnapshot = nil
        dailyQuote = nil
        dailyQuoteError = nil
        nextQuoteRefreshAt = .distantPast
        urgentItem = nil
        chatHistory = []
        receipts = []
        connectionState = .checking
        homeStatusMessage = "접속 설정을 확인하는 중이에요."
    }

    func loadChatHistory() {
        guard !isLoadingHistory, connectionState == .connected else { return }
        isLoadingHistory = true
        let context = api
        let startingScope = scope
        Task {
            defer { isLoadingHistory = false }
            do {
                let raw = try await context.chatHistory()
                guard scope == startingScope else { return }
                chatHistory = ChatMessage.decodeHistory(raw, reusing: chatHistory)
            } catch {
                // 서버 오프라인 시 기존 receipts 유지
            }
        }
    }

    func refreshDailyQuote(force: Bool = false) {
        let today = DailyQuoteResponse.koreaDate()
        if let previous = dailyQuote, previous.date != today { dailyQuote = nil }
        guard !isLoadingQuote, force || (dailyQuote == nil && Date() >= nextQuoteRefreshAt) else { return }
        isLoadingQuote = true
        let context = api
        let startingScope = scope
        Task {
            defer { isLoadingQuote = false }
            do {
                let result = try await context.dailyQuote()
                guard scope == startingScope else { return }
                guard result.date == DailyQuoteResponse.koreaDate(),
                      (result.status == "available" && result.quote != nil)
                        || (result.status == "exhausted" && result.quote == nil) else {
                    throw AriaError.invalidResponse
                }
                dailyQuote = result
                dailyQuoteError = nil
                nextQuoteRefreshAt = .distantPast
            } catch {
                guard scope == startingScope else { return }
                dailyQuoteError = error.localizedDescription
                nextQuoteRefreshAt = Date().addingTimeInterval(60)
            }
        }
    }

    func refreshTodayLine(force: Bool = false) {
        guard !isLoadingToday else {
            if force { todayRevision += 1; refreshTodayAfterCurrent = true }
            return
        }
        guard force || Date() >= nextRefreshAt else { return }
        isLoadingToday = true
        let context = api
        let startingScope = scope
        let startingRevision = todayRevision
        Task {
            defer {
                isLoadingToday = false
                if refreshTodayAfterCurrent {
                    refreshTodayAfterCurrent = false
                    refreshTodayLine(force: true)
                }
            }
            do {
                let today = try await context.today()
                guard scope == startingScope, todayRevision == startingRevision else { return }
                let snap = buildHomeSnapshot(today)
                homeSnapshot = snap
                homeStatusMessage = emotionalStatus(snap)
                urgentItem = buildUrgentItem(today)
                connectionState = .connected
                connectionFailures = 0
                nextRefreshAt = .distantPast
                loadChatHistory()
            } catch {
                guard scope == startingScope, todayRevision == startingRevision else { return }
                connectionFailures += 1
                nextRefreshAt = Date().addingTimeInterval(min(60, pow(2, Double(min(connectionFailures, 5))) * 2))
                let code = (error as? AriaError)
                if case .httpError(let status) = code, [401, 403, 302].contains(status) {
                    connectionState = .authenticationRequired
                    homeStatusMessage = "설정에서 연결 키를 등록하거나 다시 확인해 주세요."
                } else {
                    connectionState = .offline
                    homeStatusMessage = "서버 연결을 기다려요. 표시된 기록은 마지막 확인 내용이에요."
                }
            }
        }
    }

    @discardableResult
    func addPendingCapture(_ text: String, channel: InputChannel = .capture) -> CaptureItem? {
        guard pendingCaptures.count < 50 else {
            receipts.insert(ReceiptCard(title: "처리 대기", subtitle: "대기 입력 50개를 먼저 확인해 주세요."), at: 0)
            return nil
        }
        let item = CaptureItem(text: text, createdAt: Date(), channel: channel)
        pendingCaptures.insert(item, at: 0)
        pendingStore.save(pendingCaptures, scope: scope)
        return item
    }

    func removeCapture(_ item: CaptureItem) {
        pendingCaptures.removeAll { $0.id == item.id }
        pendingStore.save(pendingCaptures, scope: scope)
    }

    /// 메모 탭 입력칸이 비어 있을 때만 옮긴다. 쓰던 글을 덮어쓰지 않도록, 아니면 처리 대기에 남긴다.
    private func returnToMemoDraft(_ item: CaptureItem) -> Bool {
        let draftScope = MemoDraft.scope(scope)
        let current = pendingStore.load(scope: draftScope).first?.text.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard current.isEmpty else { return false }
        pendingStore.save([CaptureItem(id: item.id, text: item.text, createdAt: Date())], scope: draftScope)
        removeCapture(item)
        memoChoiceID = item.id
        return true
    }

    @discardableResult
    func send(_ text: String) -> Bool {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isSending,
              let item = addPendingCapture(trimmed, channel: .conversation) else { return false }
        sendConversation(item)
        return true
    }

    func retry(_ item: CaptureItem) {
        guard !isSending, pendingCaptures.contains(where: { $0.id == item.id }) else { return }
        guard Date().timeIntervalSince(item.createdAt) < 86400 else {
            recoverLifeCapture(item)
            return
        }
        if item.channel == .conversation { sendConversation(item) }
        else { sendCapture(item) }
    }

    private func recoverLifeCapture(_ item: CaptureItem) {
        isSending = true
        activeRequestId = item.id
        let startingScope = scope
        let context = api
        sendTask = Task {
            defer {
                if activeRequestId == item.id {
                    activeRequestId = nil
                    isSending = false
                }
            }
            do {
                let result = try await context.recoverLifeCapture(item)
                try Task.checkCancellation()
                guard scope == startingScope else { return }
                let saved = result["saved"] as? Bool == true
                let answer = result["answer"] as? String ?? "원래 입력의 기록 여부를 확인해 주세요."
                receipts.insert(ReceiptCard(title: saved ? "생활 기록 확인" : "목록 확인 필요", subtitle: answer), at: 0)
                if saved {
                    removeCapture(item)
                    refreshTodayLine()
                    AriaHaptics.success()
                }
            } catch {
                guard scope == startingScope, !Task.isCancelled else { return }
                receipts.insert(ReceiptCard(title: "다시 확인 필요", subtitle: error.localizedDescription), at: 0)
                AriaHaptics.error()
            }
        }
    }

    private func sendConversation(_ item: CaptureItem) {
        guard !isSending else { return }
        isSending = true
        activeRequestId = item.id
        streamingText = ""
        let startingScope = scope
        let context = api

        // 스트리밍 자리 확보용 카드 먼저 삽입 (고정 id로 관리)
        let cardId = UUID()
        receipts.insert(ReceiptCard(title: "ARIA", subtitle: "…", id: cardId), at: 0)

        sendTask = Task {
            defer {
                if activeRequestId == item.id {
                    activeRequestId = nil
                    isSending = false
                    streamingText = ""
                }
            }
            var accumulated = ""
            do {
                for try await delta in context.assistantStream(text: item.text, sessionId: sessionId, requestId: item.id.uuidString) {
                    try Task.checkCancellation()
                    guard scope == startingScope else { return }
                    accumulated += delta
                    streamingText = accumulated
                    if let idx = receipts.firstIndex(where: { $0.id == cardId }) {
                        receipts[idx] = ReceiptCard(title: "ARIA", subtitle: accumulated, id: cardId)
                    }
                }
                try Task.checkCancellation()
                guard scope == startingScope else { return }
                if let idx = receipts.firstIndex(where: { $0.id == cardId }) {
                    receipts[idx] = ReceiptCard(
                        title: "ARIA",
                        subtitle: accumulated.isEmpty ? "응답이 없어요." : accumulated,
                        id: cardId
                    )
                }
                AriaHaptics.success()
                removeCapture(item)
                refreshTodayLine()
                loadChatHistory()
            } catch {
                guard scope == startingScope, !Task.isCancelled else { return }
                if let idx = receipts.firstIndex(where: { $0.id == cardId }) {
                    receipts[idx] = ReceiptCard(title: "다시 확인 필요", subtitle: error.localizedDescription + "\n입력은 처리 대기에 보관했어요.", id: cardId)
                }
                AriaHaptics.error()
            }
        }
    }

    func sendCapture(_ item: CaptureItem, onDone: (() -> Void)? = nil) {
        guard !isSending else { return }
        isSending = true
        activeRequestId = item.id
        let startingScope = scope
        let context = api
        sendTask = Task {
            defer { if activeRequestId == item.id { activeRequestId = nil; isSending = false } }
            do {
                let result = try await context.capture(text: item.text, requestId: item.id.uuidString)
                try Task.checkCancellation()
                guard scope == startingScope else { return }
                let answer = result["answer"] as? String ?? "처리했어요."
                guard result["saved"] as? Bool == true else {
                    if result["intent"] as? String == "capture_choose", returnToMemoDraft(item) {
                        receipts.insert(ReceiptCard(title: "담을 곳 선택", subtitle: "메모 입력칸에 돌려놨어요. 담을 곳을 골라 주세요."), at: 0)
                    } else {
                        receipts.insert(ReceiptCard(title: "추가 확인 필요", subtitle: answer), at: 0)
                    }
                    onDone?()
                    return
                }
                let intent = result["intent"] as? String ?? ""
                let title = intentLabel(intent)

                receipts.insert(ReceiptCard(title: title, subtitle: answer), at: 0)
                removeCapture(item)
                refreshTodayLine()
                AriaHaptics.success()
                onDone?()
            } catch {
                guard scope == startingScope, !Task.isCancelled else { return }
                receipts.insert(ReceiptCard(title: "캡처 실패", subtitle: error.localizedDescription), at: 0)
                AriaHaptics.error()
                onDone?()
            }
        }
    }

    func completeTask(_ task: [String: Any]) {
        guard let id = task["id"] as? String else { return }
        guard taskWrites.insert(id).inserted else { return }
        let context = api
        let startingScope = scope
        Task {
            defer { taskWrites.remove(id) }
            do {
                _ = try await context.completeTask(id)
                guard scope == startingScope else { return }
                refreshTodayLine()
            } catch {
                guard scope == startingScope else { return }
                receipts.insert(ReceiptCard(title: "완료 실패", subtitle: error.localizedDescription), at: 0)
            }
        }
    }

    func deleteTask(_ task: [String: Any]) {
        guard let id = task["id"] as? String else { return }
        guard taskWrites.insert(id).inserted else { return }
        let context = api
        let startingScope = scope
        Task {
            defer { taskWrites.remove(id) }
            do {
                _ = try await context.deleteTask(id)
                guard scope == startingScope else { return }
                refreshTodayLine()
            } catch {
                guard scope == startingScope else { return }
                receipts.insert(ReceiptCard(title: "삭제 실패", subtitle: error.localizedDescription), at: 0)
            }
        }
    }

    private func intentLabel(_ intent: String) -> String {
        switch intent {
        case "event_add":    return "일정 추가됨"
        case "event_update": return "일정 수정됨"
        case "event_delete": return "일정 삭제됨"
        case "alarm_add":    return "알람 추가됨"
        case "alarm_cancel": return "알람 취소됨"
        case "task_add":     return "할일 추가됨"
        case "task_done":    return "할일 완료됨"
        case "memo":         return "메모 저장됨"
        case "shopping_add": return "장보기"
        default:             return "처리됨"
        }
    }

    // MARK: - Private

    private func buildHomeSnapshot(_ today: [String: Any]) -> TodayHomeSnapshot {
        let events = today["events"] as? [[String: Any]] ?? []
        let tasks  = today["tasks"]  as? [[String: Any]] ?? []
        let alarms = today["alarms"] as? [[String: Any]] ?? []
        let condition = today["condition"] as? [String: Any]
        let latestWeight = today["latest_weight"] as? [String: Any]
        let lastSleep = today["last_sleep"] as? [String: Any]

        return TodayHomeSnapshot(
            eventCount: events.count,
            taskCount: tasks.count,
            alarmCount: alarms.count,
            scheduleLine: summarizeEvents(events),
            remindersLine: summarizeAlarms(alarms),
            notesLine: summarizeTasks(tasks),
            tasks: tasks,
            events: events,
            alarms: alarms,
            condition: condition.flatMap { dict in
                guard let data = try? JSONSerialization.data(withJSONObject: dict) else { return nil }
                return try? JSONDecoder().decode(ConditionSummary.self, from: data)
            },
            waterCups: Int(number(today["water_cups"]) ?? 0),
            waterMl: number(today["water_ml"]).map { Int($0) },
            latestWeightKg: number(latestWeight?["weight_kg"]),
            lastSleepMinutes: number(lastSleep?["duration_minutes"]).map { Int($0) }
        )
    }

    private func number(_ value: Any?) -> Double? {
        if let value = value as? Double { return value }
        if let value = value as? Int { return Double(value) }
        if let value = value as? NSNumber { return value.doubleValue }
        if let value = value as? String { return Double(value) }
        return nil
    }

    private func buildUrgentItem(_ today: [String: Any]) -> UrgentItem? {
        let events = today["events"] as? [[String: Any]] ?? []
        let now = Date()

        for ev in events {
            guard let startStr = ev["start_at"] as? String,
                  let startDate = ScheduleClock.parse(startStr) else { continue }
            let diff = startDate.timeIntervalSince(now)
            if diff > 0 && diff < 7200 {
                let mins = Int(diff / 60)
                let desc = mins < 60 ? "\(mins)분 후" : "\(mins / 60)시간 후"
                return UrgentItem(title: ev["title"] as? String ?? "", timeDescription: desc)
            }
        }
        return nil
    }

    private func emotionalStatus(_ s: TodayHomeSnapshot) -> String {
        if s.eventCount > 0 { return "오늘 일정이 \(s.eventCount)개 있어요." }
        if s.taskCount > 5  { return "할 일이 조금 많아 보여요. 천천히 같이 정리해볼게요." }
        if s.taskCount >= 1 && s.eventCount == 0 { return "지금은 ARIA가 오늘 흐름을 정리해두었어요." }
        if s.alarmCount > 0 && s.eventCount == 0 && s.taskCount == 0 { return "알림이 \(s.alarmCount)개 조용히 기다리고 있어요." }
        if s.taskCount == 0 && s.eventCount == 0 && s.alarmCount == 0 { return "오늘은 비교적 여유로운 하루예요." }
        return "AI가 오늘 상태를 정리하고 있어요."
    }

    private func summarizeEvents(_ events: [[String: Any]]) -> String {
        guard !events.isEmpty else { return "오늘 잡힌 일정이 없어요." }

        let first = events[0]
        let firstTime = shortTime(from: first["start_at"] as? String)
        let firstTitle = compactDisplayTitle(from: first, keys: ["title"])

        if events.count == 1 {
            if let firstTime, let firstTitle {
                return "\(firstTime) \(firstTitle)"
            }
            if let firstTime {
                return "\(firstTime)에 일정이 하나 있어요."
            }
            if let firstTitle {
                return firstTitle
            }
            return "오늘 일정이 하나 있어요."
        }

        if let firstTime {
            return "오늘 일정 \(events.count)개가 있어요. 첫 일정은 \(firstTime)예요."
        }
        return "오늘 일정 \(events.count)개가 있어요."
    }

    private func summarizeAlarms(_ alarms: [[String: Any]]) -> String {
        guard !alarms.isEmpty else { return "대기 중인 알림이 없어요." }

        let first = alarms[0]
        let firstTime = shortTime(from: first["trigger_at"] as? String)
        let firstTitle = compactDisplayTitle(from: first, keys: ["title", "label"])

        if alarms.count == 1 {
            if let firstTime, let firstTitle {
                return "\(firstTime) \(firstTitle)"
            }
            if let firstTime {
                return "\(firstTime)에 울릴 알림이 있어요."
            }
            if let firstTitle {
                return firstTitle
            }
            return "대기 중인 알림이 하나 있어요."
        }

        if let firstTime {
            return "알림 \(alarms.count)개가 있어요. 가장 가까운 건 \(firstTime)예요."
        }
        return "알림 \(alarms.count)개가 있어요."
    }

    private func summarizeTasks(_ tasks: [[String: Any]]) -> String {
        guard !tasks.isEmpty else { return "지금 적어두면 ARIA가 이어서 챙겨줄게요." }

        let first = tasks[0]
        if tasks.count == 1, let firstTitle = compactDisplayTitle(from: first, keys: ["title"]) {
            return firstTitle
        }

        if let firstTitle = compactDisplayTitle(from: first, keys: ["title"]) {
            return "할 일 \(tasks.count)개가 있어요. 먼저 \(firstTitle)"
        }
        return "할 일 \(tasks.count)개가 남아 있어요."
    }

    private func compactDisplayTitle(from item: [String: Any], keys: [String]) -> String? {
        guard let raw = keys.lazy.compactMap({ item[$0] as? String }).first else { return nil }
        let normalized = raw
            .replacingOccurrences(of: "\\s+", with: " ", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines)

        guard !normalized.isEmpty else { return nil }
        guard normalized.count <= 22 else { return nil }
        guard normalized.split(separator: " ").count <= 4 else { return nil }

        let sentencePunctuation = CharacterSet(charactersIn: ".?!,:;\"'…")
        guard normalized.rangeOfCharacter(from: sentencePunctuation) == nil else { return nil }
        return normalized
    }

    private func shortTime(from iso: String?) -> String? {
        guard let iso else { return nil }

        if iso.count >= 16 {
            let index = iso.index(iso.startIndex, offsetBy: 11)
            let end = iso.index(index, offsetBy: 5, limitedBy: iso.endIndex) ?? iso.endIndex
            let candidate = String(iso[index..<end])
            if candidate.count == 5 {
                return candidate
            }
        }
        return nil
    }
}

// MARK: - DayViewModel

@MainActor
class DayViewModel: ObservableObject {
    enum DayState {
        case idle, loading
        case success(events: [[String: Any]], summary: [String: Any]?)
        case error(String)
    }

    @Published var selectedDate = Date()
    @Published var dayState: DayState = .idle
    @Published var monthEventCounts: [String: Int] = [:]

    private let settings: AppSettings
    private var dayLoadTask: Task<Void, Never>?
    private var monthLoadTask: Task<Void, Never>?
    private var dayRequestId: UUID?
    private var monthRequestId: UUID?
    private var monthRequestKey = ""
    private let includeLifelog: Bool

    init(settings: AppSettings? = nil, includeLifelog: Bool = false) {
        let settings = settings ?? .shared
        self.settings = settings
        self.includeLifelog = includeLifelog
        self.api = AriaAPI(baseUrl: settings.serverUrl, userId: settings.userId)
    }

    let api: AriaAPI

    func loadDay(_ date: Date, showLoading: Bool = true) {
        if !showLoading && dayRequestId != nil { return }
        selectedDate = date
        if showLoading {
            dayState = .loading
        }
        let dateStr = isoDate(date)
        let context = api
        dayLoadTask?.cancel()
        let requestId = UUID()
        dayRequestId = requestId
        dayLoadTask = Task {
            defer { if dayRequestId == requestId { dayRequestId = nil } }
            do {
                let events = try await context.listEvents(
                    startDate: "\(dateStr)T00:00:00",
                    endDate: "\(dateStr)T23:59:59"
                )
                try Task.checkCancellation()
                let todayEvents = events.filter { ($0["start_at"] as? String)?.hasPrefix(dateStr) == true }
                var summary = ScheduleClock.calendar.isDateInToday(date) ? (try? await context.today()) : nil
                if includeLifelog {
                    let timeline = try await context.lifelogTimeline(date: dateStr)
                    if summary == nil { summary = [:] }
                    summary?["lifelog_entries"] = timeline["entries"]
                }
                try Task.checkCancellation()
                guard ScheduleClock.calendar.isDate(selectedDate, inSameDayAs: date), dayRequestId == requestId else { return }
                dayState = .success(events: todayEvents, summary: summary)
            } catch is CancellationError {
                return
            } catch {
                guard !Task.isCancelled, dayRequestId == requestId else { return }
                dayState = .error(error.localizedDescription)
            }
        }
    }

    func loadMonth(_ year: Int, _ month: Int) {
        let key = "\(year)-\(month)"
        if monthRequestId != nil && monthRequestKey == key { return }
        var components = DateComponents()
        components.year = year
        components.month = month
        components.day = 1
        guard let monthStart = ScheduleClock.calendar.date(from: components),
              let nextMonth = ScheduleClock.calendar.date(byAdding: .month, value: 1, to: monthStart),
              let monthEnd = ScheduleClock.calendar.date(byAdding: .second, value: -1, to: nextMonth) else { return }
        let start = "\(isoDate(monthStart))T00:00:00"
        let end = "\(isoDate(monthEnd))T23:59:59"

        monthLoadTask?.cancel()
        let requestId = UUID()
        monthRequestId = requestId
        monthRequestKey = key
        let context = api
        monthLoadTask = Task {
            defer { if monthRequestId == requestId { monthRequestId = nil } }
            do {
                let events = try await context.listEvents(startDate: start, endDate: end)
                try Task.checkCancellation()
                var counts: [String: Int] = [:]
                for ev in events {
                    guard let startAt = ev["start_at"] as? String else { continue }
                    let dayStr = String(startAt.prefix(10))
                    counts[dayStr, default: 0] += 1
                }
                try Task.checkCancellation()
                monthEventCounts = counts
            } catch is CancellationError {
                return
            } catch {
                guard !Task.isCancelled, monthRequestId == requestId else { return }
            }
        }
    }

    func selectDate(_ date: Date) {
        selectedDate = date
        loadDay(date)
    }

    private func isoDate(_ date: Date) -> String {
        let f = DateFormatter()
        f.timeZone = ScheduleClock.timeZone
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: date)
    }

}

// MARK: - InsightViewModel

@MainActor
class InsightViewModel: ObservableObject {
    enum InsightState {
        case idle, loading
        case success([String: Any])
        case error(String)
    }

    @Published var state: InsightState = .idle

    private let settings: AppSettings

    init(settings: AppSettings? = nil) {
        let settings = settings ?? .shared
        self.settings = settings
        self.api = AriaAPI(baseUrl: settings.serverUrl, userId: settings.userId)
    }

    let api: AriaAPI

    private var refreshTask: Task<Void, Never>?

    func refresh() {
        refreshTask?.cancel()
        if case .success = state {} else { state = .loading }
        refreshTask = Task {
            async let planning = try? await api.planningToday()
            async let summary = try? await api.insightSummary()
            let (p, s) = await (planning, summary)
            guard !Task.isCancelled else { return }
            guard p != nil || s != nil else {
                state = .error("서버에서 인사이트를 불러오지 못했어요.")
                return
            }
            var merged = p ?? [:]
            if let s { merged["summary"] = s }
            else { merged["summary_error"] = "기간별 기록을 불러오지 못했어요. 잠시 후 새로고침해 주세요." }
            state = .success(merged)
        }
    }
}
