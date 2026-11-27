import SwiftUI
import Combine

struct ConnectedSitesResponse: Decodable {
    let sites: [ConnectedSite]
}

struct ConnectedSite: Decodable, Identifiable {
    let id: String
    let name: String
    let status: String
    let message: String
    let checkedAt: String
    let sourceUpdatedAt: String?
    let counts: SiteCounts?
    let sources: [SiteSource]
    let events: [SiteEvent]
    let signals: [SiteSignal]

    enum CodingKeys: String, CodingKey {
        case id, name, status, message, counts, sources, events, signals
        case checkedAt = "checked_at", sourceUpdatedAt = "source_updated_at"
    }

    var statusLabel: String {
        switch status {
        case "connected": return "연결됨"
        case "partial": return "일부 확인 필요"
        case "offline": return "수집기 오프라인"
        case "disabled": return "연동 꺼짐"
        default: return "연결 확인 필요"
        }
    }

    var statusColor: Color {
        status == "connected" ? AriaTheme.mint : status == "partial" ? AriaTheme.gold : AriaTheme.rose
    }
}

struct SiteCounts: Decodable {
    let sourcesTotal: Int
    let sourcesHealthy: Int
    let eventsTotal: Int
    let upcomingEvents: Int
    let signalsTotal: Int
    enum CodingKeys: String, CodingKey {
        case sourcesTotal = "sources_total", sourcesHealthy = "sources_healthy"
        case eventsTotal = "events_total", upcomingEvents = "upcoming_events", signalsTotal = "signals_total"
    }
}

struct SiteSource: Decodable, Identifiable {
    let id: String
    let name: String
    let state: String
    let lastChecked: String?
    let itemCount: Int?
    enum CodingKeys: String, CodingKey {
        case id, name, state
        case lastChecked = "last_checked", itemCount = "item_count"
    }
}

struct SiteEvent: Decodable, Identifiable {
    let id: String
    let name: String
    let source: String
    let category: String
    let dateLabel: String
    let place: String
    let price: String
    let uncertainty: String
    let officialUrl: String?
    enum CodingKeys: String, CodingKey {
        case id, name, source, category, place, price, uncertainty
        case dateLabel = "date_label", officialUrl = "official_url"
    }
    var officialURL: URL? {
        guard let value = officialUrl, let url = URL(string: value),
              ["http", "https"].contains(url.scheme?.lowercased() ?? ""),
              url.host != nil, url.user == nil, url.password == nil else { return nil }
        return url
    }
}

struct SiteSignal: Decodable, Identifiable {
    let id: String
    let title: String
    let summary: String
    let updatedAt: String
    enum CodingKeys: String, CodingKey { case id, title, summary; case updatedAt = "updated_at" }
}

@MainActor
final class SitesViewModel: ObservableObject {
    @Published private(set) var response: ConnectedSitesResponse?
    @Published private(set) var isLoading = false
    @Published private(set) var error: String?
    private let api: AriaAPI

    init(api: AriaAPI? = nil) {
        self.api = api ?? AriaAPI(baseUrl: AppSettings.shared.serverUrl)
    }

    func refresh() async {
        guard !isLoading else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            let value = try await api.connectedSites()
            guard isCurrentConnection, !Task.isCancelled else { return }
            response = value
            error = nil
        } catch {
            guard isCurrentConnection, !Task.isCancelled else { return }
            self.error = response == nil ? error.localizedDescription : "갱신하지 못했어요. 화면은 마지막 조회 결과예요."
        }
    }

    private var isCurrentConnection: Bool {
        api.baseUrl == AppSettings.shared.serverUrl && api.userId == AppSettings.shared.userId
    }
}

struct SitesView: View {
    var isActive = true
    var canAsk = true
    var onClose: (() -> Void)? = nil
    let onAsk: () -> Void
    @StateObject private var model = SitesViewModel()
    @Environment(\.scenePhase) private var scenePhase
    private let timer = Timer.publish(every: 30, on: .main, in: .common).autoconnect()

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    Text("내 사이트").font(AriaTheme.editorial(32)).foregroundStyle(AriaTheme.textPrimary)
                    Text("내가 만든 서비스의 소식을 한곳에서 확인해요.")
                        .font(AriaTheme.body()).foregroundStyle(AriaTheme.textSecondary)
                    if let error = model.error { SiteRefreshError(message: error) { Task { await model.refresh() } } }
                    if let response = model.response {
                        if response.sites.isEmpty {
                            Text("아직 연결된 사이트가 없어요.").foregroundStyle(AriaTheme.textSecondary)
                        }
                        ForEach(response.sites) { site in
                            NavigationLink {
                                SiteDetailView(siteID: site.id, model: model, canAsk: canAsk, onAsk: onAsk)
                            } label: { SiteSummaryCard(site: site, showsChevron: true) }
                            .buttonStyle(.plain)
                            .accessibilityIdentifier("open-site-\(site.id)")
                        }
                    } else if model.isLoading {
                        ProgressView("사이트를 확인하고 있어요.").tint(AriaTheme.mint).frame(maxWidth: .infinity).padding(.top, 30)
                    }
                }
                .padding(AriaTheme.pageInset).padding(.bottom, 12)
            }
            .background(AriaTheme.bg)
            .navigationTitle("")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarRole(.editor)
            .toolbarBackground(AriaTheme.bg, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    if let onClose { Button("닫기", action: onClose) } else { AriaWordmark() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { Task { await model.refresh() } } label: { Image(systemName: "arrow.clockwise") }
                        .disabled(model.isLoading).accessibilityLabel("사이트 새로고침")
                        .accessibilityIdentifier("refresh-sites")
                }
            }
            .refreshable { await model.refresh() }
        }
        .tint(AriaTheme.mint)
        .task { if isActive { await model.refresh() } }
        .onChange(of: isActive) { _, active in if active { Task { await model.refresh() } } }
        .onChange(of: scenePhase) { _, phase in if phase == .active && isActive { Task { await model.refresh() } } }
        .onReceive(timer) { _ in if scenePhase == .active && isActive { Task { await model.refresh() } } }
    }
}

private struct SiteSummaryCard: View {
    let site: ConnectedSite
    var showsChevron = false
    var showsTitle = true

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if showsTitle {
                HStack {
                    Image(systemName: "globe").font(.system(size: 21, weight: .light)).foregroundStyle(AriaTheme.textSecondary)
                    Text(site.name).font(AriaTheme.editorial(24)).foregroundStyle(AriaTheme.textPrimary)
                    Spacer()
                    if showsChevron { Image(systemName: "chevron.right").font(.caption).foregroundStyle(AriaTheme.textDim) }
                }
            }
            HStack(spacing: 6) {
                Circle().fill(site.statusColor).frame(width: 6, height: 6)
                Text(site.statusLabel).font(AriaTheme.caption()).foregroundStyle(site.statusColor)
            }
            Text(site.message).font(AriaTheme.body()).foregroundStyle(AriaTheme.textSecondary)
            HStack(spacing: 12) {
                metric("관심 행사", value: site.counts.map { "\($0.upcomingEvents)" } ?? "—")
                Rectangle().fill(AriaTheme.hairline).frame(width: 1, height: 48)
                metric("관련 소식", value: site.counts.map { "\($0.signalsTotal)" } ?? "—")
            }
            Text("아리아 조회 · \(siteTime(site.checkedAt))")
                .font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim)
        }
        .padding(20).ariaSurface()
    }

    private func metric(_ title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(value).font(AriaTheme.editorial(36)).foregroundStyle(AriaTheme.textPrimary)
            Text(title).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct SiteDetailView: View {
    let siteID: String
    @ObservedObject var model: SitesViewModel
    let canAsk: Bool
    let onAsk: () -> Void
    @State private var showsAllSignals = false
    private var site: ConnectedSite? { model.response?.sites.first { $0.id == siteID } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if let error = model.error { SiteRefreshError(message: error) { Task { await model.refresh() } } }
                if let site {
                    AriaWordmark()
                    Text(site.name).font(AriaTheme.editorial(32))
                    SiteSummaryCard(site: site, showsTitle: false)
                    if site.id == "my-website" {
                        Button(action: onAsk) { Label("현황 물어보기", systemImage: "bubble.left.and.text.bubble.right") }
                            .font(.system(size: 14, weight: .semibold)).foregroundStyle(AriaTheme.mint)
                            .frame(maxWidth: .infinity).padding(14)
                            .background(RoundedRectangle(cornerRadius: 13).strokeBorder(AriaTheme.mint.opacity(0.4)))
                            .disabled(!canAsk)
                            .accessibilityIdentifier("ask-about-site")
                    }
                    if let updated = site.sourceUpdatedAt {
                        Text("사이트 집계 기준 · \(siteTime(updated))").font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                    }
                    if site.counts != nil {
                        VStack(alignment: .leading, spacing: 12) {
                            AriaSectionHeading(title: "관심 행사", detail: "앞으로 30일")
                            Text("개발·AI·금융·주거 지원 주제로 추렸어요. 참석 조건은 공식 안내에서 확인해 주세요.")
                                .font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                            if site.events.isEmpty {
                                Text("관심 주제에 맞는 예정 행사가 없어요.").font(AriaTheme.body()).foregroundStyle(AriaTheme.textSecondary)
                            }
                            ForEach(site.events) { event in
                                SiteEventRow(event: event)
                            }
                        }
                        if !site.signals.isEmpty {
                            VStack(alignment: .leading, spacing: 12) {
                                AriaSectionHeading(title: "관심 주제 소식")
                                VStack(spacing: 0) {
                                    ForEach(site.signals.prefix(showsAllSignals ? site.signals.count : 3)) { signal in
                                        if signal.id != site.signals.first?.id {
                                            Rectangle().fill(AriaTheme.hairline).frame(height: 1).padding(.horizontal, 16)
                                        }
                                        SiteSignalRow(signal: signal)
                                    }
                                    if site.signals.count > 3 {
                                        Rectangle().fill(AriaTheme.hairline).frame(height: 1).padding(.horizontal, 16)
                                        Button {
                                            showsAllSignals.toggle()
                                        } label: {
                                            Text(showsAllSignals ? "접기" : "소식 \(site.signals.count - 3)개 더 보기")
                                                .font(AriaTheme.body())
                                                .frame(maxWidth: .infinity, minHeight: 48)
                                                .contentShape(Rectangle())
                                        }
                                        .buttonStyle(.plain).foregroundStyle(AriaTheme.mint)
                                        .accessibilityIdentifier("toggle-site-signals")
                                    }
                                }
                                .ariaSurface(radius: 14)
                            }
                        }
                    }
                    if !site.sources.isEmpty {
                        DisclosureGroup {
                            VStack(alignment: .leading, spacing: 12) {
                                ForEach(site.sources) { source in
                                    HStack(alignment: .top, spacing: 12) {
                                        VStack(alignment: .leading, spacing: 4) {
                                            Text(source.name).font(.system(size: 13)).foregroundStyle(AriaTheme.textSecondary)
                                            if let checked = source.lastChecked {
                                                Text(checked).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim)
                                            }
                                        }
                                        Spacer(minLength: 8)
                                        Text(source.state).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                                    }
                                }
                            }
                            .padding(.top, 12)
                        } label: {
                            HStack {
                                Text("수집 상태")
                                Spacer(minLength: 8)
                                if let counts = site.counts {
                                    Text("\(counts.sourcesHealthy) / \(counts.sourcesTotal) 정상")
                                }
                            }
                            .font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim)
                            .frame(minHeight: 44)
                        }
                        .tint(AriaTheme.textDim)
                        .accessibilityIdentifier("site-collection-status")
                    }
                }
            }
            .foregroundStyle(AriaTheme.textPrimary).padding(AriaTheme.pageInset).padding(.bottom, 12)
        }
        .background(AriaTheme.bg).navigationTitle(site?.name ?? "사이트")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button { Task { await model.refresh() } } label: { Image(systemName: "arrow.clockwise") }
                    .disabled(model.isLoading).accessibilityLabel("사이트 새로고침")
                    .accessibilityIdentifier("refresh-site-detail")
            }
        }
        .refreshable { await model.refresh() }
    }
}

private struct SiteSignalRow: View {
    let signal: SiteSignal
    @State private var isExpanded = false

    var body: some View {
        Group {
            if signal.summary.isEmpty {
                headline
            } else {
                DisclosureGroup(isExpanded: $isExpanded) {
                    Text(signal.summary)
                        .font(AriaTheme.body()).foregroundStyle(AriaTheme.textSecondary)
                        .lineSpacing(4).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.top, 8)
                } label: {
                    headline
                }
                .tint(AriaTheme.textDim)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(16)
        .accessibilityIdentifier("site-signal-\(signal.id)")
    }

    private var headline: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(signal.title)
                .font(.system(size: 15, weight: .medium)).foregroundStyle(AriaTheme.textPrimary)
                .lineLimit(isExpanded || signal.summary.isEmpty ? nil : 2)
                .fixedSize(horizontal: false, vertical: true)
            if !signal.updatedAt.isEmpty {
                Text(signal.updatedAt).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim)
            }
        }
        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
        .contentShape(Rectangle())
    }
}

private struct SiteEventRow: View {
    let event: SiteEvent

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(event.dateLabel).font(AriaTheme.mono(12)).foregroundStyle(AriaTheme.gold)
            Text(event.name).font(.system(size: 16, weight: .medium)).fixedSize(horizontal: false, vertical: true)
            Text("\(event.place) · \(event.price)").font(.system(size: 12)).foregroundStyle(AriaTheme.textSecondary)
            if !event.source.isEmpty { Text(event.source).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim) }
            if !event.uncertainty.isEmpty { Text(event.uncertainty).font(AriaTheme.caption()).foregroundStyle(AriaTheme.gold) }
            if let url = event.officialURL {
                Link(destination: url) {
                    Label("공식 안내 보기", systemImage: "arrow.up.right")
                        .font(.system(size: 12, weight: .medium)).frame(minHeight: 44)
                }.foregroundStyle(AriaTheme.mint)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16).ariaSurface(radius: 14)
    }
}

private struct SiteRefreshError: View {
    let message: String
    let retry: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(message).font(AriaTheme.body()).foregroundStyle(AriaTheme.rose)
            Button("다시 확인", action: retry).font(AriaTheme.body())
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(16)
        .ariaSurface(radius: 14)
    }
}

private func siteTime(_ value: String) -> String {
    let parser = ISO8601DateFormatter()
    var date = parser.date(from: value)
    if date == nil { parser.formatOptions.insert(.withFractionalSeconds); date = parser.date(from: value) }
    guard let date else { return "시각 미확인" }
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "ko_KR")
    formatter.timeZone = TimeZone(identifier: "Asia/Seoul")
    formatter.dateFormat = "M월 d일 HH:mm"
    return formatter.string(from: date)
}
