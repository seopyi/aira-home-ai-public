import Foundation
import Combine
import UserNotifications

extension Notification.Name {
    static let ariaRemindersChanged = Notification.Name("aria.remindersChanged")
}

struct MobileReminderSnapshot: Decodable {
    let mode: String
    let reminders: [MobileReminder]
}

struct MobileReminder: Decodable {
    let id: String
    let userId: String
    let triggerAt: String
    let title: String
    let body: String
    let alarmType: String
    let action: String
    let goalId: String
    let recordedOn: String
    var followsHomeMode = true

    enum CodingKeys: String, CodingKey {
        case id, title, body, action
        case userId = "user_id", triggerAt = "trigger_at", alarmType = "alarm_type"
        case goalId = "goal_id", recordedOn = "recorded_on"
        case followsHomeMode = "follows_home_mode"
    }

    func request(scope: String, owner: String, now: Date) -> UNNotificationRequest? {
        guard userId == owner, let date = ScheduleClock.parse(triggerAt), date > now else { return nil }
        let content = UNMutableNotificationContent()
        content.title = title; content.body = body; content.sound = .default
        content.userInfo = ["user_id": userId, "alarm_id": id, "alarm_type": alarmType,
                            "action": action, "goal_id": goalId, "recorded_on": recordedOn,
                            "source_scope": scope, "follows_home_mode": followsHomeMode]
        if alarmType == "goal_nudge" { content.categoryIdentifier = "ARIA_PRACTICE" }
        var components = GoalReminderClock.calendar.dateComponents([.year, .month, .day, .hour, .minute, .second], from: date)
        components.timeZone = GoalReminderClock.zone
        let trigger = UNCalendarNotificationTrigger(dateMatching: components, repeats: false)
        let scopeId = Data(scope.utf8).base64EncodedString()
        return UNNotificationRequest(identifier: MobileReminderCoordinator.prefix + scopeId + "." + id, content: content, trigger: trigger)
    }
}

@MainActor
protocol ReminderNotificationCenter {
    func authorization() async -> UNAuthorizationStatus
    func authorize() async throws -> Bool
    func pending() async -> [UNNotificationRequest]
    func add(_ request: UNNotificationRequest) async throws
    func remove(_ ids: [String])
    func removeDelivered(_ ids: [String])
}

struct SystemReminderCenter: ReminderNotificationCenter {
    private var center: UNUserNotificationCenter { .current() }
    func authorization() async -> UNAuthorizationStatus { await center.notificationSettings().authorizationStatus }
    func authorize() async throws -> Bool { try await center.requestAuthorization(options: [.alert, .sound, .badge]) }
    func pending() async -> [UNNotificationRequest] { await center.pendingNotificationRequests() }
    func add(_ request: UNNotificationRequest) async throws { try await center.add(request) }
    func remove(_ ids: [String]) { center.removePendingNotificationRequests(withIdentifiers: ids) }
    func removeDelivered(_ ids: [String]) { center.removeDeliveredNotifications(withIdentifiers: ids) }
}

/// Serializes queue updates so a slow away fetch cannot overwrite a later home switch.
@MainActor
final class MobileReminderCoordinator: ObservableObject {
    static let shared = MobileReminderCoordinator()
    static let prefix = "aria.reminder."
    @Published private(set) var message = "휴대폰 알림을 확인하는 중이에요."
    @Published private(set) var needsPermission = false
    @Published private(set) var isSyncing = false
    private let center: any ReminderNotificationCenter
    private let load: @MainActor (AriaAPI) async throws -> MobileReminderSnapshot
    private let remoteConfigured: @MainActor () -> Bool
    private var revision = 0
    private var refreshAgain = false
    private var currentScope: String?
    private var confirmedMode: (scope: String, mode: String)?

    init(center: (any ReminderNotificationCenter)? = nil,
         remoteConfigured: (@MainActor () -> Bool)? = nil,
         load: (@MainActor (AriaAPI) async throws -> MobileReminderSnapshot)? = nil) {
        self.center = center ?? SystemReminderCenter()
        self.remoteConfigured = remoteConfigured ?? { AppDelegate.remotePushConfigured }
        self.load = load ?? { try await $0.mobileReminders() }
    }

    func refresh() async {
        revision += 1
        refreshAgain = true
        guard !isSyncing else { return }
        isSyncing = true
        defer { isSyncing = false }
        while refreshAgain {
            refreshAgain = false
            let start = revision
            let scope = AppSettings.shared.connectionScope
            let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl, userId: AppSettings.shared.userId)
            do {
                let pending = await center.pending()
                let owned = pending.filter { $0.identifier.hasPrefix(Self.prefix) }
                guard start == revision else { continue }
                if currentScope != scope {
                    let foreign = owned.filter { $0.content.userInfo["source_scope"] as? String != scope }.map(\.identifier)
                    center.remove(foreign)
                    center.removeDelivered(foreign)
                    currentScope = scope
                }
                if confirmedMode?.scope == scope && confirmedMode?.mode == "home" {
                    let automatic = owned.filter { $0.content.userInfo["follows_home_mode"] as? Bool == true }.map(\.identifier)
                    center.remove(automatic); center.removeDelivered(automatic)
                }
                let authorization = await center.authorization()
                guard start == revision else { continue }
                needsPermission = ![.authorized, .provisional, .ephemeral].contains(authorization)
                if needsPermission {
                    center.remove(owned.map(\.identifier))
                    message = "휴대폰 알림 권한이 필요해요. 알림 켜기를 눌러 주세요."
                    continue
                }
                if remoteConfigured() {
                    center.remove(owned.map(\.identifier))
                    message = "원격 푸시 설정이 있어요. 아래 테스트는 휴대폰 표시만 확인해요."
                    continue
                }
                let snapshot = try await load(api)
                guard start == revision, scope == AppSettings.shared.connectionScope else { continue }
                confirmedMode = (scope, snapshot.mode)
                let now = Date()
                let candidates = snapshot.reminders.compactMap { $0.request(scope: scope, owner: api.userId, now: now) }
                let available = max(0, 64 - pending.filter { !$0.identifier.hasPrefix(Self.prefix) }.count)
                let requests = Array(candidates.prefix(available))
                let desired = Set(requests.map(\.identifier))
                let removed = owned.filter { !desired.contains($0.identifier) }.map(\.identifier)
                center.remove(removed); center.removeDelivered(removed)
                for request in requests {
                    guard start == revision else { break }
                    // Stable IDs replace edited times/content instead of adding duplicates.
                    try await center.add(request)
                }
                guard start == revision else { continue }
                let overflow = candidates.count > requests.count ? " · 나머지는 앱을 열 때 추가해요" : ""
                message = requests.isEmpty
                    ? (snapshot.mode == "home" ? "집 모드예요. 자동 알림은 집 음성으로 안내해요." : "휴대폰에 예약할 예정 알림이 없어요.")
                    : "휴대폰 알림 \(requests.count)개 예약됨\(overflow)"
            } catch {
                guard start == revision else { continue }
                message = "알림 갱신 실패 · 기존 예약은 유지돼요. 다시 확인해 주세요."
            }
        }
    }

    func enable() async {
        do {
            _ = try await center.authorize()
            await refresh()
        } catch { message = "알림 권한을 요청하지 못했어요. iPhone 설정을 확인해 주세요." }
    }

    func modeChanged(_ mode: String) async {
        confirmedMode = (AppSettings.shared.connectionScope, mode)
        revision += 1
        refreshAgain = true
        if mode == "home" {
            // The mode was already saved. Cancel automatic phone alerts even if
            // fetching the replacement schedule fails immediately afterwards.
            let pending = await center.pending()
            let ids = pending.filter {
                $0.identifier.hasPrefix(Self.prefix) && $0.content.userInfo["follows_home_mode"] as? Bool == true
            }.map(\.identifier)
            center.remove(ids); center.removeDelivered(ids)
        }
        await refresh()
    }

    func test() async {
        do {
            let allowed = try await center.authorize()
            guard allowed else { needsPermission = true; message = "iPhone 설정에서 ARIA 알림을 허용해 주세요."; return }
            let content = UNMutableNotificationContent()
            content.title = "ARIA 알림 테스트"; content.body = "외출 중에는 이런 알림으로 알려드려요."
            content.sound = .default
            content.userInfo = ["action": "open_today", "source_scope": AppSettings.shared.connectionScope]
            try await center.add(UNNotificationRequest(identifier: "aria.test.notification", content: content,
                                                      trigger: UNTimeIntervalNotificationTrigger(timeInterval: 3, repeats: false)))
            message = "3초 뒤 테스트 알림을 예약했어요."
        } catch { message = "테스트 알림을 예약하지 못했어요. 다시 시도해 주세요." }
    }
}
