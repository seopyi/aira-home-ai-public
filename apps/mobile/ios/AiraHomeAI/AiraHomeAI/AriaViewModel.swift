import Foundation
import Combine

struct ReceiptCard: Identifiable {
    let id = UUID()
    let title: String
    let subtitle: String
}

struct UrgentItem {
    let title: String
    let timeDescription: String
}

struct TodayHomeSnapshot {
    let eventCount: Int
    let taskCount: Int
    let alarmCount: Int
    let scheduleLine: String
    let remindersLine: String
    let notesLine: String
}

@MainActor
class AriaViewModel: ObservableObject {
    @Published var homeSnapshot: TodayHomeSnapshot?
    @Published var homeStatusMessage = "ARIA와 연결하는 중이에요."
    @Published var receipts: [ReceiptCard] = []
    @Published var isSending = false
    @Published var urgentItem: UrgentItem? = nil
    @Published var pendingCaptures: [CaptureItem] = []

    private let settings: AppSettings

    init(settings: AppSettings = .shared) {
        self.settings = settings
    }

    var api: AriaAPI { AriaAPI(baseUrl: settings.serverUrl) }

    func refreshTodayLine() {
        Task {
            do {
                let today = try await api.today()
                let snap = buildHomeSnapshot(today)
                homeSnapshot = snap
                homeStatusMessage = emotionalStatus(snap)
                urgentItem = buildUrgentItem(today)
            } catch {
                // Keep existing message — server may be offline
            }
        }
    }

    func addPendingCapture(_ text: String) {
        pendingCaptures.insert(CaptureItem(text: text, createdAt: Date()), at: 0)
    }

    func removeCapture(_ item: CaptureItem) {
        pendingCaptures.removeAll { $0.id == item.id }
    }

    func send(_ text: String) {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { return }
        isSending = true
        Task {
            defer { isSending = false }
            do {
                let result = try await api.assistantRespond(text: trimmed)
                let intent = result["intent"] as? String ?? ""
                let handled = result["handled"] as? Bool ?? false
                let answer = result["answer"] as? String ?? ""

                let title: String
                if handled && !intent.isEmpty { title = "처리됨: \(intent)" }
                else if handled { title = "처리됨" }
                else { title = "미처리" }

                let card = ReceiptCard(
                    title: title,
                    subtitle: answer.isEmpty ? "ARIA 응답을 확인해보세요." : answer
                )
                receipts.insert(card, at: 0)
            } catch {
                let card = ReceiptCard(title: "오류", subtitle: error.localizedDescription)
                receipts.insert(card, at: 0)
            }
        }
    }

    // MARK: - Private

    private func buildHomeSnapshot(_ today: [String: Any]) -> TodayHomeSnapshot {
        let events = today["events"] as? [[String: Any]] ?? []
        let tasks  = today["tasks"]  as? [[String: Any]] ?? []
        let alarms = today["alarms"] as? [[String: Any]] ?? []

        func titles(_ list: [[String: Any]], keys: [String] = ["title"]) -> [String] {
            list.compactMap { item in
                keys.lazy.compactMap { item[$0] as? String }.first?.trimmingCharacters(in: .whitespaces)
            }.filter { !$0.isEmpty }
        }

        let eventTitles = Array(titles(events).prefix(3))
        let taskTitles  = Array(titles(tasks).prefix(2))
        let alarmTitles = Array(titles(alarms, keys: ["title", "label"]).prefix(3))

        let scheduleLine = eventTitles.isEmpty ? "오늘 잡힌 일정이 없어요." : eventTitles.joined(separator: " · ")
        let remindersLine: String
        if !alarmTitles.isEmpty { remindersLine = alarmTitles.joined(separator: " · ") }
        else if !alarms.isEmpty { remindersLine = "알림 \(alarms.count)개가 있어요." }
        else { remindersLine = "대기 중인 알림이 없어요." }
        let notesLine = taskTitles.isEmpty ? "지금 적어두면 ARIA가 이어서 챙겨줄게요." : taskTitles.joined(separator: " · ")

        return TodayHomeSnapshot(
            eventCount: events.count,
            taskCount: tasks.count,
            alarmCount: alarms.count,
            scheduleLine: scheduleLine,
            remindersLine: remindersLine,
            notesLine: notesLine
        )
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

    init(settings: AppSettings = .shared) {
        self.settings = settings
    }

    var api: AriaAPI { AriaAPI(baseUrl: settings.serverUrl) }

    func loadDay(_ date: Date) {
        dayState = .loading
        let dateStr = isoDate(date)
        Task {
            do {
                let events = try await api.listEvents(days: 1)
                let todayEvents = events.filter { ($0["start_at"] as? String)?.hasPrefix(dateStr) == true }
                let summary = try? await api.today()
                dayState = .success(events: todayEvents, summary: summary)
            } catch {
                dayState = .error(error.localizedDescription)
            }
        }
    }

    func loadMonth(_ year: Int, _ month: Int) {
        Task {
            do {
                let events = try await api.listEvents(days: 60)
                var counts: [String: Int] = [:]
                let cal = Calendar.current
                for ev in events {
                    guard let startAt = ev["start_at"] as? String else { continue }
                    let dayStr = String(startAt.prefix(10))
                    guard let date = iso8601Date(dayStr) else { continue }
                    let comps = cal.dateComponents([.year, .month], from: date)
                    if comps.year == year && comps.month == month {
                        counts[dayStr, default: 0] += 1
                    }
                }
                monthEventCounts = counts
            } catch {}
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

    private func iso8601Date(_ str: String) -> Date? {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        return f.date(from: str)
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
            do {
                async let condition = api.conditionToday()
                async let sleep = api.sleepStats()
                let (c, s) = try await (condition, sleep)
                var merged = c
                if let avgSleep = s["avg_sleep_hours"] {
                    merged["avg_sleep"] = "\(avgSleep)h"
                }
                state = .success(merged)
            } catch {
                state = .error(error.localizedDescription)
            }
        }
    }
}
