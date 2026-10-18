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
    let onAsk: () -> Void
    @StateObject private var model = SitesViewModel()
    @Environment(\.scenePhase) private var scenePhase
    private let timer = Timer.publish(every: 30, on: .main, in: .common).autoconnect()

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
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
                .padding(20).padding(.bottom, 100)
            }
            .background(AriaTheme.bg)
            .navigationTitle("내 사이트")
            .toolbarBackground(AriaTheme.bg, for: .navigationBar)
            .toolbar {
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

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Image(systemName: "globe").font(.title2).foregroundStyle(AriaTheme.mint)
                Text(site.name).font(AriaTheme.heading()).foregroundStyle(AriaTheme.textPrimary)
                Spacer()
                if showsChevron { Image(systemName: "chevron.right").font(.caption).foregroundStyle(AriaTheme.textDim) }
            }
            HStack(spacing: 6) {
                Circle().fill(site.statusColor).frame(width: 6, height: 6)
                Text(site.statusLabel).font(AriaTheme.caption()).foregroundStyle(site.statusColor)
            }
            Text(site.message).font(AriaTheme.body()).foregroundStyle(AriaTheme.textSecondary)
            HStack(spacing: 12) {
                metric("정상 출처", value: site.counts.map { "\($0.sourcesHealthy)/\($0.sourcesTotal)" } ?? "—")
                metric("예정 행사", value: site.counts.map { "\($0.upcomingEvents)" } ?? "—")
                metric("수집 소식", value: site.counts.map { "\($0.signalsTotal)" } ?? "—")
            }
            Text("아리아 조회 · \(siteTime(site.checkedAt))")
                .font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim)
        }
        .padding(18)
        .background(RoundedRectangle(cornerRadius: 18).fill(AriaTheme.surface))
        .overlay(RoundedRectangle(cornerRadius: 18).strokeBorder(AriaTheme.hairline))
    }

    private func metric(_ title: String, value: String) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(value).font(.system(size: 22, weight: .semibold, design: .rounded)).foregroundStyle(AriaTheme.textPrimary)
            Text(title).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct SiteDetailView: View {
    let siteID: String
    @ObservedObject var model: SitesViewModel
    let canAsk: Bool
    let onAsk: () -> Void
    private var site: ConnectedSite? { model.response?.sites.first { $0.id == siteID } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if let error = model.error { SiteRefreshError(message: error) { Task { await model.refresh() } } }
                if let site {
                    SiteSummaryCard(site: site)
                    if site.id == "my-website" {
                        Button(action: onAsk) { Label("아리아에게 현황 물어보기", systemImage: "bubble.left.and.text.bubble.right") }
                            .font(.system(size: 14, weight: .semibold)).foregroundStyle(AriaTheme.mint)
                            .frame(maxWidth: .infinity).padding(14)
                            .background(RoundedRectangle(cornerRadius: 12).fill(AriaTheme.mintDim))
                            .disabled(!canAsk)
                            .accessibilityIdentifier("ask-about-site")
                    }
                    if let updated = site.sourceUpdatedAt {
                        Text("사이트 집계 기준 · \(siteTime(updated))").font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                    }
                    if !site.sources.isEmpty {
                        DisclosureGroup("수집 출처 \(site.counts?.sourcesTotal ?? site.sources.count)개") {
                            VStack(spacing: 14) {
                                ForEach(site.sources) { source in
                                    HStack(alignment: .top) {
                                        VStack(alignment: .leading, spacing: 4) {
                                            Text(source.name).foregroundStyle(AriaTheme.textPrimary)
                                            if let checked = source.lastChecked {
                                                Text("확인 \(checked)").font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim)
                                            }
                                        }
                                        Spacer()
                                        VStack(alignment: .trailing, spacing: 4) {
                                            Text(source.state).foregroundStyle(source.state == "정상" ? AriaTheme.mint : AriaTheme.gold)
                                            if let count = source.itemCount { Text("\(count)건").font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim) }
                                        }
                                    }.font(.system(size: 12))
                                }
                            }.padding(.top, 14)
                        }
                        .font(AriaTheme.heading()).accessibilityIdentifier("site-sources")
                    }
                    if site.counts != nil {
                        VStack(alignment: .leading, spacing: 12) {
                            Text("앞으로 30일의 행사").font(AriaTheme.heading())
                            Text("개인 일정에 자동으로 등록되지는 않아요. 참석 조건은 공식 안내에서 확인해 주세요.")
                                .font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                            if site.events.isEmpty {
                                Text("확인된 예정 행사가 없어요.").font(AriaTheme.body()).foregroundStyle(AriaTheme.textSecondary)
                            }
                            ForEach(site.events) { event in
                                VStack(alignment: .leading, spacing: 8) {
                                    Text(event.name).font(.system(size: 15, weight: .semibold))
                                    Text(event.dateLabel).font(AriaTheme.body()).foregroundStyle(AriaTheme.mint)
                                    Text("\(event.place) · \(event.price)").font(AriaTheme.caption()).foregroundStyle(AriaTheme.textSecondary)
                                    if !event.source.isEmpty { Text(event.source).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim) }
                                    if !event.uncertainty.isEmpty { Text(event.uncertainty).font(AriaTheme.caption()).foregroundStyle(AriaTheme.gold) }
                                    if let url = event.officialURL { Link("공식 안내 보기", destination: url).font(.system(size: 12, weight: .semibold)).foregroundStyle(AriaTheme.mint) }
                                }
                                .frame(maxWidth: .infinity, alignment: .leading).padding(16)
                                .background(RoundedRectangle(cornerRadius: 14).fill(AriaTheme.surface))
                            }
                        }
                        if !site.signals.isEmpty {
                            VStack(alignment: .leading, spacing: 14) {
                                Text("최근 수집 소식").font(AriaTheme.heading())
                                ForEach(site.signals) { signal in
                                    VStack(alignment: .leading, spacing: 6) {
                                        Text(signal.title).font(.system(size: 14, weight: .semibold))
                                        if !signal.summary.isEmpty { Text(signal.summary).font(AriaTheme.body()).foregroundStyle(AriaTheme.textSecondary) }
                                        if !signal.updatedAt.isEmpty { Text(signal.updatedAt).font(AriaTheme.caption()).foregroundStyle(AriaTheme.textDim) }
                                    }
                                    .frame(maxWidth: .infinity, alignment: .leading).padding(16)
                                    .background(RoundedRectangle(cornerRadius: 14).fill(AriaTheme.surface))
                                }
                            }
                        }
                    }
                }
            }
            .foregroundStyle(AriaTheme.textPrimary).padding(20).padding(.bottom, 100)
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

private struct SiteRefreshError: View {
    let message: String
    let retry: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(message).font(AriaTheme.body()).foregroundStyle(AriaTheme.rose)
            Button("다시 확인", action: retry).font(AriaTheme.body())
        }
        .frame(maxWidth: .infinity, alignment: .leading).padding(16)
        .background(RoundedRectangle(cornerRadius: 14).fill(AriaTheme.surface))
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
