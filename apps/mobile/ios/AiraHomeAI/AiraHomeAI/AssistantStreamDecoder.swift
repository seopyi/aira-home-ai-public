import Foundation

struct AssistantStreamDecoder {
    private(set) var completed = false

    mutating func consume(_ line: String) throws -> String? {
        guard line.hasPrefix("data:") else { return nil }
        let payload = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)
        if payload == "[DONE]" { completed = true; return nil }
        guard let data = payload.data(using: .utf8),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw AriaError.invalidResponse
        }
        if let message = json["error"] as? String, !message.isEmpty { throw AriaError.serverError(message) }
        if let intent = json["intent"] as? String,
           ["request_unknown", "request_conflict", "local_tool_error", "server_fast_error", "life_error"].contains(intent) {
            throw AriaError.serverError(json["delta"] as? String ?? "처리 결과를 확인해 주세요.")
        }
        guard let delta = json["delta"] as? String else { throw AriaError.invalidResponse }
        return delta.isEmpty ? nil : delta
    }

    func finish() throws {
        guard completed else { throw AriaError.interruptedResponse }
    }
}
