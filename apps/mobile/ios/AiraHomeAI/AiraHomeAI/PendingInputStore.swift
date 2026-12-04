import Foundation

enum InputChannel: String, Codable { case conversation, capture }

/// 메모 탭 입력칸이 쓰는 저장 위치. ARIA가 담을 곳을 못 정한 글도 여기로 돌아온다.
enum MemoDraft {
    static func scope(_ connectionScope: String) -> String { connectionScope + "/memo/draft" }
}

struct PendingInputStore {
    let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    private func key(_ scope: String) -> String {
        "aria.pending." + Data(scope.utf8).base64EncodedString()
    }

    func load(scope: String) -> [CaptureItem] {
        guard let data = defaults.data(forKey: key(scope)),
              let items = try? JSONDecoder().decode([CaptureItem].self, from: data) else { return [] }
        return items
    }

    func save(_ items: [CaptureItem], scope: String) {
        guard let data = try? JSONEncoder().encode(items) else { return }
        defaults.set(data, forKey: key(scope))
    }

    func loadDraft(scope: String, channel: InputChannel) -> String {
        defaults.string(forKey: key(scope) + ".draft." + channel.rawValue) ?? ""
    }

    func saveDraft(_ text: String, scope: String, channel: InputChannel) {
        defaults.set(text, forKey: key(scope) + ".draft." + channel.rawValue)
    }
}
