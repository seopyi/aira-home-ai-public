import Foundation
import Combine

enum PersonalStatusMutation: Equatable {
    case water
    case weight
    case sleep
}

@MainActor
final class PersonalStatusViewModel: ObservableObject {
    @Published private(set) var snapshot: TodayStatusResponse?
    @Published private(set) var activeSleep: ActiveSleepResponse?
    @Published private(set) var isLoading = false
    @Published private(set) var mutation: PersonalStatusMutation?
    @Published private(set) var feedbackMessage: String?
    @Published private(set) var errorMessage: String?
    @Published private(set) var sleepStateIsCurrent = false

    private let loadToday: @MainActor () async throws -> TodayStatusResponse
    private let loadSleep: @MainActor () async throws -> ActiveSleepResponse
    private var revision = 0

    init(settings: AppSettings? = nil,
         loadToday: (@MainActor () async throws -> TodayStatusResponse)? = nil,
         loadSleep: (@MainActor () async throws -> ActiveSleepResponse)? = nil) {
        let settings = settings ?? .shared
        let api = AriaAPI(baseUrl: settings.serverUrl, userId: settings.userId)
        self.api = api
        self.loadToday = loadToday ?? { try await api.todayStatus() }
        self.loadSleep = loadSleep ?? { try await api.activeSleep() }
    }

    private let api: AriaAPI

    var isSleeping: Bool { activeSleep?.active == true }
    var isMutating: Bool { mutation != nil }

    func refresh() {
        Task { await refreshAndWait() }
    }

    func refreshAndWait() async {
        guard mutation == nil else { return }
        await reload(showLoading: snapshot == nil)
    }

    @discardableResult
    func addWater() async -> Bool {
        await perform(.water, success: "물 500mL를 기록했어요.") {
            _ = try await self.api.addWater()
        }
    }

    @discardableResult
    func recordWeight(_ weightKg: Double) async -> Bool {
        guard (20.0...300.0).contains(weightKg) else {
            errorMessage = "몸무게는 20kg부터 300kg 사이로 입력해 주세요."
            AriaHaptics.error()
            return false
        }
        return await perform(.weight, success: "몸무게 \(Self.weightText(weightKg))kg를 기록했어요.") {
            _ = try await self.api.addWeight(weightKg)
        }
    }

    @discardableResult
    func toggleSleep() async -> Bool {
        guard sleepStateIsCurrent else {
            errorMessage = "현재 수면 상태를 먼저 새로고침해 주세요."
            return false
        }
        if isSleeping {
            return await perform(.sleep, success: "기상 시간과 수면 시간을 기록했어요.") {
                _ = try await self.api.endSleep()
            }
        }
        return await perform(.sleep, success: "취침 기록을 시작했어요. 푹 쉬어요.") {
            _ = try await self.api.startSleep()
        }
    }

    func clearMessages() {
        feedbackMessage = nil
        errorMessage = nil
    }

    private func reload(showLoading: Bool) async {
        revision += 1
        let startingRevision = revision
        sleepStateIsCurrent = false
        if showLoading { isLoading = true }
        defer { if revision == startingRevision { isLoading = false } }

        async let today = try? await loadToday()
        async let sleep = try? await loadSleep()
        let (loadedToday, loadedSleep) = await (today, sleep)
        guard revision == startingRevision, !Task.isCancelled else { return }

        if let loadedToday { snapshot = loadedToday }
        if let loadedSleep { activeSleep = loadedSleep; sleepStateIsCurrent = true }
        if loadedToday == nil && loadedSleep == nil {
            errorMessage = "서버에서 오늘 상태를 불러오지 못했어요."
        } else if loadedToday == nil {
            errorMessage = "오늘 건강 기록을 갱신하지 못했어요. 표시된 기록은 마지막 확인 내용이에요."
        } else if loadedSleep == nil {
            errorMessage = "현재 수면 상태를 확인하지 못했어요. 새로고침 후 취침·기상을 기록해 주세요."
        } else {
            errorMessage = nil
        }
    }

    private func perform(
        _ nextMutation: PersonalStatusMutation,
        success: String,
        operation: @escaping () async throws -> Void
    ) async -> Bool {
        guard mutation == nil else { return false }
        // Reads started before this write must not replace its refreshed result.
        revision += 1
        isLoading = false
        mutation = nextMutation
        feedbackMessage = nil
        errorMessage = nil
        defer { mutation = nil }

        do {
            try await operation()
            await reload(showLoading: false)
            feedbackMessage = success
            AriaHaptics.success()
            return true
        } catch {
            errorMessage = error.localizedDescription
            AriaHaptics.error()
            return false
        }
    }

    nonisolated static func weightText(_ value: Double) -> String {
        value.rounded() == value ? String(Int(value)) : String(format: "%.1f", value)
    }

    nonisolated static func durationText(_ minutes: Int?) -> String {
        guard let minutes, minutes > 0 else { return "기록 없음" }
        let hours = minutes / 60
        let remainder = minutes % 60
        if hours == 0 { return "\(remainder)분" }
        if remainder == 0 { return "\(hours)시간" }
        return "\(hours)시간 \(remainder)분"
    }
}
