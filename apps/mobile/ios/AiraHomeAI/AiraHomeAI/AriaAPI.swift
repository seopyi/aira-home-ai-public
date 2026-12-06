import Foundation

extension Notification.Name {
    static let ariaDataChanged = Notification.Name("aria.dataChanged")
}

enum AriaError: LocalizedError {
    case invalidURL
    case invalidResponse
    case httpError(Int)
    case serverError(String)
    case interruptedResponse

    var errorDescription: String? {
        switch self {
        case .invalidURL: return "잘못된 서버 주소예요."
        case .invalidResponse: return "서버 응답을 이해할 수 없어요."
        case .interruptedResponse: return "답변 도중 연결이 끊겼어요. 처리 대기에서 같은 요청을 다시 확인해 주세요."
        case .httpError(let code) where code == 401 || code == 403 || code == 302:
            return "접속 권한을 확인해 주세요. 설정의 외부 연결 키가 필요하거나 만료됐을 수 있어요."
        case .httpError(let code): return "서버 오류: HTTP \(code)"
        case .serverError(let msg): return msg
        }
    }
}

struct HealthResponse: Decodable {
    let ok: Bool
    let service: String?
    let checked_at: String?
}

struct ConditionSummary: Decodable, Equatable {
    let total: Int?
    let label: String?
    let advice: String?
    let basis: String?
    let referenceMinutes: Int?
    let sleepMinutes: Int?
    let deficitMinutes: Int?

    enum CodingKeys: String, CodingKey {
        case total, label, advice, basis
        case referenceMinutes = "reference_minutes"
        case sleepMinutes = "sleep_minutes"
        case deficitMinutes = "deficit_minutes"
    }

    var estimatedTotal: Int? {
        guard basis == "sleep_duration_v1", referenceMinutes == 420,
              let minutes = sleepMinutes, (1...1440).contains(minutes),
              deficitMinutes == max(0, 420 - minutes),
              let total, (0...100).contains(total) else { return nil }
        return total
    }

    var resultTitle: String {
        guard let total = estimatedTotal else { return "컨디션 — · 수면 기록 필요" }
        return "컨디션 \(total) · 수면 기록 기반 추정"
    }

    var durationResult: String? {
        guard estimatedTotal != nil, let minutes = sleepMinutes else { return nil }
        return "\(Self.durationText(minutes)) 잤어요."
    }

    var deficitResult: String {
        guard estimatedTotal != nil, let minutes = deficitMinutes else { return "취침과 기상을 기록해 주세요." }
        return minutes > 0 ? "7시간 기준보다 \(Self.durationText(minutes)) 부족해요." : "7시간 기준을 채웠어요."
    }

    private static func durationText(_ minutes: Int) -> String {
        let hours = minutes / 60
        let rest = minutes % 60
        if hours == 0 { return "\(rest)분" }
        return rest == 0 ? "\(hours)시간" : "\(hours)시간 \(rest)분"
    }
}

struct SelfReportedCondition: Decodable, Equatable {
    let score: Int
    let note: String?
    let recordedAt: String?

    enum CodingKeys: String, CodingKey {
        case score, note
        case recordedAt = "recorded_at"
    }
}

struct WeightRecord: Decodable, Equatable {
    let id: String?
    let weightKg: Double
    let recordedAt: String?

    enum CodingKeys: String, CodingKey {
        case id
        case weightKg = "weight_kg"
        case recordedAt = "recorded_at"
    }
}

struct SleepRecord: Decodable, Equatable {
    let id: String?
    let sleepAt: String?
    let wakeAt: String?
    let durationMinutes: Int?

    enum CodingKeys: String, CodingKey {
        case id
        case sleepAt = "sleep_at"
        case wakeAt = "wake_at"
        case durationMinutes = "duration_minutes"
    }
}

struct TodayStatusResponse: Decodable, Equatable {
    let date: String
    let condition: ConditionSummary?
    let selfReportedCondition: SelfReportedCondition?
    let waterCups: Int
    let waterMl: Int?
    let legacyWaterCups: Int?
    let lastSleep: SleepRecord?
    let latestWeight: WeightRecord?
    var wakeAt: String? = nil

    enum CodingKeys: String, CodingKey {
        case date, condition
        case selfReportedCondition = "self_reported_condition"
        case waterCups = "water_cups"
        case waterMl = "water_ml"
        case legacyWaterCups = "legacy_water_cups"
        case lastSleep = "last_sleep"
        case latestWeight = "latest_weight"
        case wakeAt = "wake_at"
    }
}

struct ActiveSleepResponse: Decodable, Equatable {
    let active: Bool
    let session: SleepRecord?
}

@MainActor
struct AriaAPI {
    let baseUrl: String
    let userId: String
    private let session: URLSession
    private let deviceTokens: DeviceTokenStore

    private static let defaultSession: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 20
        configuration.timeoutIntervalForResource = 120
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        configuration.waitsForConnectivity = false
        configuration.urlCache = nil
        configuration.httpShouldSetCookies = false
        configuration.httpCookieStorage = nil
        return makeServerSession(configuration: configuration)
    }()

    init(baseUrl: String, userId: String? = nil, session: URLSession? = nil, deviceTokens: DeviceTokenStore = .shared) {
        self.baseUrl = AppSettings.normalize(baseUrl)
        self.userId = userId ?? AppSettings.shared.userId
        self.session = session ?? Self.defaultSession
        self.deviceTokens = deviceTokens
    }

    func health() async throws -> HealthResponse {
        let data = try await fetch("health")
        return try JSONDecoder().decode(HealthResponse.self, from: data)
    }

    func connectedSites() async throws -> ConnectedSitesResponse {
        let data = try await fetch("api/sites")
        return try JSONDecoder().decode(ConnectedSitesResponse.self, from: data)
    }

    func today(userId: String? = nil) async throws -> [String: Any] {
        try await getDict("api/today", params: ["user_id": userId ?? self.userId])
    }

    func todayStatus(userId: String? = nil) async throws -> TodayStatusResponse {
        let data = try await fetch("api/today", params: ["user_id": userId ?? self.userId])
        return try JSONDecoder().decode(TodayStatusResponse.self, from: data)
    }

    func dailyQuote() async throws -> DailyQuoteResponse {
        let data = try await fetch("api/quotes/today", params: ["user_id": userId])
        return try JSONDecoder().decode(DailyQuoteResponse.self, from: data)
    }

    func lifelogTimeline(date: String) async throws -> [String: Any] {
        try await getDict("api/lifelog/timeline", params: ["user_id": userId, "date": date])
    }

    func dayPlan(date: String) async throws -> DayPlanResponse {
        let data = try await fetch("api/day-plan", params: ["user_id": userId, "date": date])
        let decoder = JSONDecoder(); decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(DayPlanResponse.self, from: data)
    }

    func addDayPlanItem(date: String, title: String, requestID: UUID) async throws {
        _ = try await request(method: "POST", path: "api/day-plan/items", body: [
            "user_id": userId, "date": date, "title": title, "request_id": requestID.uuidString])
    }

    func checkDayPlanItem(_ id: String) async throws {
        _ = try await request(method: "POST", path: "api/day-plan/items/\(Self.encodePathComponent(id))/check", body: ["user_id": userId])
    }

    func deleteDayPlanItem(_ id: String) async throws {
        _ = try await request(method: "DELETE", path: "api/day-plan/items/\(Self.encodePathComponent(id))", params: ["user_id": userId], body: nil)
    }

    func shoppingList() async throws -> [ShoppingItem] {
        let data = try await fetch("api/shopping", params: ["user_id": userId])
        return try JSONDecoder().decode(ShoppingListResponse.self, from: data).items
    }

    func addShoppingItem(_ item: String, requestID: UUID) async throws {
        _ = try await request(method: "POST", path: "api/shopping/items", body: [
            "user_id": userId, "item": item, "request_id": requestID.uuidString,
        ])
    }

    func checkShoppingItem(_ id: String, done: Bool) async throws {
        _ = try await request(method: "PUT", path: "api/shopping/items/\(Self.encodePathComponent(id))/check",
                              body: ["user_id": userId, "done": done])
    }

    func deleteShoppingItem(_ id: String) async throws {
        _ = try await request(method: "DELETE", path: "api/shopping/items/\(Self.encodePathComponent(id))",
                              params: ["user_id": userId], body: nil)
    }

    // 바탕화면과 함께 쓰는 구독·메모. 서버가 이 기능 전 버전이면 404로 실패한다.

    func deskSubscriptions() async throws -> [[String: Any]] {
        let data = try await fetch("api/subscriptions", params: ["user_id": userId])
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let items = json["items"] as? [[String: Any]] else { throw AriaError.invalidResponse }
        return items
    }

    /// 이 앱이 아는 값만 보낸다. 통화·결제 주기처럼 바탕화면이 정한 값은 서버가 그대로 둔다.
    /// `amount`가 nil이면 금액은 건드리지 않는다.
    func saveDeskSubscription(id: String, name: String, amount: Int?, billingDay: Int?, note: String) async throws {
        var body: [String: Any] = ["user_id": userId, "name": name, "billing_day": billingDay.map { $0 as Any } ?? NSNull(), "note": note]
        if let amount { body["amount"] = amount }
        _ = try await request(method: "PUT", path: "api/subscriptions/\(Self.encodePathComponent(id))", body: body)
    }

    func deleteDeskSubscription(id: String) async throws {
        _ = try await request(method: "DELETE", path: "api/subscriptions/\(Self.encodePathComponent(id))",
                              params: ["user_id": userId], body: nil)
    }

    func deskNotes() async throws -> [DeskNote] {
        let data = try await fetch("api/notes", params: ["user_id": userId])
        return try JSONDecoder().decode(DeskNotesResponse.self, from: data).notes
    }

    /// 저장되면 `saved`, 다른 기기가 먼저 고쳤으면(409) 저장하지 않고 서버에 있는 메모를 `conflict`로 돌려준다.
    func saveDeskNote(key: String, body: String, baseVersion: Int) async throws -> (saved: DeskNote?, conflict: DeskNote?) {
        let req = try makeRequest(method: "PUT", path: "api/notes/\(Self.encodePathComponent(key))",
                                  body: ["user_id": userId, "body": body, "base_version": baseVersion])
        let (data, resp) = try await session.data(for: req)
        if (resp as? HTTPURLResponse)?.statusCode == 409 {
            return (nil, try JSONDecoder().decode(DeskNoteConflict.self, from: data).current)
        }
        try Self.validate(resp, data: data)
        return (try JSONDecoder().decode(DeskNote.self, from: data), nil)
    }

    /// 메모 한 장에서 일정·할 일이 될 만한 줄. 서버는 아무것도 저장하지 않는다.
    func memoSchedulePreview(key: String) async throws -> MemoSchedulePreview {
        let data = try await fetch("api/notes/\(Self.encodePathComponent(key))/schedule", params: ["user_id": userId])
        return try JSONDecoder().decode(MemoSchedulePreview.self, from: data)
    }

    /// 확인 화면에서 고른 줄만 등록한다. 같은 줄은 서버가 두 번 만들지 않는다.
    func applyMemoSchedule(key: String, items: [[String: Any]]) async throws -> MemoScheduleApplyResult {
        let json = try await request(method: "POST", path: "api/notes/\(Self.encodePathComponent(key))/schedule",
                                     body: ["user_id": userId, "items": items])
        let data = try JSONSerialization.data(withJSONObject: json)
        return try JSONDecoder().decode(MemoScheduleApplyResult.self, from: data)
    }

    /// 메모 끝에 덧붙인다(메모 탭의 '받은 메모'). 같은 requestId로 다시 보내도 한 번만 붙는다.
    func appendDeskNote(key: String, text: String, requestId: String) async throws -> DeskNote {
        let json = try await request(method: "POST", path: "api/notes/\(Self.encodePathComponent(key))/append",
                                     body: ["user_id": userId, "text": text, "request_id": requestId])
        return try JSONDecoder().decode(DeskNote.self, from: JSONSerialization.data(withJSONObject: json))
    }

    func saveDayPlanWake(date: String, enabled: Bool, time: String) async throws {
        _ = try await request(method: "PUT", path: "api/day-plan/wake", body: [
            "user_id": userId, "date": date, "enabled": enabled, "time": time])
    }

    func listEvents(userId: String? = nil, days: Int = 7) async throws -> [[String: Any]] {
        try await getList("api/events", params: ["user_id": userId ?? self.userId, "days": "\(days)"])
    }

    func listEvents(userId: String? = nil, startDate: String, endDate: String) async throws -> [[String: Any]] {
        try await getList("api/events", params: [
            "user_id": userId ?? self.userId,
            "start_date": startDate,
            "end_date": endDate,
        ])
    }

    func createEvent(_ body: [String: Any], userId: String? = nil) async throws -> [String: Any] {
        var payload = body
        payload["user_id"] = userId ?? self.userId
        return try await request(method: "POST", path: "api/events", body: payload)
    }

    func updateEvent(_ id: String, body: [String: Any], userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "PATCH", path: "api/events/\(Self.encodePathComponent(id))", params: ["user_id": userId ?? self.userId], body: body)
    }

    func deleteEvent(_ id: String, userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "DELETE", path: "api/events/\(Self.encodePathComponent(id))", params: ["user_id": userId ?? self.userId], body: nil)
    }

    func listTasks(userId: String? = nil) async throws -> [[String: Any]] {
        try await getList("api/tasks", params: ["user_id": userId ?? self.userId, "include_completed": "false"])
    }

    func completeTask(_ taskId: String) async throws -> [String: Any] {
        try await request(method: "PATCH", path: "api/tasks/\(Self.encodePathComponent(taskId))/done", params: ["user_id": userId], body: [:])
    }

    func deleteTask(_ taskId: String) async throws -> [String: Any] {
        try await request(method: "DELETE", path: "api/tasks/\(Self.encodePathComponent(taskId))", params: ["user_id": userId], body: nil)
    }

    func listGoals(userId: String? = nil, includeArchived: Bool = false) async throws -> [[String: Any]] {
        try await getList("api/goals", params: [
            "user_id": userId ?? self.userId,
            "status": "",
            "include_archived": includeArchived ? "true" : "false",
        ])
    }

    func createGoal(_ body: [String: Any]) async throws -> [String: Any] {
        var payload = body
        payload["user_id"] = userId
        return try await request(method: "POST", path: "api/goals", body: payload)
    }

    func homeMode(userId: String? = nil) async throws -> HomeModeState {
        let data = try await fetch("api/home-mode", params: ["user_id": userId ?? self.userId])
        return try JSONDecoder().decode(HomeModeState.self, from: data)
    }

    func mobileReminders() async throws -> MobileReminderSnapshot {
        let data = try await fetch("api/mobile/reminders", params: ["user_id": userId])
        return try JSONDecoder().decode(MobileReminderSnapshot.self, from: data)
    }

    func setHomeMode(_ mode: String, userId: String? = nil) async throws -> HomeModeState {
        let row = try await request(method: "PATCH", path: "api/home-mode", params: ["user_id": userId ?? self.userId], body: ["mode": mode])
        return try JSONDecoder().decode(HomeModeState.self, from: JSONSerialization.data(withJSONObject: row))
    }

    func goalCheckin(_ goalId: String, note: String? = nil, eventType: String, userId: String? = nil, recordedOn: String? = nil) async throws -> [String: Any] {
        var body: [String: Any] = ["user_id": userId ?? self.userId, "event_type": eventType]
        if let note { body["note"] = note }
        if let recordedOn { body["recorded_on"] = recordedOn }
        return try await request(method: "POST", path: "api/goals/\(Self.encodePathComponent(goalId))/checkins", body: body)
    }

    func goalCheckins(_ goalId: String, userId: String? = nil) async throws -> [[String: Any]] {
        try await getList("api/goals/\(Self.encodePathComponent(goalId))/checkins", params: ["user_id": userId ?? self.userId])
    }

    func updateGoal(
        _ goalId: String,
        body: [String: Any],
        userId: String? = nil
    ) async throws -> [String: Any] {
        try await request(
            method: "PATCH",
            path: "api/goals/\(Self.encodePathComponent(goalId))",
            params: ["user_id": userId ?? self.userId],
            body: body
        )
    }

    func completeGoal(_ goalId: String, userId: String? = nil) async throws -> [String: Any] {
        try await request(
            method: "POST",
            path: "api/goals/\(Self.encodePathComponent(goalId))/complete",
            params: ["user_id": userId ?? self.userId],
            body: [:]
        )
    }

    func archiveGoal(_ goalId: String, userId: String? = nil) async throws -> [String: Any] {
        try await request(
            method: "DELETE",
            path: "api/goals/\(Self.encodePathComponent(goalId))",
            params: ["user_id": userId ?? self.userId],
            body: nil
        )
    }

    func createTask(_ body: [String: Any]) async throws -> [String: Any] {
        var payload = body
        payload["user_id"] = userId
        return try await request(method: "POST", path: "api/tasks", body: payload)
    }

    func listAlarms(userId: String? = nil) async throws -> [[String: Any]] {
        try await getList("api/alarms", params: ["user_id": userId ?? self.userId])
    }

    func deleteAlarm(_ alarmId: String) async throws -> [String: Any] {
        try await request(method: "DELETE", path: "api/alarms/\(alarmId)", body: nil)
    }

    func conditionToday(userId: String? = nil) async throws -> [String: Any] {
        try await getDict("api/condition/today", params: ["user_id": userId ?? self.userId])
    }

    func sleepStats(userId: String? = nil, days: Int = 7) async throws -> [String: Any] {
        try await getDict("api/sleep/stats", params: ["user_id": userId ?? self.userId, "days": "\(days)"])
    }

    func addWater(userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/health/water", params: ["user_id": userId ?? self.userId], body: ["amount_ml": 500])
    }

    func addWeight(_ weightKg: Double, userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/health/weight", body: [
            "weight_kg": weightKg,
            "user_id": userId ?? self.userId,
        ])
    }

    /// `date`("yyyy-MM-dd")를 주면 그날 컨디션으로 남긴다. 서버는 오늘·어제만 받는다.
    func addCondition(
        _ score: Int,
        note: String? = nil,
        date: String? = nil,
        userId: String? = nil
    ) async throws -> [String: Any] {
        var body: [String: Any] = ["score": score, "user_id": userId ?? self.userId]
        if let note, !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            body["note"] = note
        }
        if let date { body["date"] = date }
        return try await request(method: "POST", path: "api/health/condition", body: body)
    }

    /// 그날 직접 남긴 컨디션 점수 (없으면 nil).
    func selfCondition(date: String) async throws -> Int? {
        let value = try await getDict("api/health/condition", params: ["user_id": userId, "date": date])
        return HomeFlowBuilder.intValue(value["score"])
    }

    func activeSleep(userId: String? = nil) async throws -> ActiveSleepResponse {
        let data = try await fetch("api/sleep/active", params: ["user_id": userId ?? self.userId])
        return try JSONDecoder().decode(ActiveSleepResponse.self, from: data)
    }

    func startSleep(userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/sleep/start", body: ["user_id": userId ?? self.userId])
    }

    func endSleep(userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/sleep/end", body: ["user_id": userId ?? self.userId])
    }

    /// 서버가 담을 곳을 정하지 못하면 저장하지 않고 `capture_choose`로 돌려준다.
    func capture(text: String, userId: String? = nil, source: String = "ios", requestId: String? = nil) async throws -> [String: Any] {
        try await request(method: "POST", path: "server/capture", body: [
            "text": text,
            "user_id": userId ?? self.userId,
            "source": source,
            "request_id": requestId as Any? ?? NSNull(),
            "ask_destination": true,
        ])
    }

    func recoverLifeCapture(_ item: CaptureItem) async throws -> [String: Any] {
        try await request(method: "POST", path: "server/capture/recover-life", body: [
            "text": item.text,
            "recorded_on": GoalReminderClock.day(item.createdAt),
            "user_id": userId,
        ])
    }

    func assistantRespond(text: String, userId: String? = nil, sessionId: String? = nil) async throws -> [String: Any] {
        var body: [String: Any] = ["user_text": text, "user_id": userId ?? self.userId]
        if let sessionId { body["session_id"] = sessionId }
        return try await request(method: "POST", path: "server/assistant/respond", body: body)
    }

    func assistantStream(text: String, userId: String? = nil, sessionId: String? = nil, requestId: String? = nil) -> AsyncThrowingStream<String, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    var body: [String: Any] = ["user_text": text, "user_id": userId ?? self.userId]
                    if let sessionId { body["session_id"] = sessionId }
                    if let requestId { body["request_id"] = requestId }
                    var req = try makeRequest(method: "POST", path: "server/assistant/stream", body: body)
                    req.setValue("text/event-stream", forHTTPHeaderField: "Accept")

                    let (bytes, resp) = try await session.bytes(for: req)
                    guard let http = resp as? HTTPURLResponse else { throw AriaError.invalidResponse }
                    guard (200..<300).contains(http.statusCode) else { throw AriaError.httpError(http.statusCode) }

                    guard http.value(forHTTPHeaderField: "Content-Type")?.lowercased().hasPrefix("text/event-stream") == true else { throw AriaError.invalidResponse }
                    var decoder = AssistantStreamDecoder()
                    for try await line in bytes.lines {
                        try Task.checkCancellation()
                        if let delta = try decoder.consume(line) { continuation.yield(delta) }
                        if decoder.completed { break }
                    }
                    try decoder.finish()
                    if self.baseUrl == AppSettings.shared.serverUrl && (userId ?? self.userId) == AppSettings.shared.userId {
                        NotificationCenter.default.post(name: .ariaDataChanged, object: nil)
                        NotificationCenter.default.post(name: .ariaRemindersChanged, object: nil)
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    func briefingToday(userId: String? = nil) async throws -> [String: Any] {
        try await getDict("server/briefing/today", params: ["user_id": userId ?? self.userId])
    }

    func briefingLeave(userId: String? = nil) async throws -> [String: Any] {
        try await getDict("server/briefing/leave", params: ["user_id": userId ?? self.userId])
    }

    func briefingSleep(userId: String? = nil) async throws -> [String: Any] {
        try await getDict("server/briefing/sleep", params: ["user_id": userId ?? self.userId])
    }

    func planningToday(userId: String? = nil) async throws -> [String: Any] {
        try await getDict("server/planning/today", params: ["user_id": userId ?? self.userId])
    }

    func weeklyReport(userId: String? = nil, weeksAgo: Int = 0) async throws -> [String: Any] {
        try await getDict("api/report/weekly", params: ["user_id": userId ?? self.userId, "weeks_ago": "\(weeksAgo)"])
    }

    func insightSummary(userId: String? = nil, days: Int = 7) async throws -> InsightSummaryResponse {
        let data = try await fetch("api/report/summary", params: ["user_id": userId ?? self.userId, "days": "\(days)"])
        return try JSONDecoder().decode(InsightSummaryResponse.self, from: data)
    }

    func listMemory(userId: String? = nil) async throws -> [[String: Any]] {
        try await getList("api/memory", params: ["user_id": userId ?? self.userId])
    }

    func forgetMemory(key: String, userId: String? = nil) async throws -> [String: Any] {
        return try await request(
            method: "DELETE",
            path: "api/memory/entry/by-key",
            params: ["user_id": userId ?? self.userId, "key": key],
            body: nil
        )
    }

    func forgetAllMemory(userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "DELETE", path: "api/memory", params: ["user_id": userId ?? self.userId], body: nil)
    }

    func chatHistory(userId: String? = nil, days: Int = 3) async throws -> [[String: Any]] {
        try await getList("server/chat/history", params: ["user_id": userId ?? self.userId, "days": "\(days)"])
    }

    func profile() async throws -> [String: Any] {
        try await getDict("server/profile")
    }

    func updateProfile(key: String, value: String) async throws -> [String: Any] {
        try await request(method: "PATCH", path: "server/profile", body: [
            "key": key,
            "value": value,
        ])
    }

    func registerFCMToken(_ token: String, userId: String? = nil) async throws {
        _ = try await request(method: "POST", path: "api/device/register", body: [
            "token": token,
            "platform": "ios",
            "user_id": userId ?? self.userId,
        ])
    }

    // MARK: - Device token

    /// 초대 코드로 이 기기를 등록하고 받은 토큰을 키체인에 저장한다.
    /// 400이면 서버 문장(`detail`)이 그대로 `AriaError.serverError`로 올라온다.
    @discardableResult
    func registerDevice(inviteCode: String, deviceName: String) async throws -> DeviceCredential {
        let req = try makeRequest(method: "POST", path: "api/auth/register", body: [
            "invite_code": inviteCode.trimmingCharacters(in: .whitespacesAndNewlines),
            "device_name": deviceName.trimmingCharacters(in: .whitespacesAndNewlines),
        ])
        let (data, resp) = try await session.data(for: req)
        try Self.validate(resp, data: data)
        return try deviceTokens.save(DeviceRegistration.parse(data), for: baseUrl)
    }

    /// 서버에서 이 기기 토큰을 폐기하고 키체인에서 지운다.
    /// 서버가 401이면 이미 폐기·만료된 토큰이므로 로컬만 지운다. 연결 실패 등은 토큰을 남기고 오류를 올린다.
    func unregisterDevice() async throws {
        guard deviceTokens.load(for: baseUrl) != nil else { return }
        do {
            let req = try makeRequest(method: "DELETE", path: "api/auth/devices/current")
            let (data, resp) = try await session.data(for: req)
            try Self.validate(resp, data: data)
        } catch AriaError.httpError(let code) where code == 401 {
            // 서버는 이미 이 토큰을 모른다. 로컬 사본만 정리한다.
        }
        try deviceTokens.remove(for: baseUrl)
    }

    // MARK: - Helpers

    private func buildURL(_ path: String, params: [String: String] = [:]) throws -> URL {
        guard AppSettings.isValidServerURL(baseUrl),
              !path.split(separator: "/").contains(where: {
                  let component = String($0).removingPercentEncoding
                  return component == "." || component == ".."
              }) else { throw AriaError.invalidURL }
        var components = URLComponents(string: baseUrl + path)
        if !params.isEmpty {
            components?.queryItems = params.map { URLQueryItem(name: $0.key, value: $0.value) }
        }
        guard let url = components?.url else { throw AriaError.invalidURL }
        return url
    }

    private func fetch(_ path: String, params: [String: String] = [:]) async throws -> Data {
        let req = try makeRequest(method: "GET", path: path, params: params)
        let (data, resp) = try await session.data(for: req)
        try Self.validate(resp, data: data)
        return data
    }

    private func getDict(_ path: String, params: [String: String] = [:]) async throws -> [String: Any] {
        let data = try await fetch(path, params: params)
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw AriaError.invalidResponse
        }
        return json
    }

    private func getList(_ path: String, params: [String: String] = [:]) async throws -> [[String: Any]] {
        let data = try await fetch(path, params: params)
        guard let json = try JSONSerialization.jsonObject(with: data) as? [[String: Any]] else {
            throw AriaError.invalidResponse
        }
        return json
    }

    private func makeRequest(
        method: String,
        path: String,
        params: [String: String] = [:],
        body: [String: Any]? = nil
    ) throws -> URLRequest {
        var req = URLRequest(url: try buildURL(path, params: params))
        ServerAccessStore.load(for: baseUrl)?.authorize(&req)
        deviceTokens.load(for: baseUrl)?.authorize(&req)
        req.httpMethod = method
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        return req
    }

    private func request(
        method: String,
        path: String,
        params: [String: String] = [:],
        body: [String: Any]?
    ) async throws -> [String: Any] {
        let req = try makeRequest(method: method, path: path, params: params, body: body)
        let (data, resp) = try await session.data(for: req)
        try Self.validate(resp, data: data)
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw AriaError.invalidResponse
        }
        if method != "GET", baseUrl == AppSettings.shared.serverUrl, userId == AppSettings.shared.userId {
            NotificationCenter.default.post(name: .ariaDataChanged, object: nil)
        }
        if ["api/home-mode", "api/events", "api/alarms", "api/goals", "api/day-plan", "api/sleep", "server/capture"].contains(where: { path.hasPrefix($0) }) {
            DispatchQueue.main.async { NotificationCenter.default.post(name: .ariaRemindersChanged, object: nil) }
        }
        return json
    }

    private static func validate(_ response: URLResponse, data: Data) throws {
        guard let http = response as? HTTPURLResponse else { throw AriaError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            if [401, 403, 302, 303, 307, 308].contains(http.statusCode) { throw AriaError.httpError(http.statusCode) }
            if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                let message = (json["detail"] as? String) ?? (json["error"] as? String)
                if let message, !message.isEmpty { throw AriaError.serverError(message) }
            }
            throw AriaError.httpError(http.statusCode)
        }
    }

    private static func encodePathComponent(_ value: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return value.addingPercentEncoding(withAllowedCharacters: allowed) ?? value
    }
}
