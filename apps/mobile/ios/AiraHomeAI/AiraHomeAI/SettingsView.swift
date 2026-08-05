import SwiftUI
import UserNotifications

struct SettingsView: View {
    @ObservedObject private var settings = AppSettings.shared
    @State private var urlInput = ""
    @State private var userIdInput = ""
    @State private var displayNameInput = ""
    @State private var statusMessage = ""
    @State private var isTesting = false
    @State private var notificationStatus = "확인 중"
    @State private var showMemory = false

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()

            VStack(spacing: 0) {
                AriaTopBar()
                AriaScreenTitle(title: "설정")

                ScrollView(showsIndicators: false) {
                    VStack(spacing: 12) {
                        ServerStatusCard(
                            isTesting: isTesting,
                            statusMessage: statusMessage,
                            serverUrl: settings.serverUrl,
                            onTest: testConnection
                        )

                        if shouldWarnAboutLocalhost {
                            DeviceWarningCard()
                        }

                        SettingsGroup {
                            SettingsInfoRow(icon: "keyboard", tint: AriaTheme.mint, label: "iPhone 입력", value: "텍스트")
                            SettingsInfoRow(icon: "house", tint: AriaTheme.purple, label: "집 음성 기능", value: "PC 클라이언트")
                            SettingsInfoRow(icon: "brain.head.profile", tint: AriaTheme.amber, label: "AI 처리", value: "ARIA 서버")
                        }

                        SettingsGroup {
                            SettingsToggleRow(icon: "moon", tint: Color(red: 0.39, green: 0.39, blue: 1.0), label: "취침 브리핑 표시", isOn: sleepBriefingBinding)
                            SettingsToggleRow(icon: "iphone.radiowaves.left.and.right", tint: AriaTheme.textSecondary, label: "진동 응답", isOn: hapticResponseBinding)
                        }

                        SettingsGroup {
                            Button(action: requestNotificationPermission) {
                                SettingsRowShell(icon: "bell.badge", tint: AriaTheme.mint, label: "알림 권한") {
                                    Text(notificationStatus)
                                        .font(.system(size: 12))
                                        .foregroundColor(AriaTheme.textDim)
                                    Image(systemName: "chevron.right")
                                        .font(.system(size: 11, weight: .semibold))
                                        .foregroundColor(AriaTheme.textDim.opacity(0.7))
                                }
                            }
                            .buttonStyle(.plain)
                        }

                        // 사용자 데이터
                        SettingsGroup {
                            Button(action: { showMemory = true }) {
                                SettingsRowShell(icon: "brain", tint: AriaTheme.purple, label: "장기 기억") {
                                    Image(systemName: "chevron.right")
                                        .font(.system(size: 11, weight: .semibold))
                                        .foregroundColor(AriaTheme.textDim.opacity(0.7))
                                }
                            }
                            .buttonStyle(.plain)
                        }

                        // 사용자 프로필
                        VStack(alignment: .leading, spacing: 10) {
                            AriaSectionHeader(title: "사용자 프로필")
                            TextField("홈에서 부를 이름", text: $displayNameInput)
                                .autocorrectionDisabled()
                                .font(.system(size: 14))
                                .foregroundColor(AriaTheme.textPrimary)
                                .padding(14)
                                .background(
                                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                                        .fill(AriaTheme.surface)
                                        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
                                )

                            TextField("default", text: $userIdInput)
                                .autocorrectionDisabled()
                                .font(.system(size: 13, weight: .medium, design: .monospaced))
                                .foregroundColor(AriaTheme.textPrimary)
                                .padding(14)
                                .background(
                                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                                        .fill(AriaTheme.surface)
                                        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
                                )
                                #if os(iOS)
                                .textInputAutocapitalization(.never)
                                #endif

                            Button("저장") {
                                settings.updateDisplayName(displayNameInput)
                                settings.updateUserId(userIdInput)
                                displayNameInput = settings.displayName
                                userIdInput = settings.userId
                                statusMessage = "프로필 저장됨: \(settings.displayName) / \(settings.userId)"
                            }
                            .buttonStyle(PrimarySmallButtonStyle())
                        }
                        .padding(.top, 4)

                        VStack(alignment: .leading, spacing: 10) {
                            AriaSectionHeader(title: "서버 주소")
                            TextField("http://192.168.0.10:8000/", text: $urlInput)
                                .autocorrectionDisabled()
                                .font(.system(size: 13, weight: .medium, design: .monospaced))
                                .foregroundColor(AriaTheme.textPrimary)
                                .padding(14)
                                .background(
                                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                                        .fill(AriaTheme.surface)
                                        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
                                )
                                #if os(iOS)
                                .keyboardType(.URL)
                                .textInputAutocapitalization(.never)
                                #endif

                            HStack(spacing: 10) {
                                Button(action: testConnection) {
                                    if isTesting {
                                        ProgressView().tint(AriaTheme.bg).scaleEffect(0.8)
                                    } else {
                                        Text("테스트")
                                    }
                                }
                                .buttonStyle(PrimarySmallButtonStyle())
                                .disabled(isTesting)

                                Button("저장", action: save)
                                    .buttonStyle(PrimarySmallButtonStyle())

                                Button("초기화") {
                                    settings.resetToDefault()
                                    urlInput = settings.serverUrl
                                    statusMessage = "기본값으로 복원됐어요."
                                }
                                .buttonStyle(SecondarySmallButtonStyle())
                            }
                        }
                        .padding(.top, 4)

                        Text("실제 iPhone에서는 localhost가 아니라 Mac mini의 Wi-Fi IP를 사용하세요. 예: http://192.168.0.10:8000/")
                            .font(AriaTheme.caption())
                            .foregroundColor(AriaTheme.textDim)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.top, 4)

                        Spacer().frame(height: 100)
                    }
                    .padding(.horizontal, 20)
                    .padding(.bottom, 24)
                }
            }
        }
        .sheet(isPresented: $showMemory) {
            MemoryView()
                .presentationDetents([.large])
                .presentationDragIndicator(.visible)
        }
        .onAppear {
            urlInput = settings.serverUrl
            userIdInput = settings.userId
            displayNameInput = settings.displayName
            refreshNotificationStatus()
        }
    }

    private var sleepBriefingBinding: Binding<Bool> {
        Binding(
            get: { settings.sleepBriefingEnabled },
            set: { settings.updateSleepBriefingEnabled($0) }
        )
    }

    private var hapticResponseBinding: Binding<Bool> {
        Binding(
            get: { settings.hapticResponseEnabled },
            set: { settings.updateHapticResponseEnabled($0) }
        )
    }

    private func refreshNotificationStatus() {
        UNUserNotificationCenter.current().getNotificationSettings { current in
            DispatchQueue.main.async {
                switch current.authorizationStatus {
                case .authorized, .provisional, .ephemeral:
                    #if canImport(FirebaseMessaging)
                    notificationStatus = "허용됨"
                    #else
                    notificationStatus = "권한 허용 · FCM 미설정"
                    #endif
                case .denied:
                    notificationStatus = "차단됨"
                case .notDetermined:
                    notificationStatus = "설정 필요"
                @unknown default:
                    notificationStatus = "확인 필요"
                }
            }
        }
    }

    private func requestNotificationPermission() {
        Task {
            let granted = await AppDelegate.requestNotificationAuthorization()
            if granted {
                refreshNotificationStatus()
            } else {
                notificationStatus = "차단됨"
            }
        }
    }

    private func testConnection() {
        let url = AppSettings.normalize(urlInput)
        guard AppSettings.isValidServerURL(url) else {
            statusMessage = "올바른 http 또는 https 서버 주소를 입력해 주세요."
            return
        }
        if isPhysicalDevice && AppSettings.isLocalhost(url) {
            statusMessage = "실기기에서는 localhost 대신 Mac mini IP를 입력해야 해요."
            return
        }
        isTesting = true
        Task {
            defer { isTesting = false }
            do {
                let health = try await AriaAPI(baseUrl: url).health()
                statusMessage = "연결 성공: \(health.service ?? "aria-server") / ok=\(health.ok)"
            } catch {
                statusMessage = "연결 실패: \(error.localizedDescription)"
            }
        }
    }

    private func save() {
        guard AppSettings.isValidServerURL(urlInput) else {
            statusMessage = "올바른 http 또는 https 서버 주소를 입력해 주세요."
            return
        }
        settings.updateServerUrl(urlInput)
        urlInput = settings.serverUrl
        statusMessage = "저장 완료: \(settings.serverUrl)"
    }

    private var shouldWarnAboutLocalhost: Bool {
        isPhysicalDevice && AppSettings.isLocalhost(urlInput.isEmpty ? settings.serverUrl : urlInput)
    }

    private var isPhysicalDevice: Bool {
        #if targetEnvironment(simulator)
        return false
        #else
        return true
        #endif
    }
}

private struct DeviceWarningCard: View {
    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle")
                .font(.system(size: 15, weight: .semibold))
                .foregroundColor(AriaTheme.amber)
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: 4) {
                Text("iPhone에서는 localhost로 서버에 연결할 수 없어요.")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundColor(AriaTheme.textPrimary)
                Text("Mac mini와 같은 Wi-Fi에 연결한 뒤 Mac mini IP 주소를 서버 주소에 넣어주세요.")
                    .font(AriaTheme.caption())
                    .foregroundColor(AriaTheme.textDim)
                    .lineSpacing(3)
            }
            Spacer()
        }
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(AriaTheme.amber.opacity(0.07))
                .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(AriaTheme.amber.opacity(0.16), lineWidth: 1))
        )
    }
}

private struct ServerStatusCard: View {
    let isTesting: Bool
    let statusMessage: String
    let serverUrl: String
    let onTest: () -> Void

    var connected: Bool {
        statusMessage.contains("성공")
    }

    var body: some View {
        Button(action: onTest) {
            HStack(spacing: 6) {
                Circle()
                    .fill(connected ? AriaTheme.mint : AriaTheme.amber)
                    .frame(width: 6, height: 6)
                    .shadow(color: (connected ? AriaTheme.mint : AriaTheme.amber).opacity(0.7), radius: 6)

                Text(isTesting ? "확인 중" : connected ? "서버 연결됨" : "서버 확인 필요")
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .tracking(0.6)
                    .foregroundColor((connected ? AriaTheme.mint : AriaTheme.amber).opacity(0.75))

                Spacer()

                Text(shortServer(serverUrl))
                    .font(.system(size: 10, weight: .medium, design: .monospaced))
                    .foregroundColor(AriaTheme.textDim)
                    .lineLimit(1)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .background(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .fill((connected ? AriaTheme.mint : AriaTheme.amber).opacity(0.06))
                    .overlay(
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .strokeBorder((connected ? AriaTheme.mint : AriaTheme.amber).opacity(0.12), lineWidth: 1)
                    )
            )
        }
        .buttonStyle(.plain)
    }

    private func shortServer(_ url: String) -> String {
        url.replacingOccurrences(of: "http://", with: "")
            .replacingOccurrences(of: "https://", with: "")
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
    }
}

private struct SettingsGroup<Content: View>: View {
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(spacing: 0) {
            content()
        }
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
        )
    }
}

private struct SettingsInfoRow: View {
    let icon: String
    let tint: Color
    let label: String
    let value: String

    var body: some View {
        SettingsRowShell(icon: icon, tint: tint, label: label) {
            Text(value)
                .font(.system(size: 12))
                .foregroundColor(AriaTheme.textDim)
                .lineLimit(1)
            Image(systemName: "chevron.right")
                .font(.system(size: 11, weight: .semibold))
                .foregroundColor(AriaTheme.textDim.opacity(0.7))
        }
    }
}

private struct SettingsToggleRow: View {
    let icon: String
    let tint: Color
    let label: String
    @Binding var isOn: Bool

    var body: some View {
        SettingsRowShell(icon: icon, tint: tint, label: label) {
            Toggle("", isOn: $isOn)
                .labelsHidden()
                .tint(AriaTheme.mint)
        }
    }
}

private struct SettingsRowShell<Trailing: View>: View {
    let icon: String
    let tint: Color
    let label: String
    @ViewBuilder let trailing: () -> Trailing

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 14, weight: .medium))
                .foregroundColor(tint)
                .frame(width: 30, height: 30)
                .background(
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .fill(tint.opacity(0.15))
                )

            Text(label)
                .font(.system(size: 14))
                .foregroundColor(AriaTheme.textPrimary.opacity(0.86))

            Spacer()
            trailing()
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 14)
        .overlay(
            Rectangle()
                .fill(AriaTheme.hairline.opacity(0.7))
                .frame(height: 1),
            alignment: .bottom
        )
    }
}

private struct PrimarySmallButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundColor(AriaTheme.bg)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 12)
            .background(Capsule().fill(AriaTheme.mint.opacity(configuration.isPressed ? 0.75 : 0.95)))
    }
}

private struct SecondarySmallButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundColor(AriaTheme.textSecondary)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 12)
            .background(Capsule().fill(AriaTheme.surface2.opacity(configuration.isPressed ? 0.7 : 1.0)))
            .overlay(Capsule().strokeBorder(AriaTheme.hairline, lineWidth: 1))
    }
}
