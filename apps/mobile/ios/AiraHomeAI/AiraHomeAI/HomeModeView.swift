import SwiftUI
import Combine

struct HomeModeState: Decodable, Equatable {
    let mode: String
    let homeAudioEnabled: Bool
    enum CodingKeys: String, CodingKey { case mode; case homeAudioEnabled = "home_audio_enabled" }
}

@MainActor
final class HomeModeViewModel: ObservableObject {
    @Published private(set) var state: HomeModeState?
    @Published private(set) var isSaving = false
    @Published private(set) var error: String?
    private var isLoading = false
    private var revision = 0
    private let api = AriaAPI(baseUrl: AppSettings.shared.serverUrl)

    func refresh() async {
        guard !isLoading, !isSaving else { return }
        isLoading = true
        defer { isLoading = false }
        let server = api.baseUrl, owner = api.userId
        let startingRevision = revision
        do {
            let result = try await api.homeMode(userId: owner)
            guard startingRevision == revision, server == AppSettings.shared.serverUrl, owner == AppSettings.shared.userId else { return }
            state = result; error = nil
        } catch {
            guard startingRevision == revision, server == AppSettings.shared.serverUrl, owner == AppSettings.shared.userId else { return }
            self.error = "집 상태를 확인하지 못했어요. 연결 후 다시 확인해 주세요."
        }
    }

    func select(_ mode: String) async {
        guard !isSaving, state != nil else { return }
        isSaving = true
        revision += 1
        defer { isSaving = false }
        let server = api.baseUrl, owner = api.userId
        do {
            let updated = try await api.setHomeMode(mode, userId: owner)
            guard server == AppSettings.shared.serverUrl, owner == AppSettings.shared.userId else { return }
            state = updated; error = nil; AriaHaptics.success()
        }
        catch { self.error = "변경이 저장되지 않았어요. 다시 눌러 주세요."; AriaHaptics.error() }
    }
}

struct HomeModeCard: View {
    var isActive = true
    @StateObject private var vm = HomeModeViewModel()
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openURL) private var openURL
    @ObservedObject private var reminders = MobileReminderCoordinator.shared
    private let timer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Label("아리아 안내 모드", systemImage: vm.state?.mode == "away" ? "iphone.radiowaves.left.and.right" : "house.fill").font(.system(size: 13, weight: .medium))
                Spacer()
                if vm.isSaving { ProgressView().tint(AriaTheme.mint) }
            }
            HStack(spacing: 4) { modeButton("집에 있어요", mode: "home", symbol: "house"); modeButton("외출 중", mode: "away", symbol: "figure.walk") }
                .padding(4).background(Capsule().strokeBorder(AriaTheme.hairline, lineWidth: 1))
            Text(vm.state?.mode == "away" ? "외출 중에는 휴대폰 알림으로 알려줘요. 귀가하면 ‘집에 있어요’를 눌러 주세요." : vm.state == nil ? "집 상태를 확인하는 중이에요." : "자동 알림은 집에서 음성으로 안내해요. 주말에도 선택한 모드를 따라요.")
                .font(.system(size: 11)).foregroundColor(AriaTheme.textSecondary)
            Text(reminders.message).font(.system(size: 11)).foregroundColor(AriaTheme.textSecondary)
                .accessibilityIdentifier("mobile-reminder-status")
            HStack(spacing: 16) {
                if reminders.needsPermission {
                    Button("알림 켜기") { Task { await reminders.enable() } }
                    Button("알림 설정") { if let url = URL(string: "app-settings:") { openURL(url) } }
                }
                Button("알림 테스트") { Task { await reminders.test() } }.accessibilityIdentifier("test-mobile-reminder")
                Button("다시 확인") { Task { await reminders.refresh() } }
            }.font(.system(size: 12)).foregroundColor(AriaTheme.mint)
            if let error = vm.error { Text(error).font(.system(size: 11)).foregroundColor(AriaTheme.rose); Button("다시 확인") { Task { await vm.refresh() } }.font(.system(size: 12)) }
        }
        .foregroundColor(AriaTheme.textPrimary).padding(16).ariaSurface()
        .task { await vm.refresh() }
        .onReceive(timer) { _ in if scenePhase == .active && isActive { Task { await vm.refresh() } } }
        .onReceive(NotificationCenter.default.publisher(for: .ariaHomeModeChanged)) { _ in Task { await vm.refresh() } }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { Task { await vm.refresh() } } }
        .onChange(of: vm.state?.mode) { _, mode in if let mode { Task { await reminders.modeChanged(mode) } } }
    }

    private func modeButton(_ label: String, mode: String, symbol: String) -> some View {
        Button { Task { await vm.select(mode) } } label: {
            Label(label, systemImage: symbol).font(.system(size: 13, weight: .medium)).frame(maxWidth: .infinity).frame(minHeight: 40)
                .foregroundColor(vm.state?.mode == mode ? .black : AriaTheme.textSecondary)
                .background(Capsule().fill(vm.state?.mode == mode ? AriaTheme.mint.opacity(0.9) : Color.clear))
        }
        .buttonStyle(.plain).disabled(vm.isSaving || vm.state == nil).accessibilityIdentifier("home-mode-\(mode)")
    }
}

struct HomeGeofenceCard: View {
    @ObservedObject private var geo = HomeGeofence.shared
    @Environment(\.openURL) private var openURL

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Toggle(isOn: Binding(get: { geo.enabled }, set: { geo.setEnabled($0) })) {
                Label("집 위치 자동 전환", systemImage: "location.circle").font(.system(size: 13, weight: .medium))
            }.tint(AriaTheme.mint).accessibilityIdentifier("geofence-toggle")
            Text("집 반경에 들어오면 ‘집에 있어요’, 나가면 ‘외출 중’으로 바꿔요. 직접 누른 모드는 다음에 집을 드나들 때까지 유지돼요. 집 위치는 이 휴대폰에만 저장돼요.")
                .font(.system(size: 11)).foregroundColor(AriaTheme.textSecondary)
            if geo.enabled {
                HStack {
                    Text("반경 \(Int(geo.radius))m").font(.system(size: 12))
                    Stepper("", value: $geo.radius, in: 100...1000, step: 50).labelsHidden()
                }
                Button(geo.home == nil ? "지금 위치를 집으로 등록" : "지금 위치로 집 다시 등록") { geo.registerCurrentLocationAsHome() }
                    .font(.system(size: 12)).foregroundColor(AriaTheme.mint).accessibilityIdentifier("geofence-register")
                if !geo.hasAlwaysPermission {
                    Text("휴대폰이 잠겨 있어도 동작하려면 위치 권한을 ‘항상 허용’으로 바꿔 주세요.")
                        .font(.system(size: 11)).foregroundColor(AriaTheme.rose)
                    Button("위치 권한 설정") { if let url = URL(string: "app-settings:") { openURL(url) } }
                        .font(.system(size: 12)).foregroundColor(AriaTheme.mint)
                }
            }
            if !geo.message.isEmpty { Text(geo.message).font(.system(size: 11)).foregroundColor(AriaTheme.textSecondary) }
        }
        .foregroundColor(AriaTheme.textPrimary).padding(16).ariaSurface()
    }
}
