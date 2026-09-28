import Foundation

enum AriaError: LocalizedError {
    case invalidURL
    case invalidResponse
    case httpError(Int)
    case serverError(String)

    var errorDescription: String? {
        switch self {
        case .invalidURL: return "잘못된 서버 주소예요."
        case .invalidResponse: return "서버 응답을 이해할 수 없어요."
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

struct AriaAPI {
    let baseUrl: String

    private static let session: URLSession = {
        let configuration = URLSessionConfiguration.default
        configuration.timeoutIntervalForRequest = 20
        configuration.timeoutIntervalForResource = 120
        configuration.waitsForConnectivity = true
        return URLSession(configuration: configuration)
    }()

    init(baseUrl: String) {
        self.baseUrl = AppSettings.normalize(baseUrl)
    }

    func health() async throws -> HealthResponse {
        let data = try await fetch("health")
        return try JSONDecoder().decode(HealthResponse.self, from: data)
    }

    func today(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await getDict("api/today", params: ["user_id": userId])
    }

    func todayStatus(userId: String = AppSettings.shared.userId) async throws -> TodayStatusResponse {
        let data = try await fetch("api/today", params: ["user_id": userId])
        return try JSONDecoder().decode(TodayStatusResponse.self, from: data)
    }

    func listEvents(userId: String = AppSettings.shared.userId, days: Int = 7) async throws -> [[String: Any]] {
        try await getList("api/events", params: ["user_id": userId, "days": "\(days)"])
    }

    func listEvents(userId: String = AppSettings.shared.userId, startDate: String, endDate: String) async throws -> [[String: Any]] {
        try await getList("api/events", params: [
            "user_id": userId,
            "start_date": startDate,
            "end_date": endDate,
        ])
    }

    func listTasks(userId: String = AppSettings.shared.userId) async throws -> [[String: Any]] {
        try await getList("api/tasks", params: ["user_id": userId, "include_completed": "false"])
    }

    func completeTask(_ taskId: String) async throws -> [String: Any] {
        try await request(method: "PATCH", path: "api/tasks/\(taskId)/done", body: [:])
    }

    func deleteTask(_ taskId: String) async throws -> [String: Any] {
        try await request(method: "DELETE", path: "api/tasks/\(taskId)", body: nil)
    }

    func listGoals(userId: String = AppSettings.shared.userId) async throws -> [[String: Any]] {
        try await getList("api/goals", params: [
            "user_id": userId,
            "status": "",
            "include_archived": "false",
        ])
    }

    func createGoal(_ body: [String: Any]) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/goals", body: body)
    }

    func updateGoal(
        _ goalId: String,
        body: [String: Any],
        userId: String = AppSettings.shared.userId
    ) async throws -> [String: Any] {
        try await request(
            method: "PATCH",
            path: "api/goals/\(goalId)",
            params: ["user_id": userId],
            body: body
        )
    }

    func completeGoal(_ goalId: String, userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await request(
            method: "POST",
            path: "api/goals/\(goalId)/complete",
            params: ["user_id": userId],
            body: [:]
        )
    }

    func archiveGoal(_ goalId: String, userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await request(
            method: "DELETE",
            path: "api/goals/\(goalId)",
            params: ["user_id": userId],
            body: nil
        )
    }

    func createTask(_ body: [String: Any]) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/tasks", body: body)
    }

    func listAlarms(userId: String = AppSettings.shared.userId) async throws -> [[String: Any]] {
        try await getList("api/alarms", params: ["user_id": userId])
    }

    func deleteAlarm(_ alarmId: String) async throws -> [String: Any] {
        try await request(method: "DELETE", path: "api/alarms/\(alarmId)", body: nil)
    }

    func conditionToday(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await getDict("api/condition/today", params: ["user_id": userId])
    }

    func sleepStats(userId: String = AppSettings.shared.userId, days: Int = 7) async throws -> [String: Any] {
        try await getDict("api/sleep/stats", params: ["user_id": userId, "days": "\(days)"])
    }

    func addWater(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/health/water", params: ["user_id": userId], body: [:])
    }

    func addWeight(_ weightKg: Double, userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/health/weight", body: [
            "weight_kg": weightKg,
            "user_id": userId,
        ])
    }

    func addCondition(
        _ score: Int,
        note: String? = nil,
        userId: String = AppSettings.shared.userId
    ) async throws -> [String: Any] {
        var body: [String: Any] = ["score": score, "user_id": userId]
        if let note, !note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            body["note"] = note
        }
        return try await request(method: "POST", path: "api/health/condition", body: body)
    }

    func activeSleep(userId: String = AppSettings.shared.userId) async throws -> ActiveSleepResponse {
        let data = try await fetch("api/sleep/active", params: ["user_id": userId])
        return try JSONDecoder().decode(ActiveSleepResponse.self, from: data)
    }

    func startSleep(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/sleep/start", body: ["user_id": userId])
    }

    func endSleep(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await request(method: "POST", path: "api/sleep/end", body: ["user_id": userId])
    }

    func capture(text: String, userId: String = AppSettings.shared.userId, source: String = "ios") async throws -> [String: Any] {
        try await request(method: "POST", path: "server/capture", body: [
            "text": text,
            "user_id": userId,
            "source": source,
        ])
    }

    func assistantRespond(text: String, userId: String = AppSettings.shared.userId, sessionId: String? = nil) async throws -> [String: Any] {
        var body: [String: Any] = ["user_text": text, "user_id": userId]
        if let sessionId { body["session_id"] = sessionId }
        return try await request(method: "POST", path: "server/assistant/respond", body: body)
    }

    func assistantStream(text: String, userId: String = AppSettings.shared.userId, sessionId: String? = nil) -> AsyncThrowingStream<String, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let url = try buildURL("server/assistant/stream")
                    var req = URLRequest(url: url)
                    req.httpMethod = "POST"
                    req.setValue("application/json", forHTTPHeaderField: "Content-Type")
                    req.setValue("text/event-stream", forHTTPHeaderField: "Accept")
                    var body: [String: Any] = ["user_text": text, "user_id": userId]
                    if let sessionId { body["session_id"] = sessionId }
                    req.httpBody = try JSONSerialization.data(withJSONObject: body)

                    let (bytes, resp) = try await Self.session.bytes(for: req)
                    guard let http = resp as? HTTPURLResponse else { throw AriaError.invalidResponse }
                    guard (200..<300).contains(http.statusCode) else { throw AriaError.httpError(http.statusCode) }

                    for try await line in bytes.lines {
                        try Task.checkCancellation()
                        guard line.hasPrefix("data: ") else { continue }
                        let payload = String(line.dropFirst(6))
                        if payload == "[DONE]" { break }
                        if let data = payload.data(using: .utf8),
                           let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                            if let message = json["error"] as? String, !message.isEmpty {
                                throw AriaError.serverError(message)
                            }
                            if let delta = json["delta"] as? String, !delta.isEmpty {
                                continuation.yield(delta)
                            }
                        }
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    func briefingToday(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await getDict("server/briefing/today", params: ["user_id": userId])
    }

    func briefingLeave(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await getDict("server/briefing/leave", params: ["user_id": userId])
    }

    func briefingSleep(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await getDict("server/briefing/sleep", params: ["user_id": userId])
    }

    func planningToday(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await getDict("server/planning/today", params: ["user_id": userId])
    }

    func weeklyReport(userId: String = AppSettings.shared.userId, weeksAgo: Int = 0) async throws -> [String: Any] {
        try await getDict("api/report/weekly", params: ["user_id": userId, "weeks_ago": "\(weeksAgo)"])
    }

    func listMemory(userId: String = AppSettings.shared.userId) async throws -> [[String: Any]] {
        try await getList("api/memory", params: ["user_id": userId])
    }

    func forgetMemory(key: String, userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        let encodedKey = Self.encodePathComponent(key)
        return try await request(
            method: "DELETE",
            path: "api/memory/\(encodedKey)",
            params: ["user_id": userId],
            body: nil
        )
    }

    func forgetAllMemory(userId: String = AppSettings.shared.userId) async throws -> [String: Any] {
        try await request(method: "DELETE", path: "api/memory", params: ["user_id": userId], body: nil)
    }

    func chatHistory(userId: String = AppSettings.shared.userId, days: Int = 3) async throws -> [[String: Any]] {
        try await getList("server/chat/history", params: ["user_id": userId, "days": "\(days)"])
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

    func registerFCMToken(_ token: String, userId: String = AppSettings.shared.userId) async throws {
        _ = try await request(method: "POST", path: "api/device/register", body: [
            "token": token,
            "platform": "ios",
            "user_id": userId,
        ])
    }

    // MARK: - Helpers

    private func buildURL(_ path: String, params: [String: String] = [:]) throws -> URL {
        var components = URLComponents(string: baseUrl + path)
        if !params.isEmpty {
            components?.queryItems = params.map { URLQueryItem(name: $0.key, value: $0.value) }
        }
        guard let url = components?.url else { throw AriaError.invalidURL }
        return url
    }

    private func fetch(_ path: String, params: [String: String] = [:]) async throws -> Data {
        let url = try buildURL(path, params: params)
        let (data, resp) = try await Self.session.data(from: url)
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
        req.httpMethod = method
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, resp) = try await Self.session.data(for: req)
        try Self.validate(resp, data: data)
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw AriaError.invalidResponse
        }
        return json
    }

    private static func validate(_ response: URLResponse, data: Data) throws {
        guard let http = response as? HTTPURLResponse else { throw AriaError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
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
