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
    private let timer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Label("집 아리아", systemImage: vm.state?.mode == "away" ? "speaker.slash.fill" : "house.fill").font(.system(size: 14, weight: .semibold))
                Spacer()
                if vm.isSaving { ProgressView().tint(AriaTheme.mint) }
            }
            HStack(spacing: 8) { modeButton("집에 있어요", mode: "home", symbol: "house"); modeButton("외출 중", mode: "away", symbol: "figure.walk") }
            Text(vm.state?.mode == "away" ? "집에서는 말하지 않아요. 귀가하면 ‘집에 있어요’를 눌러 주세요." : vm.state == nil ? "집 상태를 확인하는 중이에요." : "집 음성 안내가 켜져 있어요. 목표 확인은 목표별로 설정해요.")
                .font(.system(size: 11)).foregroundColor(AriaTheme.textSecondary)
            if let error = vm.error { Text(error).font(.system(size: 11)).foregroundColor(AriaTheme.rose); Button("다시 확인") { Task { await vm.refresh() } }.font(.system(size: 12)) }
        }
        .foregroundColor(AriaTheme.textPrimary).padding(16).background(RoundedRectangle(cornerRadius: 18).fill(AriaTheme.surface))
        .task { await vm.refresh() }
        .onReceive(timer) { _ in if scenePhase == .active && isActive { Task { await vm.refresh() } } }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { Task { await vm.refresh() } } }
    }

    private func modeButton(_ label: String, mode: String, symbol: String) -> some View {
        Button { Task { await vm.select(mode) } } label: {
            Label(label, systemImage: symbol).font(.system(size: 13, weight: .medium)).frame(maxWidth: .infinity).padding(.vertical, 10)
                .foregroundColor(vm.state?.mode == mode ? .black : AriaTheme.textSecondary)
                .background(Capsule().fill(vm.state?.mode == mode ? AriaTheme.mint : AriaTheme.surface2))
        }
        .buttonStyle(.plain).disabled(vm.isSaving || vm.state == nil).accessibilityIdentifier("home-mode-\(mode)")
    }
}
