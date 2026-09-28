import Foundation
import Combine

struct ChatMessage: Identifiable {
    let id: UUID
    let role: String
    let content: String
    let createdAt: String

    var isUser: Bool { role == "user" }

    var shortTime: String {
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

enum AriaConnectionState {
    case checking
    case connected
    case offline

    var label: String {
        switch self {
        case .checking: return "서버 확인 중"
        case .connected: return "서버 연결됨"
        case .offline: return "오프라인"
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
    let conditionScore: Int?
    let selfConditionScore: Int?
    let conditionLabel: String?
    let waterCups: Int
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
    @Published var chatHistory: [ChatMessage] = []
    @Published var connectionState: AriaConnectionState = .checking

    private let settings: AppSettings
    let sessionId = UUID().uuidString

    init(settings: AppSettings = .shared) {
        self.settings = settings
    }

    var api: AriaAPI { AriaAPI(baseUrl: settings.serverUrl) }

    func loadChatHistory() {
        Task {
            do {
                let raw = try await api.chatHistory()
                chatHistory = raw.compactMap { dict -> ChatMessage? in
                    guard let role = dict["role"] as? String,
                          let content = dict["content"] as? String,
                          !content.isEmpty else { return nil }
                    let createdAt = dict["created_at"] as? String ?? ""
                    return ChatMessage(id: UUID(), role: role, content: content, createdAt: createdAt)
                }
            } catch {
                // 서버 오프라인 시 기존 receipts 유지
            }
        }
    }

    func refreshTodayLine() {
        Task {
            do {
                let today = try await api.today()
                let snap = buildHomeSnapshot(today)
                homeSnapshot = snap
                homeStatusMessage = emotionalStatus(snap)
                urgentItem = buildUrgentItem(today)
                connectionState = .connected
            } catch {
                connectionState = .offline
                if homeSnapshot == nil {
                    homeStatusMessage = "서버에 연결하지 못했어요. 설정에서 주소를 확인해 주세요."
                }
            }
        }
    }

    @discardableResult
    func addPendingCapture(_ text: String) -> CaptureItem {
        let item = CaptureItem(text: text, createdAt: Date())
        pendingCaptures.insert(item, at: 0)
        return item
    }

    func removeCapture(_ item: CaptureItem) {
        pendingCaptures.removeAll { $0.id == item.id }
    }

    func send(_ text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { return }
        isSending = true
        streamingText = ""

        // 스트리밍 자리 확보용 카드 먼저 삽입 (고정 id로 관리)
        let cardId = UUID()
        receipts.insert(ReceiptCard(title: "ARIA", subtitle: "…", id: cardId), at: 0)

        Task {
            defer {
                isSending = false
                streamingText = ""
            }
            var accumulated = ""
            do {
                for try await delta in api.assistantStream(text: trimmed, sessionId: sessionId) {
                    accumulated += delta
                    streamingText = accumulated
                    if let idx = receipts.firstIndex(where: { $0.id == cardId }) {
                        receipts[idx] = ReceiptCard(title: "ARIA", subtitle: accumulated, id: cardId)
                    }
                }
                if let idx = receipts.firstIndex(where: { $0.id == cardId }) {
                    receipts[idx] = ReceiptCard(
                        title: "ARIA",
                        subtitle: accumulated.isEmpty ? "응답이 없어요." : accumulated,
                        id: cardId
                    )
                }
                AriaHaptics.success()
                loadChatHistory()
            } catch {
                if let idx = receipts.firstIndex(where: { $0.id == cardId }) {
                    receipts[idx] = ReceiptCard(title: "오류", subtitle: error.localizedDescription, id: cardId)
                }
                AriaHaptics.error()
            }
        }
    }

    func sendCapture(_ item: CaptureItem, onDone: (() -> Void)? = nil) {
        isSending = true
        Task {
            defer { isSending = false }
            do {
                let result = try await api.capture(text: item.text)
                let intent = result["intent"] as? String ?? ""
                let answer = result["answer"] as? String ?? "처리했어요."
                let title = intentLabel(intent)

                receipts.insert(ReceiptCard(title: title, subtitle: answer), at: 0)
                pendingCaptures.removeAll { $0.id == item.id }
                refreshTodayLine()
                AriaHaptics.success()
                onDone?()
            } catch {
                receipts.insert(ReceiptCard(title: "캡처 실패", subtitle: error.localizedDescription), at: 0)
                AriaHaptics.error()
                onDone?()
            }
        }
    }

    func completeTask(_ task: [String: Any]) {
        guard let id = task["id"] as? String else { return }
        Task {
            do {
                _ = try await api.completeTask(id)
                refreshTodayLine()
            } catch {
                receipts.insert(ReceiptCard(title: "완료 실패", subtitle: error.localizedDescription), at: 0)
            }
        }
    }

    func deleteTask(_ task: [String: Any]) {
        guard let id = task["id"] as? String else { return }
        Task {
            do {
                _ = try await api.deleteTask(id)
                refreshTodayLine()
            } catch {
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
        default:             return "처리됨"
        }
    }

    // MARK: - Private

    private func buildHomeSnapshot(_ today: [String: Any]) -> TodayHomeSnapshot {
        let events = today["events"] as? [[String: Any]] ?? []
        let tasks  = today["tasks"]  as? [[String: Any]] ?? []
        let alarms = today["alarms"] as? [[String: Any]] ?? []
        let condition = today["condition"] as? [String: Any]
        let selfCondition = today["self_reported_condition"] as? [String: Any]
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
            conditionScore: number(condition?["total"]).map { Int($0) },
            selfConditionScore: number(selfCondition?["score"]).map { Int($0) },
            conditionLabel: condition?["label"] as? String,
            waterCups: Int(number(today["water_cups"]) ?? 0),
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
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        f.locale = Locale(identifier: "en_US_POSIX")

        for ev in events {
            guard let startStr = ev["start_at"] as? String,
                  let startDate = f.date(from: String(startStr.prefix(19))) else { continue }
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

    init(settings: AppSettings = .shared) {
        self.settings = settings
    }

    var api: AriaAPI { AriaAPI(baseUrl: settings.serverUrl) }

    func loadDay(_ date: Date, showLoading: Bool = true) {
        selectedDate = date
        if showLoading {
            dayState = .loading
        }
        let dateStr = isoDate(date)
        dayLoadTask?.cancel()
        dayLoadTask = Task {
            do {
                let events = try await api.listEvents(
                    startDate: "\(dateStr)T00:00:00",
                    endDate: "\(dateStr)T23:59:59"
                )
                try Task.checkCancellation()
                let todayEvents = events.filter { ($0["start_at"] as? String)?.hasPrefix(dateStr) == true }
                let summary = Calendar.current.isDateInToday(date) ? (try? await api.today()) : nil
                try Task.checkCancellation()
                guard Calendar.current.isDate(selectedDate, inSameDayAs: date) else { return }
                dayState = .success(events: todayEvents, summary: summary)
            } catch is CancellationError {
                return
            } catch {
                dayState = .error(error.localizedDescription)
            }
        }
    }

    func loadMonth(_ year: Int, _ month: Int) {
        var components = DateComponents()
        components.year = year
        components.month = month
        components.day = 1
        guard let monthStart = Calendar.current.date(from: components),
              let nextMonth = Calendar.current.date(byAdding: .month, value: 1, to: monthStart),
              let monthEnd = Calendar.current.date(byAdding: .second, value: -1, to: nextMonth) else { return }
        let start = "\(isoDate(monthStart))T00:00:00"
        let end = "\(isoDate(monthEnd))T23:59:59"

        monthLoadTask?.cancel()
        monthLoadTask = Task {
            do {
                let events = try await api.listEvents(startDate: start, endDate: end)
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
                monthEventCounts = [:]
            }
        }
    }

    func selectDate(_ date: Date) {
        selectedDate = date
        loadDay(date)
    }

    private func isoDate(_ date: Date) -> String {
        let f = DateFormatter()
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

    init(settings: AppSettings = .shared) {
        self.settings = settings
    }

    var api: AriaAPI { AriaAPI(baseUrl: settings.serverUrl) }

    func refresh() {
        state = .loading
        Task {
            async let planning = try? await api.planningToday()
            async let sleep = try? await api.sleepStats()
            async let today = try? await api.today()
            async let weekly = try? await api.weeklyReport()
            let (p, s, t, w) = await (planning, sleep, today, weekly)

            guard p != nil || s != nil || t != nil || w != nil else {
                state = .error("서버에서 상태 데이터를 불러오지 못했어요.")
                return
            }

            var merged = p ?? [:]
            if let s {
                merged["sleep_stats"] = s
            }
            if let t {
                merged["today"] = t
            }
            if let w {
                merged["weekly_report"] = w
            }
            if let s,
               var condition = merged["condition"] as? [String: Any],
               condition["avg_sleep"] == nil,
               let avgSleep = s["avg_sleep_hours"] {
                condition["avg_sleep"] = "\(avgSleep)h"
                merged["condition"] = condition
            }
            state = .success(merged)
        }
    }
}
