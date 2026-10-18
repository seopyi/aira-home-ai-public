import SwiftUI
import Combine

struct DayView: View {
    var isActive = true
    @StateObject private var vm = DayViewModel()
    @State private var scrollProxy: ScrollViewProxy? = nil
    @Environment(\.scenePhase) private var scenePhase
    private let refreshTimer = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    private var stops: [LineStop] {
        switch vm.dayState {
        case .success(let events, let summary):
            return DayDataTools.stops(events: events, summary: summary, selectedDate: vm.selectedDate)
        case .loading, .idle, .error:
            return []
        }
    }

    private var nowY: CGFloat { DayDataTools.nowY(for: vm.selectedDate) }
    private var isToday: Bool { ScheduleClock.calendar.isDateInToday(vm.selectedDate) }

    var body: some View {
        ZStack(alignment: .top) {
            AriaTheme.bg.ignoresSafeArea()

            ScrollView(showsIndicators: false) {
                ScrollViewReader { proxy in
                    VStack(spacing: 18) {
                        if case .loading = vm.dayState {
                            LoadingRow()
                                .padding(.horizontal, 28)
                        } else if case .error(let message) = vm.dayState {
                            ErrorRow(message: message)
                                .padding(.horizontal, 28)
                        }

                        ZStack(alignment: .topLeading) {
                            DayCanvas(stops: stops, nowY: nowY)
                            ForEach(stops) { stop in
                                LineStopView(stop: stop)
                            }
                            if stops.isEmpty, case .success = vm.dayState {
                                EmptyState(
                                    icon: "waveform.path.ecg",
                                    title: "기록된 흐름이 없어요",
                                    subtitle: "이 날짜에 저장된 일정, 알림, 할 일이 없어요."
                                )
                                .padding(.horizontal, 28)
                                .padding(.top, 180)
                            }

                            // 현재 시각 스크롤 앵커 — offset이 아닌 padding으로 레이아웃 위치 이동
                            Color.clear
                                .frame(width: 1, height: 1)
                                .id("now-anchor")
                                .padding(.top, nowY)
                        }
                        .frame(height: 1280)
                        .padding(.bottom, 90)
                    }
                    .padding(.top, 112)
                    .onAppear {
                        scrollProxy = proxy
                        scrollToNow(proxy: proxy, animated: false)
                    }
                }
            }

            DayHeader(
                date: vm.selectedDate,
                count: stops.count,
                isToday: isToday,
                onPrev: {
                    let prev = ScheduleClock.calendar.date(byAdding: .day, value: -1, to: vm.selectedDate) ?? vm.selectedDate
                    vm.loadDay(prev)
                },
                onNext: {
                    let next = ScheduleClock.calendar.date(byAdding: .day, value: 1, to: vm.selectedDate) ?? vm.selectedDate
                    vm.loadDay(next)
                },
                onToday: {
                    vm.loadDay(Date())
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
                        if let p = scrollProxy { scrollToNow(proxy: p, animated: true) }
                    }
                }
            )
        }
        .onAppear {
            vm.loadDay(vm.selectedDate)
        }
        .onChange(of: isActive) { _, active in if active { vm.loadDay(vm.selectedDate) } }
        .onReceive(refreshTimer) { _ in
            guard scenePhase == .active, isActive else { return }
            vm.loadDay(vm.selectedDate, showLoading: false)
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && isActive { vm.loadDay(vm.selectedDate) }
        }
    }

    private func scrollToNow(proxy: ScrollViewProxy, animated: Bool) {
        guard isToday else { return }
        let work = { proxy.scrollTo("now-anchor", anchor: .center) }
        if animated {
            withAnimation(.easeInOut(duration: 0.5)) { work() }
        } else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { work() }
        }
    }
}

// MARK: - Header

private struct DayHeader: View {
    let date: Date
    let count: Int
    let isToday: Bool
    let onPrev: () -> Void
    let onNext: () -> Void
    let onToday: () -> Void

    private var isFuture: Bool {
        ScheduleClock.calendar.startOfDay(for: date) > ScheduleClock.calendar.startOfDay(for: Date())
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("타임라인")
                    .font(AriaTheme.label())
                    .tracking(1.5)
                    .foregroundColor(AriaTheme.mint)
                Spacer()
                // 날짜 이동 컨트롤
                HStack(spacing: 0) {
                    Button(action: onPrev) {
                        Image(systemName: "chevron.left")
                            .font(.system(size: 13, weight: .medium))
                            .foregroundColor(AriaTheme.textSecondary)
                            .frame(width: 32, height: 28)
                    }
                    if !isToday {
                        Button(action: onToday) {
                            Text("오늘")
                                .font(AriaTheme.label())
                                .tracking(0.8)
                                .foregroundColor(AriaTheme.mint)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .background(AriaTheme.mint.opacity(0.12), in: Capsule())
                        }
                    }
                    Button(action: onNext) {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 13, weight: .medium))
                            .foregroundColor(AriaTheme.textSecondary)
                            .frame(width: 32, height: 28)
                    }
                }
                .buttonStyle(.plain)
            }

            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(DayDataTools.dateTitle(date))
                    .font(AriaTheme.editorial(32))
                    .foregroundColor(AriaTheme.textPrimary)
                Text("· \(DayDataTools.weekday(date))")
                    .font(AriaTheme.editorial(28))
                    .foregroundColor(AriaTheme.textDim)
                if isToday {
                    Text("TODAY")
                        .font(AriaTheme.mono(9))
                        .tracking(1.2)
                        .foregroundColor(AriaTheme.mint)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(AriaTheme.mint.opacity(0.12), in: Capsule())
                }
            }
            .padding(.top, 6)

            HStack(spacing: 18) {
                Legend(label: "이벤트", color: AriaTheme.gold)
                Legend(label: "알림", color: AriaTheme.mint)
                Legend(label: "할일", color: AriaTheme.sage)
                Spacer()
                if count > 0 {
                    Text("\(count)개")
                        .font(AriaTheme.label())
                        .tracking(1.2)
                        .foregroundColor(AriaTheme.textDim)
                }
            }
            .padding(.top, 14)
        }
        .padding(.horizontal, 28)
        .padding(.top, 12)
        .padding(.bottom, 18)
        .background(
            LinearGradient(
                colors: [AriaTheme.bg, AriaTheme.bg.opacity(0.88), .clear],
                startPoint: .top,
                endPoint: .bottom
            )
        )
    }
}

private struct Legend: View {
    let label: String
    let color: Color

    var body: some View {
        HStack(spacing: 6) {
            Capsule().fill(color).frame(width: 14, height: 3)
            Text(label).font(AriaTheme.label()).foregroundColor(AriaTheme.textDim)
        }
    }
}

// MARK: - Canvas

private struct DayCanvas: View {
    let stops: [LineStop]
    let nowY: CGFloat

    var body: some View {
        Canvas { context, size in
            let xBody = size.width * 0.28
            let xMind = size.width * 0.68

            // 시간 가이드 라인
            for (label, y) in DayDataTools.hourGuides {
                var rule = Path()
                rule.move(to: CGPoint(x: 0, y: y))
                rule.addLine(to: CGPoint(x: size.width, y: y))
                context.stroke(rule, with: .color(AriaTheme.hairline), lineWidth: 1)
                context.draw(
                    Text(label).font(AriaTheme.mono(9)).foregroundColor(AriaTheme.textDim),
                    at: CGPoint(x: 38, y: y - 9)
                )
            }

            // 이벤트/알림 라인
            let bodyStops = stops.filter { $0.side == .left }.sorted { $0.y < $1.y }
            let mindStops = stops.filter { $0.side == .right }.sorted { $0.y < $1.y }
            drawLine(context: context, x: xBody, stops: bodyStops, color: AriaTheme.mint)
            drawLine(context: context, x: xMind, stops: mindStops, color: AriaTheme.gold.opacity(0.9))

            // NOW 라인
            var now = Path()
            now.move(to: CGPoint(x: 0, y: nowY))
            now.addLine(to: CGPoint(x: size.width, y: nowY))
            context.stroke(
                now,
                with: .color(AriaTheme.mint.opacity(0.35)),
                style: StrokeStyle(lineWidth: 1, dash: [2, 3])
            )
            context.draw(
                Text("NOW").font(AriaTheme.mono(10)).foregroundColor(AriaTheme.mint),
                at: CGPoint(x: size.width - 38, y: nowY - 10)
            )
        }
    }

    private func drawLine(context: GraphicsContext, x: CGFloat, stops: [LineStop], color: Color) {
        guard let first = stops.first, let last = stops.last else { return }
        var path = Path()
        path.move(to: CGPoint(x: x, y: first.y))
        path.addLine(to: CGPoint(x: x, y: last.y))
        context.stroke(path, with: .color(color), style: StrokeStyle(lineWidth: 2.8, lineCap: .round))
    }
}

// MARK: - Stop View

private struct LineStopView: View {
    let stop: LineStop

    private var lineXRatio: CGFloat { stop.side == .left ? 0.28 : 0.68 }

    var body: some View {
        GeometryReader { proxy in
            let w = proxy.size.width
            let lineX = w * lineXRatio
            let isLeft = stop.side == .left
            // 텍스트 영역: 라인과 화면 엣지 사이 공간을 꽉 채움 (갭 8pt + 가장자리 여백 6pt)
            let textWidth = isLeft ? lineX - 14 : w - lineX - 14
            let textCenterX = isLeft ? (lineX - 14) / 2 : lineX + 14 + (w - lineX - 14) / 2

            ZStack {
                Circle()
                    .fill(stop.highlight ? stop.color : AriaTheme.bg)
                    .overlay(Circle().strokeBorder(stop.color, lineWidth: 2))
                    .shadow(color: stop.color.opacity(stop.highlight ? 0.8 : 0.25), radius: stop.highlight ? 18 : 8)
                    .frame(width: stop.highlight ? 14 : 8, height: stop.highlight ? 14 : 8)
                    .position(x: lineX, y: stop.y)

                VStack(alignment: isLeft ? .trailing : .leading, spacing: 2) {
                    Text(stop.time)
                        .font(AriaTheme.mono(10))
                        .tracking(0.8)
                        .foregroundColor(stop.color)
                    Text(stop.title)
                        .font(stop.soft
                              ? AriaTheme.editorial(13)
                              : .system(size: 13, weight: stop.highlight ? .medium : .regular))
                        .foregroundColor(stop.soft ? AriaTheme.textDim : AriaTheme.textPrimary)
                        .lineLimit(2)
                    Text(stop.meta)
                        .font(.system(size: 10))
                        .foregroundColor(AriaTheme.textDim)
                        .lineLimit(1)
                }
                .frame(width: max(textWidth, 0), alignment: isLeft ? .trailing : .leading)
                .position(x: textCenterX, y: stop.y + 4)
            }
        }
    }
}

// MARK: - Data Model

private struct LineStop: Identifiable {
    enum Side { case left, right }
    let id = UUID()
    let time: String
    let title: String
    let meta: String
    let y: CGFloat
    let side: Side
    let color: Color
    var highlight = false
    var soft = false
}

// MARK: - Data Tools

private enum DayDataTools {

    // hourGuides는 y(forMinutes:)와 동일한 공식 사용 — 하드코딩 금지
    static var hourGuides: [(String, CGFloat)] {
        [(6, "06:00"), (9, "09:00"), (12, "12:00"), (15, "15:00"), (18, "18:00"), (21, "21:00")]
            .map { (hour, label) in (label, y(forMinutes: Double(hour * 60))) }
    }

    static func stops(events: [[String: Any]], summary: [String: Any]?, selectedDate: Date) -> [LineStop] {
        var result: [LineStop] = []

        result += events.enumerated().map { index, event in
            let time = shortTime(event["start_at"] as? String) ?? "종일"
            return LineStop(
                time: time,
                title: title(event) ?? "일정",
                meta: event["location"] as? String ?? "",
                y: y(for: time, fallbackIndex: index),
                side: .right,
                color: index == 0 ? AriaTheme.gold : AriaTheme.textSecondary,
                highlight: index == 0
            )
        }

        if ScheduleClock.calendar.isDateInToday(selectedDate) {
            result += list(summary?["alarms"]).prefix(4).enumerated().map { index, alarm in
                let time = shortTime(alarm["trigger_at"] as? String) ?? "알림"
                return LineStop(
                    time: time,
                    title: title(alarm) ?? "알림",
                    meta: "대기 중",
                    y: y(for: time, fallbackIndex: index + 3),
                    side: .left,
                    color: AriaTheme.mint,
                    highlight: index == 0
                )
            }

            result += list(summary?["tasks"]).prefix(5).enumerated().map { index, task in
                LineStop(
                    time: "할 일",
                    title: title(task) ?? "미완료 항목",
                    meta: "오늘 목록",
                    y: 240 + CGFloat(index * 120),
                    side: .left,
                    color: AriaTheme.sage,
                    soft: index > 1
                )
            }
        }

        return result.sorted { $0.y < $1.y }
    }

    static func nowY(for date: Date) -> CGFloat {
        guard ScheduleClock.calendar.isDateInToday(date) else { return 839 } // 18:00 기본값
        let comps = ScheduleClock.calendar.dateComponents([.hour, .minute], from: Date())
        return y(forMinutes: Double((comps.hour ?? 12) * 60 + (comps.minute ?? 0)))
    }

    static func y(for time: String, fallbackIndex: Int) -> CGFloat {
        let pieces = time.split(separator: ":").compactMap { Double($0) }
        guard pieces.count == 2 else { return 160 + CGFloat(fallbackIndex * 128) }
        return y(forMinutes: pieces[0] * 60 + pieces[1])
    }

    static func y(forMinutes minutes: Double) -> CGFloat {
        let start = 6.0 * 60.0
        let end   = 23.0 * 60.0
        let clamped = min(max(minutes, start), end)
        return 70 + CGFloat((clamped - start) / (end - start)) * 1090
    }

    static func dateTitle(_ date: Date) -> String {
        let f = DateFormatter(); f.timeZone = ScheduleClock.timeZone; f.locale = Locale(identifier: "ko_KR"); f.dateFormat = "M월 d일"
        return f.string(from: date)
    }

    static func weekday(_ date: Date) -> String {
        let f = DateFormatter(); f.timeZone = ScheduleClock.timeZone; f.locale = Locale(identifier: "ko_KR"); f.dateFormat = "E"
        return f.string(from: date)
    }

    static func shortTime(_ iso: String?) -> String? {
        guard let iso, iso.count >= 16 else { return nil }
        let start = iso.index(iso.startIndex, offsetBy: 11)
        let end   = iso.index(start, offsetBy: 5, limitedBy: iso.endIndex) ?? iso.endIndex
        return String(iso[start..<end])
    }

    static func title(_ item: [String: Any]) -> String? {
        for key in ["title", "label", "name", "text"] {
            if let v = item[key] as? String, !v.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return v
            }
        }
        return nil
    }

    static func list(_ value: Any?) -> [[String: Any]] {
        value as? [[String: Any]] ?? []
    }
}
