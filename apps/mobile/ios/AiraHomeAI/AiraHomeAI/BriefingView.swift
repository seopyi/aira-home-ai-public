import SwiftUI
import Combine

struct BriefingView: View {
    @StateObject private var vm = BriefingViewModel()
    @ObservedObject private var settings = AppSettings.shared
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 0) {
                HStack {
                    Text("브리핑")
                        .font(AriaTheme.title())
                        .foregroundColor(AriaTheme.textPrimary)
                    Spacer()
                    Button(action: { dismiss() }) {
                        Image(systemName: "xmark.circle.fill")
                            .font(.system(size: 22))
                            .foregroundColor(AriaTheme.textDim)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("닫기")
                }
                    .padding(.horizontal, 22)
                    .padding(.top, 20)
                    .padding(.bottom, 4)

                Text("지금 상황에 맞는 브리핑을 받아보세요.")
                    .font(AriaTheme.caption())
                    .foregroundColor(AriaTheme.textSecondary)
                    .padding(.horizontal, 22)
                    .padding(.bottom, 20)

                // 브리핑 타입 선택
                HStack(spacing: 10) {
                    ForEach(visibleTypes) { type in
                        Button(action: { vm.select(type) }) {
                            Text(type.label)
                                .font(.system(size: 13, weight: vm.selected == type ? .semibold : .regular))
                                .foregroundColor(vm.selected == type ? .black : AriaTheme.textSecondary)
                                .padding(.horizontal, 14)
                                .padding(.vertical, 8)
                                .background(
                                    Capsule().fill(vm.selected == type ? AriaTheme.mint : AriaTheme.surface)
                                )
                        }
                        .buttonStyle(.plain)
                    }
                    Spacer()
                }
                .padding(.horizontal, 22)
                .padding(.bottom, 20)

                // 내용
                ScrollView(showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 0) {
                        switch vm.state {
                        case .idle:
                            EmptyState(icon: "text.alignleft",
                                       title: "브리핑 없음",
                                       subtitle: "위 버튼을 눌러 브리핑을 받아보세요.")
                                .padding(.top, 60)

                        case .loading:
                            HStack(spacing: 10) {
                                ProgressView().tint(AriaTheme.mint)
                                Text("브리핑 생성 중이에요...")
                                    .font(AriaTheme.body())
                                    .foregroundColor(AriaTheme.textSecondary)
                            }
                            .padding(.top, 40)
                            .frame(maxWidth: .infinity, alignment: .leading)

                        case .error(let msg):
                            Text(msg)
                                .font(AriaTheme.body())
                                .foregroundColor(AriaTheme.urgent.opacity(0.8))
                                .padding(.top, 24)

                        case .success(let text):
                            AriaCard {
                                Text(text)
                                    .font(AriaTheme.body())
                                    .foregroundColor(AriaTheme.textPrimary)
                                    .lineSpacing(6)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                        Spacer().frame(height: 100)
                    }
                    .padding(.horizontal, 22)
                }
            }
        }
        .onAppear { vm.select(.today) }
        .onChange(of: settings.sleepBriefingEnabled) { _, enabled in
            if !enabled && vm.selected == .sleep { vm.select(.today) }
        }
    }

    private var visibleTypes: [BriefingType] {
        settings.sleepBriefingEnabled ? BriefingType.allCases : [.today, .leave]
    }
}

// MARK: - Types

enum BriefingType: String, CaseIterable, Identifiable {
    case today = "today"
    case leave = "leave"
    case sleep = "sleep"

    var id: String { rawValue }
    var label: String {
        switch self {
        case .today: return "오늘 아침"
        case .leave: return "외출 전"
        case .sleep: return "취침 전"
        }
    }
}

// MARK: - ViewModel

@MainActor
class BriefingViewModel: ObservableObject {
    enum State { case idle, loading, success(String), error(String) }

    @Published var state: State = .idle
    @Published var selected: BriefingType = .today

    private var api: AriaAPI { AriaAPI(baseUrl: AppSettings.shared.serverUrl) }
    private var loadTask: Task<Void, Never>?

    func select(_ type: BriefingType) {
        selected = type
        load(type)
    }

    private func load(_ type: BriefingType) {
        loadTask?.cancel()
        state = .loading
        loadTask = Task {
            do {
                let result: [String: Any]
                switch type {
                case .today: result = try await api.briefingToday()
                case .leave: result = try await api.briefingLeave()
                case .sleep: result = try await api.briefingSleep()
                }
                try Task.checkCancellation()
                let text = result["briefing"] as? String
                    ?? result["text"] as? String
                    ?? result["summary"] as? String
                    ?? "브리핑 내용을 불러왔어요."
                state = .success(text)
            } catch is CancellationError {
                return
            } catch {
                state = .error(error.localizedDescription)
            }
        }
    }
}
