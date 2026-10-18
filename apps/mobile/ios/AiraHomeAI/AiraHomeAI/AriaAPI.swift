import Foundation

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
    let lastSleep: SleepRecord?
    let latestWeight: WeightRecord?

    enum CodingKeys: String, CodingKey {
        case date, condition
        case selfReportedCondition = "self_reported_condition"
        case waterCups = "water_cups"
        case lastSleep = "last_sleep"
        case latestWeight = "latest_weight"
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

    init(baseUrl: String, userId: String? = nil, session: URLSession? = nil) {
        self.baseUrl = AppSettings.normalize(baseUrl)
        self.userId = userId ?? AppSettings.shared.userId
        self.session = session ?? Self.defaultSession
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

    func listGoals(userId: String? = nil) async throws -> [[String: Any]] {
        try await getList("api/goals", params: [
            "user_id": userId ?? self.userId,
            "status": "",
            "include_archived": "false",
        ])
    }

    func createGoal(_ body: [String: Any]) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/goals", body: body)
    }

    func homeMode(userId: String? = nil) async throws -> HomeModeState {
        let data = try await fetch("api/home-mode", params: ["user_id": userId ?? self.userId])
        return try JSONDecoder().decode(HomeModeState.self, from: data)
    }

    func setHomeMode(_ mode: String, userId: String? = nil) async throws -> HomeModeState {
        let row = try await request(method: "PATCH", path: "api/home-mode", params: ["user_id": userId ?? self.userId], body: ["mode": mode])
        return try JSONDecoder().decode(HomeModeState.self, from: JSONSerialization.data(withJSONObject: row))
    }

    func goalCheckin(_ goalId: String, note: String, eventType: String, userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/goals/\(goalId)/checkins", body: ["user_id": userId ?? self.userId, "note": note, "event_type": eventType])
    }

    func goalCheckins(_ goalId: String, userId: String? = nil) async throws -> [[String: Any]] {
        try await getList("api/goals/\(goalId)/checkins", params: ["user_id": userId ?? self.userId])
    }

    func updateGoal(
        _ goalId: String,
        body: [String: Any],
        userId: String? = nil
    ) async throws -> [String: Any] {
        try await request(
            method: "PATCH",
            path: "api/goals/\(goalId)",
            params: ["user_id": userId ?? self.userId],
            body: body
        )
    }

    func completeGoal(_ goalId: String, userId: String? = nil) async throws -> [String: Any] {
        try await request(
            method: "POST",
            path: "api/goals/\(goalId)/complete",
            params: ["user_id": userId ?? self.userId],
            body: [:]
        )
    }

    func archiveGoal(_ goalId: String, userId: String? = nil) async throws -> [String: Any] {
        try await request(
            method: "DELETE",
            path: "api/goals/\(goalId)",
            params: ["user_id": userId ?? self.userId],
            body: nil
        )
    }

    func createTask(_ body: [String: Any]) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/tasks", body: body)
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
        try await request(method: "POST", path: "api/health/water", params: ["user_id": userId ?? self.userId], body: [:])
    }

    func addWeight(_ weightKg: Double, userId: String? = nil) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/health/weight", body: [
            "weight_kg": weightKg,
            "user_id": userId ?? self.userId,
        ])
    }

    func addCondition(
        _ score: Int,
        note: String? = nil,
        userId: String? = nil
    ) async throws -> [String: Any] {
        var body: [String: Any] = ["score": score, "user_id": userId ?? self.userId]
        if let note, !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            body["note"] = note
        }
        return try await request(method: "POST", path: "api/health/condition", body: body)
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

    func capture(text: String, userId: String? = nil, source: String = "ios", requestId: String? = nil) async throws -> [String: Any] {
        try await request(method: "POST", path: "server/capture", body: [
            "text": text,
            "user_id": userId ?? self.userId,
            "source": source,
            "request_id": requestId as Any? ?? NSNull(),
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
                    let url = try buildURL("server/assistant/stream")
                    var req = URLRequest(url: url)
                    ServerAccessStore.load(for: baseUrl)?.authorize(&req)
                    req.httpMethod = "POST"
                    req.setValue("application/json", forHTTPHeaderField: "Content-Type")
                    req.setValue("text/event-stream", forHTTPHeaderField: "Accept")
                    var body: [String: Any] = ["user_text": text, "user_id": userId ?? self.userId]
                    if let sessionId { body["session_id"] = sessionId }
                    if let requestId { body["request_id"] = requestId }
                    req.httpBody = try JSONSerialization.data(withJSONObject: body)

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

    func listMemory(userId: String? = nil) async throws -> [[String: Any]] {
        try await getList("api/memory", params: ["user_id": userId ?? self.userId])
    }

    func forgetMemory(key: String, userId: String? = nil) async throws -> [String: Any] {
        let encodedKey = Self.encodePathComponent(key)
        return try await request(
            method: "DELETE",
            path: "api/memory/\(encodedKey)",
            params: ["user_id": userId ?? self.userId],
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

    // MARK: - Helpers

    private func buildURL(_ path: String, params: [String: String] = [:]) throws -> URL {
        guard AppSettings.isValidServerURL(baseUrl) else { throw AriaError.invalidURL }
        var components = URLComponents(string: baseUrl + path)
        if !params.isEmpty {
            components?.queryItems = params.map { URLQueryItem(name: $0.key, value: $0.value) }
        }
        guard let url = components?.url else { throw AriaError.invalidURL }
        return url
    }

    private func fetch(_ path: String, params: [String: String] = [:]) async throws -> Data {
        let url = try buildURL(path, params: params)
        var req = URLRequest(url: url)
        ServerAccessStore.load(for: baseUrl)?.authorize(&req)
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

    private func request(
        method: String,
        path: String,
        params: [String: String] = [:],
        body: [String: Any]?
    ) async throws -> [String: Any] {
        let url = try buildURL(path, params: params)
        var req = URLRequest(url: url)
        ServerAccessStore.load(for: baseUrl)?.authorize(&req)
        req.httpMethod = method
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, resp) = try await session.data(for: req)
        try Self.validate(resp, data: data)
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw AriaError.invalidResponse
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
