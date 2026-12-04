import SwiftUI
import Combine

// 홈 "오늘 흐름"에 놓이는 한 줄. 서버가 준 값만으로 만든다.
struct HomeFlowItem: Identifiable {
    enum Kind { case event, wake, sleep, life, alarm, free, bedtime }

    struct Departure {
        let minute: Int          // 집을 나서는 시각 (자정부터 분)
        let prepStart: Int       // 준비를 시작할 시각. 서버의 departure_at은 이 값이다.
        let commute: Int
        let transport: String
        let weather: String?
    }

    let id: String
    let kind: Kind
    let minute: Int?             // nil이면 종일
    var end: Int? = nil
    let title: String
    var sub: String = ""
    var facts: [(key: String, value: String)] = []
    var source: [String: Any]? = nil
    var departure: Departure? = nil
    var wakeClock: String? = nil // 취침 권장 줄의 권장 기상 "07:30"
    var reminders: [Int] = []    // 일정 시작 몇 분 전에 알림이 있는지

    var canExpand: Bool { kind == .event || kind == .bedtime || !facts.isEmpty }

    var timeLabel: String {
        guard let minute else { return "종일" }
        return String(format: "%02d:%02d", (minute / 60) % 24, minute % 60)
    }

    var color: Color {
        switch kind {
        case .event: return AriaTheme.kindEvent
        case .wake, .sleep, .bedtime: return AriaTheme.kindSleep
        case .life, .alarm, .free: return AriaTheme.kindNote
        }
    }

    var symbol: String {
        switch kind {
        case .event: return "calendar"
        case .wake: return "sun.max"
        case .sleep, .bedtime: return "moon"
        case .life: return "leaf"
        case .alarm: return "bell"
        case .free: return "clock"
        }
    }

    var kindLabel: String {
        switch kind {
        case .event: return "일정"
        case .wake: return "기상"
        case .sleep: return "취침"
        case .bedtime: return "수면"
        case .life: return "생활 기록"
        case .alarm: return "알림"
        case .free: return "빈 시간"
        }
    }

    var pastLabel: String {
        switch kind {
        case .event: return "끝남"
        case .wake, .sleep, .life: return "기록됨"
        case .alarm, .free, .bedtime: return "지남"
        }
    }

    func isOngoing(at now: Int) -> Bool {
        guard let minute, let end else { return false }
        return minute <= now && now < end
    }

    func isPast(at now: Int) -> Bool {
        guard let minute else { return false }
        if let end { return end <= now }
        return minute <= now
    }
}

enum AriaKorean {
    /// 받침이 있으면 first, 없으면 second를 붙인다. 한글로 끝나지 않으면 second.
    static func attach(_ word: String, _ first: String, _ second: String) -> String {
        guard let scalar = word.unicodeScalars.last, (0xAC00...0xD7A3).contains(scalar.value) else { return word + second }
        return word + ((scalar.value - 0xAC00) % 28 == 0 ? second : first)
    }
}

enum HomeFlowBuilder {
    static func items(events: [[String: Any]], lifelog: [[String: Any]], alarms: [[String: Any]],
                      planning: [String: Any], now: Date) -> [HomeFlowItem] {
        let calendar = ScheduleClock.calendar
        let dayStart = calendar.startOfDay(for: now)
        let nowMinute = AriaClock.minuteOfDay(now)
        func minute(_ iso: Any?) -> Int? {
            guard let text = iso as? String, let date = ScheduleClock.parse(text) else { return nil }
            let value = Int(date.timeIntervalSince(dayStart) / 60)
            return (0..<2880).contains(value) ? value : nil
        }
        func sameDay(_ iso: Any?) -> Bool {
            guard let text = iso as? String, let date = ScheduleClock.parse(text) else { return false }
            return calendar.isDate(date, inSameDayAs: now)
        }

        var result: [HomeFlowItem] = []
        let plan = planning["departure_plan"] as? [String: Any]

        for (index, event) in events.enumerated() {
            let allDay = (event["is_all_day"] as? Int == 1) || (event["is_all_day"] as? Bool == true)
            let start = allDay ? nil : minute(event["start_at"])
            if !allDay, !sameDay(event["start_at"]) { continue }
            let end = allDay ? nil : minute(event["end_at"]).flatMap { value in start.map { max(value, $0) } }
            let location = (event["location"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            var parts: [String] = []
            if !location.isEmpty { parts.append(location) }
            if let start, let end, end > start { parts.append(AriaClock.duration(end - start)) }
            var item = HomeFlowItem(
                id: DayDataTools.identity("event", row: event, index: index), kind: .event, minute: start, end: end,
                title: DayDataTools.title(event) ?? "일정", sub: parts.joined(separator: " · "), source: event
            )
            if let start, let end, end > start {
                item.facts.append(("시간", item.timeLabel + " – " + String(format: "%02d:%02d", (end / 60) % 24, end % 60)))
            }
            if !location.isEmpty { item.facts.append(("장소", location)) }
            if let plan, let id = event["id"] as? String, plan["event_id"] as? String == id,
               let prepStart = minute(plan["departure_at"]) {
                let weather = weatherText(plan["weather"])
                // 서버: departure_at = 시작 − 이동 − 준비. 실제로 나서는 시각은 준비 시간을 더한 값.
                item.departure = .init(
                    minute: prepStart + (intValue(plan["prep_minutes"]) ?? 0), prepStart: prepStart,
                    commute: intValue(plan["commute_minutes"]) ?? 0,
                    transport: transportName(plan["transport"] as? String), weather: weather
                )
                if let weather { item.facts.append(("날씨", weather)) }
            }
            result.append(item)
        }

        for (index, entry) in lifelog.enumerated() {
            guard entry["has_exact_time"] as? Bool != false, sameDay(entry["recorded_at"]),
                  let at = minute(entry["recorded_at"]), let title = entry["title"] as? String else { continue }
            let raw = entry["kind"] as? String ?? ""
            let kind: HomeFlowItem.Kind = raw == "wake" ? .wake : raw == "sleep" ? .sleep : .life
            var item = HomeFlowItem(id: DayDataTools.identity("life", row: entry, index: index), kind: kind, minute: at, title: title)
            if let duration = intValue(entry["duration_minutes"]), duration > 0 {
                item.sub = "수면 " + AriaClock.duration(duration)
            }
            result.append(item)
        }

        for (index, alarm) in alarms.enumerated() {
            guard sameDay(alarm["trigger_at"]), let at = minute(alarm["trigger_at"]) else { continue }
            // 일정에 묶인 알림은 따로 줄을 만들지 않고 그 일정의 "알림" 항목으로 보여준다.
            if let eventID = alarm["event_id"] as? String,
               let owner = result.firstIndex(where: { $0.kind == .event && $0.source?["id"] as? String == eventID }) {
                if let start = result[owner].minute, start > at { result[owner].reminders.append(start - at) }
                continue
            }
            result.append(HomeFlowItem(
                id: DayDataTools.identity("alarm", row: alarm, index: index), kind: .alarm, minute: at,
                title: DayDataTools.title(alarm) ?? "알림", sub: "알림"
            ))
        }

        let windows = (planning["free_windows"] as? [[String: Any]] ?? []).compactMap { window -> HomeFlowItem? in
            guard sameDay(window["start_at"]), let start = minute(window["start_at"]), let end = minute(window["end_at"]),
                  end - start >= 60, end > nowMinute else { return nil }
            let range = String(format: "%02d:%02d – %02d:%02d", start / 60, start % 60, (end / 60) % 24, end % 60)
            return HomeFlowItem(
                id: "free:\(start)", kind: .free, minute: start, end: end,
                title: "빈 시간 " + AriaClock.duration(end - start), sub: range, facts: [("시간", range)]
            )
        }
        result += windows.prefix(2)

        if let sleep = planning["sleep_plan"] as? [String: Any], let bedtime = minute(sleep["recommended_bedtime_at"]),
           bedtime > nowMinute {
            let title = sleep["event_title"] as? String ?? "일정"
            let label = sleep["event_start_label"] as? String ?? ""
            var item = HomeFlowItem(
                id: "bedtime", kind: .bedtime, minute: bedtime, title: "취침 권장",
                sub: "내일 " + [label, title].filter { !$0.isEmpty }.joined(separator: " ") + " 기준"
            )
            item.facts.append(("내일 첫 일정", [label, title].filter { !$0.isEmpty }.joined(separator: " ")))
            if let wake = (sleep["recommended_wake_at"] as? String).flatMap({ ScheduleClock.parse($0) }) {
                item.wakeClock = AriaClock.hhmm(wake)
                item.facts.append(("권장 기상", AriaClock.hhmm(wake)))
            }
            result.append(item)
        }

        for index in result.indices where !result[index].reminders.isEmpty {
            let text = result[index].reminders.sorted(by: >).map { AriaClock.duration($0) + " 전" }.joined(separator: " · ")
            result[index].facts.append(("알림", text))
        }

        return result.enumerated().sorted {
            let left = $0.element.minute ?? -1, right = $1.element.minute ?? -1
            return left == right ? $0.offset < $1.offset : left < right
        }.map(\.element)
    }

    static func intValue(_ value: Any?) -> Int? {
        if let value = value as? Int { return value }
        if let value = value as? Double { return Int(value) }
        if let value = value as? NSNumber { return value.intValue }
        return nil
    }

    static func transportName(_ raw: String?) -> String {
        switch raw {
        case "transit": return "대중교통"
        case "driving", "car": return "자동차"
        case "walking", "walk": return "도보"
        case "bicycling", "bike": return "자전거"
        default: return "이동"
        }
    }

    static func weatherText(_ value: Any?) -> String? {
        guard let weather = value as? [String: Any] else { return nil }
        var parts: [String] = []
        if let summary = weather["summary"] as? String, !summary.isEmpty { parts.append(summary) }
        if let temperature = weather["temperature_c"] as? Double { parts.append("\(Int(temperature.rounded()))도") }
        else if let temperature = weather["temperature_c"] as? Int { parts.append("\(temperature)도") }
        if let rain = weather["rain_probability"] as? Double {
            let percent = rain <= 1 ? rain * 100 : rain
            if percent >= 1 { parts.append("강수 \(Int(percent.rounded()))%") }
        } else if let rain = weather["rain_probability"] as? Int, rain > 0 {
            parts.append("강수 \(rain)%")
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }
}

@MainActor
final class HomeFlowModel: ObservableObject {
    @Published private(set) var planning: [String: Any] = [:]
    @Published private(set) var lifelog: [[String: Any]] = []
    @Published private(set) var selfCondition: Int?
    @Published private(set) var sleepActive = false
    @Published private(set) var busy = false
    @Published var message: String?

    private let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)
    private var planningAt = Date.distantPast, lifelogAt = Date.distantPast, nightAt = Date.distantPast
    private var loadingPlanning = false, loadingLifelog = false, loadingNight = false

    /// `conditionDate`: 새벽에 전날을 돌아볼 때 그날 컨디션을 읽는다. nil이면 오늘.
    func refresh(force: Bool = false, night: Bool, conditionDate: String? = nil) {
        let now = Date()
        if !loadingPlanning, force || now.timeIntervalSince(planningAt) > 120 {
            loadingPlanning = true
            Task {
                defer { loadingPlanning = false }
                if let value = try? await api.planningToday() { planning = value; planningAt = Date() }
                else { planningAt = Date().addingTimeInterval(-90) }
            }
        }
        if !loadingLifelog, force || now.timeIntervalSince(lifelogAt) > 30 {
            loadingLifelog = true
            Task {
                defer { loadingLifelog = false }
                if let value = try? await api.lifelogTimeline(date: GoalReminderClock.day(Date())) {
                    lifelog = value["entries"] as? [[String: Any]] ?? []
                    lifelogAt = Date()
                } else { lifelogAt = Date().addingTimeInterval(-20) }
            }
        }
        if night, !loadingNight, !busy, force || now.timeIntervalSince(nightAt) > 30 {
            loadingNight = true
            Task {
                defer { loadingNight = false }
                if let conditionDate {
                    if let score = try? await api.selfCondition(date: conditionDate) { selfCondition = score }
                } else if let status = try? await api.todayStatus() {
                    selfCondition = status.selfReportedCondition?.score
                }
                if let sleep = try? await api.activeSleep() { sleepActive = sleep.active }
                nightAt = Date()
            }
        }
    }

    /// 좋았어요 8 · 보통 5 · 힘들었어요 3 (서버가 8 이상 좋음, 5 이상 보통으로 나눈다).
    /// `date`가 있으면 그날(새벽에 돌아보는 전날) 기록으로 남긴다.
    func recordMood(_ score: Int, date: String? = nil) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        do {
            _ = try await api.addCondition(score, note: "밤 돌아보기", date: date)
            selfCondition = score
            message = nil
            AriaHaptics.success()
            NotificationCenter.default.post(name: .ariaDataChanged, object: nil)
        } catch { message = "기록하지 못했어요. " + error.localizedDescription; AriaHaptics.error() }
    }

    func startSleep() async -> Bool {
        guard !busy else { return false }
        busy = true
        defer { busy = false }
        do {
            _ = try await api.startSleep()
            sleepActive = true
            message = nil
            AriaHaptics.success()
            NotificationCenter.default.post(name: .ariaDataChanged, object: nil)
            return true
        } catch { message = "취침 기록을 시작하지 못했어요. " + error.localizedDescription; AriaHaptics.error(); return false }
    }
}
