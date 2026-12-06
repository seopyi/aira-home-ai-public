import SwiftUI
import UniformTypeIdentifiers

struct SettingsView: View {
    var onAskSite: (() -> Void)? = nil
    /// 탭에 없는 화면(타임라인·인사이트·꾸준히·오늘 상태)을 연다. `AriaScreen` 번호를 넘긴다.
    var onOpenScreen: ((Int) -> Void)? = nil
    @ObservedObject private var settings = AppSettings.shared
    @State private var urlInput = ""
    @State private var userIdInput = ""
    @State private var displayNameInput = ""
    @State private var statusMessage = ""
    @State private var isTesting = false
    @State private var sleepBriefing = true
    @State private var hapticResponse = false
    @State private var showMemory = false
    @State private var showSites = false
    @State private var showSubscriptions = false
    @State private var showDeskNotes = false
    @State private var speechStyle = "formal"
    @State private var isLoadingProfile = false
    @State private var isSavingSpeechStyle = false
    @State private var accessClientId = ""
    @State private var accessSecret = ""
    @State private var showConnectionImport = false
    @State private var connectionVerified = false
    @State private var testTask: Task<Void, Never>?
    @State private var inviteCode = ""
    @State private var deviceName = DeviceTokenStore.defaultDeviceName()
    @State private var deviceCredential: DeviceCredential?
    @State private var isUpdatingDevice = false

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()

            VStack(spacing: 0) {
                AriaTopBar()
                AriaScreenTitle(title: "설정")

                ScrollView(showsIndicators: false) {
                    VStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 8) {
                            AriaSectionHeader(title: "집 / 외출")
                            HomeModeCard()
                            HomeGeofenceCard()
                        }

                        if let onOpenScreen {
                            VStack(alignment: .leading, spacing: 8) {
                                AriaSectionHeader(title: "더 보기")
                                SettingsGroup {
                                    moreRow("waveform.path.ecg", AriaTheme.purple, "타임라인", "more-timeline") { onOpenScreen(AriaScreen.timeline) }
                                    moreRow("chart.xyaxis.line", AriaTheme.mint, "인사이트", "more-insight") { onOpenScreen(AriaScreen.insight) }
                                    moreRow("leaf", AriaTheme.sage, "꾸준히", "more-goals") { onOpenScreen(AriaScreen.goals) }
                                    moreRow("heart.text.square", AriaTheme.gold, "오늘 상태", "more-status") { onOpenScreen(AriaScreen.status) }
                                    moreRow("creditcard", AriaTheme.textSecondary, "월정액", "open-monthly-subscriptions") { showSubscriptions = true }
                                    moreRow("note.text", AriaTheme.textSecondary, "바탕화면 메모", "open-desk-notes") { showDeskNotes = true }
                                }
                            }
                        }

                        ServerStatusCard(
                            isTesting: isTesting,
                            connected: connectionVerified,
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

                        VStack(alignment: .leading, spacing: 10) {
                            AriaSectionHeader(title: "서버 주소")
                            TextField("https://aria.hoseop.dev/", text: $urlInput)
                                .accessibilityIdentifier("server-url")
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
                                .accessibilityIdentifier("test-server-connection")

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

                        VStack(alignment: .leading, spacing: 10) {
                            AriaSectionHeader(title: "외부 연결")
                            Button("연결 파일 가져오기") { showConnectionImport = true }
                                .buttonStyle(PrimarySmallButtonStyle())
                                .accessibilityIdentifier("import-server-connection")
                            Text("집 안과 밖에서 같은 HTTPS 서버 주소를 사용해요. Cloudflare Access 연결 키를 한 번 저장하면 앱이 자동으로 연결해요.")
                                .font(AriaTheme.caption()).foregroundColor(AriaTheme.textDim)
                            TextField("Client ID", text: $accessClientId)
                                .textInputAutocapitalization(.never).autocorrectionDisabled()
                                .textFieldStyle(.roundedBorder)
                            SecureField("Client Secret", text: $accessSecret)
                                .textInputAutocapitalization(.never).autocorrectionDisabled()
                                .textFieldStyle(.roundedBorder)
                            HStack {
                                Button("연결 키 저장", action: saveAccess).buttonStyle(PrimarySmallButtonStyle())
                                    .disabled(accessClientId.isEmpty || accessSecret.isEmpty)
                                Button("연결 키 삭제", action: removeAccess).buttonStyle(SecondarySmallButtonStyle())
                            }
                        }
                        .padding(.top, 4)

                        VStack(alignment: .leading, spacing: 10) {
                            AriaSectionHeader(title: "기기 인증")
                            if let deviceCredential {
                                // 토큰 값은 화면에 보이지 않는다. 기기 이름과 사용자만 보여 준다.
                                Text("이 기기는 '\(deviceCredential.deviceName)'(사용자 \(deviceCredential.userId))로 등록돼 있어요.")
                                    .font(AriaTheme.caption()).foregroundColor(AriaTheme.textDim)
                                    .accessibilityIdentifier("device-auth-registered")
                                Button(action: unregisterDevice) {
                                    if isUpdatingDevice { ProgressView().scaleEffect(0.8) } else { Text("기기 해제") }
                                }
                                .buttonStyle(SecondarySmallButtonStyle())
                                .disabled(isUpdatingDevice)
                                .accessibilityIdentifier("device-auth-unregister")
                            } else {
                                Text("맥미니에서 받은 초대 코드를 넣으면 이 기기 전용 ARIA 토큰을 받아 안전하게 보관해요.")
                                    .font(AriaTheme.caption()).foregroundColor(AriaTheme.textDim)
                                TextField("초대 코드 (XXXX-XXXX-XXXX-XXXX)", text: $inviteCode)
                                    .textInputAutocapitalization(.characters).autocorrectionDisabled()
                                    .font(.system(size: 13, weight: .medium, design: .monospaced))
                                    .textFieldStyle(.roundedBorder)
                                    .accessibilityIdentifier("device-auth-invite-code")
                                TextField("기기 이름", text: $deviceName)
                                    .autocorrectionDisabled()
                                    .textFieldStyle(.roundedBorder)
                                    .accessibilityIdentifier("device-auth-device-name")
                                Button(action: registerDevice) {
                                    if isUpdatingDevice { ProgressView().tint(AriaTheme.bg).scaleEffect(0.8) } else { Text("기기 등록") }
                                }
                                .buttonStyle(PrimarySmallButtonStyle())
                                .disabled(isUpdatingDevice || inviteCode.trimmingCharacters(in: .whitespaces).isEmpty
                                          || deviceName.trimmingCharacters(in: .whitespaces).isEmpty)
                                .accessibilityIdentifier("device-auth-register")
                            }
                        }
                        .padding(.top, 4)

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
                            SettingsInfoRow(icon: "leaf", tint: AriaTheme.mint, label: "AI 비용 모드", value: "무료 로컬")
                            SettingsInfoRow(icon: "lock.shield", tint: AriaTheme.amber, label: "유료 AI", value: "사용 차단")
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
                            Button { showSites = true } label: {
                                SettingsRowShell(icon: "globe", tint: AriaTheme.mint, label: "내 사이트") {
                                    Image(systemName: "chevron.right")
                                        .font(.system(size: 11, weight: .semibold))
                                        .foregroundColor(AriaTheme.textDim.opacity(0.7))
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .accessibilityIdentifier("settings-open-sites")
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

                        Text("서버 주소는 https://aria.hoseop.dev/예요. 집 안과 밖에서 같은 주소와 연결 키를 사용해요.")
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
        .sheet(isPresented: $showSubscriptions) {
            MonthlySubscriptionsView(connectionScope: AppSettings.shared.connectionScope)
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showDeskNotes) {
            DeskNotesView()
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showSites) {
            SitesView(canAsk: onAskSite != nil, onClose: { showSites = false }) {
                showSites = false
                onAskSite?()
            }
        }
        .onAppear {
            urlInput = settings.serverUrl
            userIdInput = settings.userId
            displayNameInput = settings.displayName
            sleepBriefing = settings.sleepBriefingEnabled
            hapticResponse = settings.hapticResponseEnabled
            accessClientId = ServerAccessStore.load(for: settings.serverUrl)?.clientId ?? ""
            deviceCredential = DeviceTokenStore.shared.load(for: settings.serverUrl)
            loadProfile()
        }
        .onChange(of: settings.serverUrl) { _, address in
            deviceCredential = DeviceTokenStore.shared.load(for: address)
        }
        .onChange(of: sleepBriefing) { _, enabled in
            settings.updateSleepBriefingEnabled(enabled)
        }
        .onChange(of: hapticResponse) { _, enabled in
            settings.updateHapticResponseEnabled(enabled)
        }
        .onChange(of: urlInput) { _, _ in
            testTask?.cancel()
            isTesting = false
            connectionVerified = false
        }
        .onDisappear { testTask?.cancel() }
        .fileImporter(isPresented: $showConnectionImport, allowedContentTypes: [.json]) { result in
            importConnection(result)
        }
    }

    private func moreRow(_ icon: String, _ tint: Color, _ label: String, _ identifier: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            SettingsRowShell(icon: icon, tint: tint, label: label) {
                Image(systemName: "chevron.right")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundColor(AriaTheme.textDim.opacity(0.7))
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }

    private func testConnection() {
        let url = AppSettings.normalize(urlInput)
        if isPhysicalDevice && AppSettings.isLocalhost(url) {
            statusMessage = "실기기에서는 localhost 대신 Mac mini IP를 입력해야 해요."
            return
        }
        isTesting = true
        connectionVerified = false
        testTask = Task {
            defer { isTesting = false }
            do {
                let health = try await AriaAPI(baseUrl: url).health()
                try Task.checkCancellation()
                guard health.ok, health.service == "aria-server" else { throw AriaError.invalidResponse }
                connectionVerified = true
                statusMessage = "연결 성공: \(health.service ?? "aria-server") / ok=\(health.ok)"
            } catch {
                guard !Task.isCancelled else { return }
                statusMessage = "연결 실패: \(error.localizedDescription)"
            }
        }
    }

    private func save() {
        guard AppSettings.isValidServerURL(urlInput) else {
            statusMessage = "서버 주소를 확인해 주세요."
            return
        }
        settings.updateServerUrl(urlInput)
        accessClientId = ServerAccessStore.load(for: settings.serverUrl)?.clientId ?? ""
        accessSecret = ""
        statusMessage = "저장 완료: \(settings.serverUrl)"
        loadProfile()
    }

    private func saveAccess() {
        let url = AppSettings.normalize(urlInput)
        do {
            try ServerAccessStore.save(for: url,
                                       clientId: accessClientId.trimmingCharacters(in: .whitespacesAndNewlines),
                                       clientSecret: accessSecret.trimmingCharacters(in: .whitespacesAndNewlines))
            settings.updateServerUrl(url)
            connectionVerified = false
            accessSecret = ""
            statusMessage = "외부 연결 키를 안전하게 저장했어요. 연결 테스트로 확인해 주세요."
            loadProfile()
            testConnection()
        } catch { statusMessage = error.localizedDescription }
    }

    private func removeAccess() {
        do {
            try ServerAccessStore.remove(for: settings.serverUrl)
            accessClientId = ""
            accessSecret = ""
            connectionVerified = false
            statusMessage = "이 서버의 외부 연결 키를 삭제했어요."
        } catch { statusMessage = error.localizedDescription }
    }

    private func importConnection(_ result: Result<URL, Error>) {
        do {
            let file = try result.get()
            let scoped = file.startAccessingSecurityScopedResource()
            defer { if scoped { file.stopAccessingSecurityScopedResource() } }
            let data = try Data(contentsOf: file, options: .mappedIfSafe)
            guard data.count <= 64 * 1024 else { throw AriaError.serverError("연결 파일 크기가 너무 커요.") }
            let setup = try JSONDecoder().decode(ServerConnectionFile.self, from: data)
            let address = try setup.validatedAddress()
            try ServerAccessStore.save(for: address, clientId: setup.clientId, clientSecret: setup.clientSecret)
            settings.updateServerUrl(address)
            urlInput = address
            accessClientId = setup.clientId
            accessSecret = ""
            statusMessage = "연결 파일을 안전하게 가져왔어요."
            testConnection()
            loadProfile()
        } catch { statusMessage = "연결 파일 가져오기 실패: \(error.localizedDescription)" }
    }

    private func registerDevice() {
        isUpdatingDevice = true
        Task {
            defer { isUpdatingDevice = false }
            do {
                let credential = try await AriaAPI(baseUrl: settings.serverUrl)
                    .registerDevice(inviteCode: inviteCode, deviceName: deviceName)
                deviceCredential = credential
                inviteCode = ""
                statusMessage = "기기를 등록했어요: \(credential.deviceName)"
            } catch {
                // 400이면 서버가 보낸 문장이 그대로 나온다. 토큰은 오류에 담기지 않는다.
                statusMessage = "기기 등록 실패: \(error.localizedDescription)"
            }
        }
    }

    private func unregisterDevice() {
        isUpdatingDevice = true
        Task {
            defer { isUpdatingDevice = false }
            do {
                try await AriaAPI(baseUrl: settings.serverUrl).unregisterDevice()
                deviceCredential = nil
                deviceName = DeviceTokenStore.defaultDeviceName()
                statusMessage = "이 기기의 등록을 해제했어요."
            } catch {
                statusMessage = "기기 해제 실패: \(error.localizedDescription)"
            }
        }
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
                // Connection feedback remains visible if profile loading fails.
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
    let connected: Bool
    let statusMessage: String
    let serverUrl: String
    let onTest: () -> Void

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
