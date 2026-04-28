import SwiftUI

struct ConversationsView: View {
    @ObservedObject var vm: AriaViewModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text("대화")
                    .font(.title2.bold())
                    .padding(.bottom, 8)

                Text("집에서 나눈 요청과 응답을 한눈에 편하게 모아봤어요.")
                    .font(.subheadline)
                    .foregroundColor(.secondary)

                Spacer().frame(height: 28)

                if vm.receipts.isEmpty {
                    Text("아직 기록이 없어요.\n홈에서 메모를 남기거나, ARIA와 대화하면 여기에 쌓여요.")
                        .font(.body)
                        .foregroundColor(.secondary.opacity(0.7))
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: .infinity)
                        .padding(.top, 48)
                        .padding(.horizontal, 12)
                } else {
                    VStack(spacing: 14) {
                        ForEach(vm.receipts) { card in
                            ReceiptCardView(card: card)
                        }
                    }
                }

                Spacer().frame(height: 40)
            }
            .padding(.horizontal, 22)
            .padding(.vertical, 20)
        }
        .onAppear { vm.refreshTodayLine() }
    }
}

private struct ReceiptCardView: View {
    let card: ReceiptCard

    var body: some View {
        RoundedRectangle(cornerRadius: 20)
            .fill(Color(.secondarySystemBackground).opacity(0.65))
            .overlay(
                VStack(alignment: .leading, spacing: 8) {
                    Text(card.title)
                        .font(.caption.weight(.semibold))
                        .foregroundColor(.accentColor.opacity(0.85))

                    if !card.subtitle.isEmpty {
                        Text(card.subtitle)
                            .font(.body)
                            .foregroundColor(.primary.opacity(0.9))
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 18)
                .frame(maxWidth: .infinity, alignment: .leading)
            )
            .fixedSize(horizontal: false, vertical: true)
    }
}
