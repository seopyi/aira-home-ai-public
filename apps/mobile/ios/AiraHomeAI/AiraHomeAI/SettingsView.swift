import SwiftUI

struct SettingsView: View {
    @ObservedObject private var settings = AppSettings.shared
    @State private var urlInput = ""
    @State private var userIdInput = ""
    @State private var displayNameInput = ""
    @State private var statusMessage = ""
    @State private var isTesting = false
    @State private var sleepBriefing = true
    @State private var hapticResponse = false
    @State private var showMemory = false
    @State private var speechStyle = "formal"
    @State private var isLoadingProfile = false
    @State private var isSavingSpeechStyle = false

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

                        if !statusMessage.isEmpty {
                            Text(statusMessage)
                                .font(.system(size: 11))
                                .foregroundColor(statusMessage.contains("실패") ? AriaTheme.rose : AriaTheme.textDim)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, 4)
                        }

                        if shouldWarnAboutLocalhost {
                            DeviceWarningCard()
                        }

                        SettingsGroup {
                            SettingsSpeechStyleRow(
                                selectedStyle: speechStyle,
                                isLoading: isLoadingProfile || isSavingSpeechStyle,
                                onSelect: updateSpeechStyle
                            )
                        }

                        SettingsGroup {
                            SettingsInfoRow(icon: "keyboard", tint: AriaTheme.mint, label: "모바일 입력", value: "텍스트 · 빠른 캡처")
                            SettingsInfoRow(icon: "desktopcomputer", tint: AriaTheme.purple, label: "음성 비서", value: "PC 클라이언트")
                        }

                        SettingsGroup {
                            SettingsToggleRow(icon: "moon", tint: Color(red: 0.39, green: 0.39, blue: 1.0), label: "취침 브리핑", isOn: $sleepBriefing)
                            SettingsToggleRow(icon: "iphone.radiowaves.left.and.right", tint: AriaTheme.textSecondary, label: "진동 응답", isOn: $hapticResponse)
                        }

                        SettingsGroup {
                            SettingsInfoRow(icon: "leaf", tint: AriaTheme.mint, label: "AI 비용 모드", value: "로컬 우선")
                            SettingsInfoRow(icon: "lock.shield", tint: AriaTheme.amber, label: "유료 AI", value: "명시적 요청만")
                            SettingsInfoRow(icon: "waveform", tint: AriaTheme.purple, label: "음성 처리", value: "로컬 STT · TTS")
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

                        VStack(alignment: .leading, spacing: 10) {
                            AriaSectionHeader(title: "표시 이름")
                            TextField("사용자", text: $displayNameInput)
                                .font(.system(size: 14, weight: .medium))
                                .foregroundColor(AriaTheme.textPrimary)
                                .padding(14)
                                .background(
                                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                                        .fill(AriaTheme.surface)
                                        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
                                )

                            Button("이름 저장") {
                                settings.updateDisplayName(displayNameInput)
                                displayNameInput = settings.displayName
                                statusMessage = "표시 이름 저장됨: \(settings.displayName)"
                            }
                            .buttonStyle(PrimarySmallButtonStyle())
                        }
                        .padding(.top, 4)

                        // 사용자 ID
                        VStack(alignment: .leading, spacing: 10) {
                            AriaSectionHeader(title: "사용자 ID")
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
                                settings.updateUserId(userIdInput)
                                statusMessage = "사용자 ID 저장됨: \(settings.userId)"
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
            sleepBriefing = settings.sleepBriefingEnabled
            hapticResponse = settings.hapticResponseEnabled
            loadProfile()
        }
        .onChange(of: sleepBriefing) { _, enabled in
            settings.updateSleepBriefingEnabled(enabled)
        }
        .onChange(of: hapticResponse) { _, enabled in
            settings.updateHapticResponseEnabled(enabled)
        }
    }

    private func testConnection() {
        let url = AppSettings.normalize(urlInput)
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
        settings.updateServerUrl(urlInput)
        statusMessage = "저장 완료: \(settings.serverUrl)"
        loadProfile()
    }

    private func loadProfile() {
        isLoadingProfile = true
        Task {
            defer { isLoadingProfile = false }
            do {
                let result = try await AriaAPI(baseUrl: settings.serverUrl).profile()
                if let profile = result["profile"] as? [String: Any],
                   let style = profile["speech_style"] as? String {
                    speechStyle = style == "casual" ? "casual" : "formal"
                }
            } catch {
                statusMessage = "말투 설정 불러오기 실패: \(error.localizedDescription)"
            }
        }
    }

    private func updateSpeechStyle(_ nextStyle: String) {
        guard nextStyle == "formal" || nextStyle == "casual" else { return }
        guard speechStyle != nextStyle else { return }

        let previous = speechStyle
        speechStyle = nextStyle
        isSavingSpeechStyle = true

        Task {
            defer { isSavingSpeechStyle = false }
            do {
                let result = try await AriaAPI(baseUrl: settings.serverUrl).updateProfile(
                    key: "speech_style",
                    value: nextStyle
                )
                if let profile = result["profile"] as? [String: Any],
                   let saved = profile["speech_style"] as? String {
                    speechStyle = saved == "casual" ? "casual" : "formal"
                }
                let label = speechStyle == "casual" ? "반말" : "존댓말"
                statusMessage = "말투 저장됨: \(label)"
            } catch {
                speechStyle = previous
                statusMessage = "말투 저장 실패: \(error.localizedDescription)"
            }
        }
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

private struct SettingsSpeechStyleRow: View {
    let selectedStyle: String
    let isLoading: Bool
    let onSelect: (String) -> Void

    var body: some View {
        SettingsRowShell(icon: "text.bubble", tint: AriaTheme.mint, label: "ARIA 말투") {
            HStack(spacing: 6) {
                SpeechStyleButton(
                    title: "존댓말",
                    isSelected: selectedStyle != "casual",
                    isLoading: isLoading,
                    action: { onSelect("formal") }
                )
                SpeechStyleButton(
                    title: "반말",
                    isSelected: selectedStyle == "casual",
                    isLoading: isLoading,
                    action: { onSelect("casual") }
                )
            }
            .frame(width: 132)
        }
    }
}

private struct SpeechStyleButton: View {
    let title: String
    let isSelected: Bool
    let isLoading: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 12, weight: .semibold))
                .foregroundColor(isSelected ? AriaTheme.bg : AriaTheme.textSecondary)
                .lineLimit(1)
                .minimumScaleFactor(0.82)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 8)
                .background(
                    Capsule()
                        .fill(isSelected ? AriaTheme.mint.opacity(0.95) : AriaTheme.surface2)
                )
                .overlay(
                    Capsule()
                        .strokeBorder(isSelected ? AriaTheme.mint.opacity(0.35) : AriaTheme.hairline, lineWidth: 1)
                )
        }
        .buttonStyle(.plain)
        .disabled(isLoading)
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
