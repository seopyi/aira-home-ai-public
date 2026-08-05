import SwiftUI

struct CaptureItem: Identifiable, Codable {
    let id: UUID
    let text: String
    let createdAt: Date

    init(id: UUID = UUID(), text: String, createdAt: Date) {
        self.id = id
        self.text = text
        self.createdAt = createdAt
    }

    var timeAgo: String {
        let diff = Date().timeIntervalSince(createdAt)
        if diff < 60    { return "방금" }
        if diff < 3600  { return "\(Int(diff/60))분 전" }
        if diff < 86400 { return "\(Int(diff/3600))시간 전" }
        return "\(Int(diff/86400))일 전"
    }
}

struct CaptureView: View {
    @ObservedObject var vm: AriaViewModel
    @FocusState private var focused: Bool
    @State private var inputText = ""

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()

            VStack(alignment: .leading, spacing: 0) {
                // Header
                VStack(alignment: .leading, spacing: 6) {
                    Text("지금 적기")
                        .font(AriaTheme.title())
                        .foregroundColor(AriaTheme.textPrimary)
                    Text("뭐든 던져주세요. ARIA가 알아서 정리해요.")
                        .font(AriaTheme.caption())
                        .foregroundColor(AriaTheme.textSecondary)
                }
                .padding(.horizontal, 22)
                .padding(.top, 20)
                .padding(.bottom, 24)

                // Input area
                VStack(alignment: .leading, spacing: 12) {
                    ZStack(alignment: .topLeading) {
                        if inputText.isEmpty {
                            Text("예: 내일 치과 예약, 약 사기, 목요일 점심 약속...")
                                .font(AriaTheme.body())
                                .foregroundColor(AriaTheme.textDim)
                                .padding(.top, 18)
                                .padding(.leading, 18)
                                .allowsHitTesting(false)
                        }

                        TextEditor(text: $inputText)
                            .font(AriaTheme.body())
                            .foregroundColor(AriaTheme.textPrimary)
                            .scrollContentBackground(.hidden)
                            .background(Color.clear)
                            .padding(14)
                            .frame(minHeight: 120, maxHeight: 200)
                            .focused($focused)
                    }
                    .background(
                        RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .fill(AriaTheme.surface)
                            .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
                    )

                    // Send button
                    Button(action: send) {
                        HStack(spacing: 8) {
                            if vm.isSending {
                                ProgressView().tint(.black).scaleEffect(0.8)
                            } else {
                                Image(systemName: "arrow.up")
                                    .font(.system(size: 15, weight: .bold))
                            }
                            Text(vm.isSending ? "처리 중..." : "ARIA에게 보내기")
                                .font(.system(size: 15, weight: .semibold))
                        }
                        .foregroundColor(.black)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 14)
                        .background(
                            Capsule().fill(inputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                ? AriaTheme.mint.opacity(0.4)
                                : AriaTheme.mint)
                        )
                    }
                    .buttonStyle(.plain)
                    .disabled(inputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || vm.isSending)
                }
                .padding(.horizontal, 22)

                // Pending list
                if !vm.pendingCaptures.isEmpty {
                    VStack(alignment: .leading, spacing: 14) {
                        AriaSectionHeader(title: "처리 대기")
                            .padding(.horizontal, 22)

                        ScrollView(showsIndicators: false) {
                            VStack(spacing: 8) {
                                ForEach(vm.pendingCaptures) { item in
                                    PendingRow(item: item, onDismiss: {
                                        vm.removeCapture(item)
                                    })
                                    .padding(.horizontal, 22)
                                }
                            }
                        }
                    }
                    .padding(.top, 32)
                } else if !vm.receipts.isEmpty {
                    VStack(alignment: .leading, spacing: 14) {
                        AriaSectionHeader(title: "최근 처리됨")
                            .padding(.horizontal, 22)

                        VStack(spacing: 8) {
                            ForEach(vm.receipts.prefix(5)) { card in
                                HStack(spacing: 12) {
                                    Image(systemName: "checkmark.circle.fill")
                                        .font(.system(size: 14))
                                        .foregroundColor(AriaTheme.mint)

                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(card.title)
                                            .font(AriaTheme.caption())
                                            .foregroundColor(AriaTheme.textDim)
                                        Text(card.subtitle)
                                            .font(AriaTheme.body())
                                            .foregroundColor(AriaTheme.textSecondary)
                                            .lineLimit(2)
                                    }
                                    Spacer()
                                }
                                .padding(.horizontal, 16)
                                .padding(.vertical, 12)
                                .background(
                                    RoundedRectangle(cornerRadius: 14, style: .continuous)
                                        .fill(AriaTheme.surface)
                                        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
                                )
                                .padding(.horizontal, 22)
                            }
                        }
                    }
                    .padding(.top, 32)
                }

                Spacer()
            }
        }
        .onAppear { focused = true }
    }

    private func send() {
        let text = inputText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let item = vm.addPendingCapture(text)
        vm.sendCapture(item)
        inputText = ""
        focused = false
    }
}

// MARK: - Pending row

private struct PendingRow: View {
    let item: CaptureItem
    let onDismiss: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            RoundedRectangle(cornerRadius: 3)
                .fill(AriaTheme.warn)
                .frame(width: 3)
                .padding(.vertical, 4)

            VStack(alignment: .leading, spacing: 3) {
                Text(item.text)
                    .font(AriaTheme.body())
                    .foregroundColor(AriaTheme.textPrimary)
                    .lineLimit(2)
                Text(item.timeAgo)
                    .font(AriaTheme.caption())
                    .foregroundColor(AriaTheme.textDim)
            }

            Spacer()

            Button(action: onDismiss) {
                Image(systemName: "xmark")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundColor(AriaTheme.textDim)
                    .padding(8)
                    .background(Circle().fill(AriaTheme.surface))
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(AriaTheme.surface)
        )
    }
}
