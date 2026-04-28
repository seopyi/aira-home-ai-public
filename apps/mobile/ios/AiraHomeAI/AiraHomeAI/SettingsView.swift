import SwiftUI

struct SettingsView: View {
    @ObservedObject private var settings = AppSettings.shared
    @State private var urlInput = ""
    @State private var statusMessage = ""
    @State private var isTesting = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text("설정")
                    .font(.title2.bold())

                Text("모바일 앱이 연결할 FastAPI 주소를 직접 바꿀 수 있어요. 저장하면 앱이 새 주소로 다시 연결됩니다.")
                    .font(.subheadline)
                    .foregroundColor(.secondary)
                    .padding(.top, 8)

                Text("서버 주소")
                    .font(.caption.weight(.semibold))
                    .foregroundColor(.secondary)
                    .padding(.top, 24)

                TextField("http://192.168.0.10:8000/", text: $urlInput)
                    .textFieldStyle(.roundedBorder)
                    .keyboardType(.URL)
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                    .padding(.top, 6)

                HStack(spacing: 12) {
                    Button(action: testConnection) {
                        if isTesting {
                            ProgressView().scaleEffect(0.8)
                        } else {
                            Text("연결 테스트")
                        }
                    }
                    .frame(maxWidth: .infinity)
                    .buttonStyle(.bordered)
                    .disabled(isTesting)

                    Button("저장", action: save)
                        .frame(maxWidth: .infinity)
                        .buttonStyle(.borderedProminent)
                }
                .padding(.top, 12)

                Button("기본값 복원") {
                    settings.resetToDefault()
                    urlInput = settings.serverUrl
                    statusMessage = "기본값으로 복원됐어요: \(settings.serverUrl)"
                }
                .buttonStyle(.plain)
                .foregroundColor(.secondary)
                .padding(.top, 8)

                if !statusMessage.isEmpty {
                    Text(statusMessage)
                        .font(.caption)
                        .foregroundColor(statusMessage.contains("실패") ? .red : .secondary)
                        .padding(.top, 12)
                }

                Divider().padding(.top, 28)

                Text("현재 서버: \(settings.serverUrl)")
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .padding(.top, 8)

                Text("같은 Wi-Fi에서는 Mac mini IP(예: http://192.168.0.10:8000/)를, 시뮬레이터에서는 http://localhost:8000/을 사용하세요.")
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .padding(.top, 16)
            }
            .padding(16)
        }
        .onAppear { urlInput = settings.serverUrl }
    }

    private func testConnection() {
        let url = AppSettings.normalize(urlInput)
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
    }
}
