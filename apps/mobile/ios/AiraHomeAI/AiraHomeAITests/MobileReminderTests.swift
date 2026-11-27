import Foundation
import Testing
import UserNotifications
@testable import AiraHomeAI

@Suite(.serialized)
@MainActor
struct MobileReminderTests {
    private var owner: String { AppSettings.shared.userId }
    private var scope: String { AppSettings.shared.connectionScope }
    private func reminder(id: String = "gym", minutes: Int = 60, title: String = "운동", user: String? = nil) -> MobileReminder {
        MobileReminder(id: id, userId: user ?? owner,
                       triggerAt: GoalReminderClock.format(Date().addingTimeInterval(Double(minutes * 60)), pattern: "yyyy-MM-dd'T'HH:mm:ss"),
                       title: title, body: "헬스장으로 출발해요.", alarmType: "goal_nudge", action: "open_goals",
                       goalId: "goal-1", recordedOn: GoalReminderClock.day(Date()))
    }

    @Test func requestPreservesKoreanTimeAndActionContext() throws {
        let row = reminder()
        let request = try #require(row.request(scope: scope, owner: owner, now: Date()))
        let trigger = try #require(request.trigger as? UNCalendarNotificationTrigger)
        #expect(trigger.dateComponents.timeZone == GoalReminderClock.zone)
        #expect(trigger.nextTriggerDate() == ScheduleClock.parse(row.triggerAt))
        #expect(!trigger.repeats)
        #expect(request.content.sound != nil)
        #expect(request.content.categoryIdentifier == "ARIA_PRACTICE")
        #expect(request.content.userInfo["user_id"] as? String == owner)
        #expect(request.content.userInfo["source_scope"] as? String == scope)
        #expect(request.content.userInfo["action"] as? String == "open_goals")
        #expect(request.content.userInfo["recorded_on"] as? String == row.recordedOn)
    }

    @Test func staleOrForeignRequestsAreRejectedAndScopesHaveDistinctIds() throws {
        #expect(reminder(minutes: -1).request(scope: scope, owner: owner, now: Date()) == nil)
        #expect(reminder(user: "another-owner").request(scope: scope, owner: owner, now: Date()) == nil)
        let first = try #require(reminder().request(scope: scope, owner: owner, now: Date()))
        let other = try #require(reminder().request(scope: scope + "other", owner: owner, now: Date()))
        #expect(first.identifier != other.identifier)
    }

    @Test func homeAwayAndEditsReplaceTheLocalQueue() async throws {
        let center = FakeReminderCenter()
        let source = ReminderTestSource(snapshot: MobileReminderSnapshot(mode: "away", reminders: [reminder()]))
        let coordinator = MobileReminderCoordinator(center: center, remoteConfigured: { false }, load: { _ in try source.load() })
        await coordinator.refresh()
        #expect(center.requests.count == 1)
        #expect(coordinator.message == "휴대폰 알림 1개 예약됨")
        let id = try #require(center.requests.keys.first)
        source.snapshot = MobileReminderSnapshot(mode: "away", reminders: [reminder(minutes: 90, title: "공부 30분 연장")])
        await coordinator.refresh()
        #expect(center.requests.count == 1)
        #expect(center.requests[id]?.content.title == "공부 30분 연장")
        source.snapshot = MobileReminderSnapshot(mode: "home", reminders: [])
        await coordinator.refresh()
        #expect(center.requests.isEmpty)
    }

    @Test func permissionDenialClearsReservationsAndDoesNotFetch() async {
        let center = FakeReminderCenter()
        center.status = .denied
        var fetched = false
        let coordinator = MobileReminderCoordinator(center: center, remoteConfigured: { false }, load: { _ in
            fetched = true; return MobileReminderSnapshot(mode: "away", reminders: [])
        })
        await coordinator.refresh()
        #expect(coordinator.needsPermission)
        #expect(!fetched)
        await coordinator.test()
        #expect(center.requests.isEmpty)
        #expect(coordinator.message.contains("허용"))
    }

    @Test func offlineKeepsPreviouslyScheduledReminders() async {
        let center = FakeReminderCenter()
        let source = ReminderTestSource(snapshot: MobileReminderSnapshot(mode: "away", reminders: [reminder()]))
        let coordinator = MobileReminderCoordinator(center: center, remoteConfigured: { false }, load: { _ in try source.load() })
        await coordinator.refresh()
        source.offline = true
        await coordinator.refresh()
        #expect(center.requests.count == 1)
        #expect(coordinator.message.contains("갱신 실패"))
        let restarted = MobileReminderCoordinator(center: center, remoteConfigured: { false }, load: { _ in try source.load() })
        await restarted.refresh()
        #expect(center.requests.count == 1)
        await coordinator.modeChanged("home")
        #expect(center.requests.isEmpty)
    }

    @Test func remoteTransportDoesNotAlsoScheduleLocalDuplicates() async {
        let center = FakeReminderCenter()
        var fetched = false
        let coordinator = MobileReminderCoordinator(center: center, remoteConfigured: { true }, load: { _ in
            fetched = true; return MobileReminderSnapshot(mode: "away", reminders: [])
        })
        await coordinator.refresh()
        #expect(!fetched)
        #expect(center.requests.isEmpty)
        #expect(coordinator.message.contains("원격 푸시"))
    }

    @Test func queueCapacityIsSharedWithOtherNotifications() async throws {
        let center = FakeReminderCenter()
        try await center.add(UNNotificationRequest(identifier: "another-feature", content: UNMutableNotificationContent(), trigger: nil))
        let rows = (0..<70).map { reminder(id: "alarm-\($0)", minutes: $0 + 1) }
        let coordinator = MobileReminderCoordinator(center: center, remoteConfigured: { false }, load: { _ in
            MobileReminderSnapshot(mode: "away", reminders: rows)
        })
        await coordinator.refresh()
        #expect(center.requests.count == 64)
        #expect(center.requests["another-feature"] != nil)
        #expect(coordinator.message.contains("나머지"))
    }

    @Test func homeSwitchDuringAnAwayFetchWins() async {
        let center = FakeReminderCenter()
        let row = reminder()
        var continuation: CheckedContinuation<MobileReminderSnapshot, Never>?
        var calls = 0
        let coordinator = MobileReminderCoordinator(center: center, remoteConfigured: { false }, load: { _ in
            calls += 1
            if calls == 1 { return await withCheckedContinuation { continuation = $0 } }
            return MobileReminderSnapshot(mode: "home", reminders: [])
        })
        let first = Task { await coordinator.refresh() }
        while continuation == nil { await Task.yield() }
        await coordinator.refresh()
        continuation?.resume(returning: MobileReminderSnapshot(mode: "away", reminders: [row]))
        await first.value
        #expect(calls == 2)
        #expect(center.requests.isEmpty)
        #expect(coordinator.message.contains("집 모드"))
    }

    @Test func testButtonSchedulesAnAudibleNotification() async throws {
        let center = FakeReminderCenter()
        let coordinator = MobileReminderCoordinator(center: center, remoteConfigured: { false })
        await coordinator.test()
        let request = try #require(center.requests.values.first)
        let trigger = try #require(request.trigger as? UNTimeIntervalNotificationTrigger)
        #expect(trigger.timeInterval == 3)
        #expect(request.content.sound != nil)
        #expect(request.content.userInfo["source_scope"] as? String == scope)
    }

    @Test func homeSwitchDuringQueueInsertionCancelsEvenWhenTheNextFetchFails() async {
        let center = FakeReminderCenter()
        var insertion: CheckedContinuation<Void, Never>?
        center.beforeAdd = { await withCheckedContinuation { insertion = $0 } }
        let source = ReminderTestSource(snapshot: MobileReminderSnapshot(mode: "away", reminders: [reminder()]))
        let coordinator = MobileReminderCoordinator(center: center, remoteConfigured: { false }, load: { _ in try source.load() })
        let first = Task { await coordinator.refresh() }
        while insertion == nil { await Task.yield() }
        source.offline = true
        await coordinator.modeChanged("home")
        insertion?.resume()
        await first.value
        #expect(center.requests.isEmpty)
    }

    @Test func coldStartRetainsGenericNotificationDestination() {
        let route = PracticeNotificationRoute()
        route.open(error: nil, action: "open_today")
        #expect(route.take()?.action == "open_today")
        #expect(route.take() == nil)
    }
}

@MainActor
private final class FakeReminderCenter: ReminderNotificationCenter {
    var status: UNAuthorizationStatus = .authorized
    var requests: [String: UNNotificationRequest] = [:]
    var beforeAdd: (() async -> Void)?
    func authorization() async -> UNAuthorizationStatus { status }
    func authorize() async throws -> Bool { status == .authorized }
    func pending() async -> [UNNotificationRequest] { Array(requests.values) }
    func add(_ request: UNNotificationRequest) async throws {
        if let beforeAdd { await beforeAdd() }
        requests[request.identifier] = request
    }
    func remove(_ ids: [String]) { ids.forEach { requests.removeValue(forKey: $0) } }
    func removeDelivered(_ ids: [String]) {}
}

@MainActor
private final class ReminderTestSource {
    var snapshot: MobileReminderSnapshot
    var offline = false
    init(snapshot: MobileReminderSnapshot) { self.snapshot = snapshot }
    func load() throws -> MobileReminderSnapshot {
        if offline { throw URLError(.notConnectedToInternet) }
        return snapshot
    }
}
