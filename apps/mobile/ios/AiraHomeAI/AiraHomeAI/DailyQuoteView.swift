import SwiftUI

struct DailyQuote: Decodable, Equatable, Identifiable {
    let id: String
    let text: String
    let author: String
    let work: String
    let reference: String
    let sourceURL: URL
    let originalText: String
    let translationNote: String

    enum CodingKeys: String, CodingKey {
        case id, text, author, work, reference
        case sourceURL = "source_url"
        case originalText = "original_text"
        case translationNote = "translation_note"
    }
}

struct DailyQuoteResponse: Decodable, Equatable {
    let date: String
    let status: String
    let quote: DailyQuote?

    static func koreaDate(at date: Date = Date()) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = TimeZone(identifier: "Asia/Seoul")
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: date)
    }
}

struct HomeDailyQuoteSection: View {
    let response: DailyQuoteResponse?
    let error: String?
    let rememberedCount: Int
    let statusLine: String
    let onRetry: () -> Void
    @State private var selectedQuote: DailyQuote?
    @ScaledMetric(relativeTo: .title2) private var quoteFontSize = 26

    var body: some View {
        VStack(spacing: 10) {
            Text("오늘의 문장")
                .font(AriaTheme.label())
                .tracking(1.5)
                .foregroundStyle(AriaTheme.gold)

            if let quote = response?.quote {
                Text(quote.text)
                    .font(.system(size: quoteFontSize, weight: .light, design: .serif))
                    .foregroundStyle(AriaTheme.textPrimary)
                    .lineSpacing(8)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("daily-quote-text")
                Button {
                    selectedQuote = quote
                } label: {
                    HStack(spacing: 5) {
                        Text("\(quote.author) · 『\(quote.work)』")
                        Image(systemName: "arrow.up.right")
                            .font(.system(size: 9, weight: .medium))
                    }
                    .font(.system(size: 12))
                    .foregroundStyle(AriaTheme.textSecondary)
                    .padding(.vertical, 8)
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("명언 출처 보기. \(quote.author), \(quote.work)")
                .accessibilityIdentifier("daily-quote-source")
            } else if response?.status == "exhausted" {
                Text("준비된 문장을 모두 읽었어요.")
                    .font(.system(size: 18, weight: .light))
                    .foregroundStyle(AriaTheme.textSecondary)
                    .accessibilityIdentifier("daily-quote-exhausted")
            } else if error != nil {
                Button("오늘의 문장 다시 불러오기", action: onRetry)
                    .font(.system(size: 14))
                    .foregroundStyle(AriaTheme.textSecondary)
                    .frame(minHeight: 44)
                    .accessibilityIdentifier("daily-quote-retry")
            } else {
                ProgressView("오늘의 문장을 불러오는 중")
                    .font(.system(size: 12))
                    .tint(AriaTheme.gold)
                    .foregroundStyle(AriaTheme.textSecondary)
                    .frame(minHeight: 60)
            }

            Text(summary)
                .font(.system(size: 13))
                .foregroundStyle(AriaTheme.textSecondary)
                .lineSpacing(5)
                .padding(.top, 4)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .sheet(item: $selectedQuote) { quote in
            DailyQuoteSourceSheet(quote: quote)
        }
        .onChange(of: response?.quote?.id) { _, _ in selectedQuote = nil }
    }

    private var summary: String {
        if rememberedCount > 0 { return "오늘 챙길 건 \(rememberedCount)개로 정리했어." }
        return statusLine.isEmpty ? "오늘 챙길 일이 생기면 여기에 모아둘게." : statusLine
    }
}

private struct DailyQuoteSourceSheet: View {
    let quote: DailyQuote
    @Environment(\.dismiss) private var dismiss
    @ScaledMetric(relativeTo: .title2) private var quoteFontSize = 24

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    Text(quote.text)
                        .font(.system(size: quoteFontSize, weight: .light, design: .serif))
                        .lineSpacing(8)
                    VStack(alignment: .leading, spacing: 8) {
                        Text(quote.author).font(.headline)
                        Text("『\(quote.work)』 · \(quote.reference)")
                            .font(.subheadline)
                    }
                    Divider()
                    VStack(alignment: .leading, spacing: 10) {
                        Text("대조한 영역문").font(.caption.weight(.semibold))
                            .foregroundStyle(AriaTheme.gold)
                        Text(quote.originalText).font(.body).lineSpacing(5)
                        Text(quote.translationNote)
                            .font(.footnote)
                            .foregroundStyle(AriaTheme.textSecondary)
                    }
                    if quote.sourceURL.scheme == "https" {
                        Link(destination: quote.sourceURL) {
                            Label("작품 원문 확인", systemImage: "arrow.up.right.square")
                                .frame(minHeight: 44)
                        }
                        .foregroundStyle(AriaTheme.mint)
                    }
                }
                .textSelection(.enabled)
                .padding(24)
            }
            .background(AriaTheme.bg)
            .foregroundStyle(AriaTheme.textPrimary)
            .navigationTitle("문장의 출처")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("닫기") { dismiss() } } }
        }
        .preferredColorScheme(.dark)
    }
}
