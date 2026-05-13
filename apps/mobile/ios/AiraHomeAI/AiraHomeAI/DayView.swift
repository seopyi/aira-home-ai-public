import SwiftUI

struct DayView: View {
    @StateObject private var vm = DayViewModel()

    private var stops: [LineStop] {
        switch vm.dayState {
        case .success(let events, let summary):
            let live = DayDataTools.stops(events: events, summary: summary, selectedDate: vm.selectedDate)
            return live.isEmpty ? DayDataTools.fallbackStops() : live
        case .loading, .idle, .error:
            return DayDataTools.fallbackStops()
        }
    }

    var body: some View {
        ZStack(alignment: .top) {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(spacing: 18) {
                    if case .loading = vm.dayState {
                        LoadingRow()
                            .padding(.horizontal, 28)
                    } else if case .error(let message) = vm.dayState {
                        ErrorRow(message: message)
                            .padding(.horizontal, 28)
                    }

                    ZStack(alignment: .topLeading) {
                        DayCanvas(stops: stops, nowY: DayDataTools.nowY(for: vm.selectedDate))
                        ForEach(stops) { stop in
                            LineStopView(stop: stop)
                        }
                    }
                    .frame(height: 1280)
                    .padding(.bottom, 90)
                }
                .padding(.top, 112)
            }
            DayHeader(date: vm.selectedDate, count: stops.count)
        }
        .onAppear {
            vm.loadDay(vm.selectedDate)
        }
    }
}

private struct DayHeader: View {
    let date: Date
    let count: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("오늘의 라인")
                    .font(AriaTheme.label())
                    .tracking(1.5)
                    .foregroundColor(AriaTheme.mint)
                Spacer()
                Text(DayDataTools.rangeLabel(for: date))
                    .font(AriaTheme.mono(10))
                    .tracking(1.4)
                    .foregroundColor(AriaTheme.textDim)
            }
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(DayDataTools.dateTitle(date))
                    .font(AriaTheme.editorial(32))
                    .foregroundColor(AriaTheme.textPrimary)
                Text("· \(DayDataTools.weekday(date))")
                    .font(AriaTheme.editorial(30))
                    .foregroundColor(AriaTheme.textDim)
            }
            .padding(.top, 6)
            HStack(spacing: 18) {
                Legend(label: "Body", color: AriaTheme.mint)
                Legend(label: "Mind", color: AriaTheme.gold)
                Spacer()
                Text("\(count)개 기억됨")
                    .font(AriaTheme.label())
                    .tracking(1.2)
                    .foregroundColor(AriaTheme.textDim)
            }
            .padding(.top, 14)
        }
        .padding(.horizontal, 28)
        .padding(.top, 12)
        .padding(.bottom, 18)
        .background(LinearGradient(colors: [AriaTheme.bg, AriaTheme.bg.opacity(0.88), .clear], startPoint: .top, endPoint: .bottom))
    }
}

private struct Legend: View {
    let label: String
    let color: Color

    var body: some View {
        HStack(spacing: 8) {
            Capsule().fill(color).frame(width: 18, height: 3)
            Text(label).font(AriaTheme.label()).foregroundColor(AriaTheme.textDim)
        }
    }
}

private struct DayCanvas: View {
    let stops: [LineStop]
    let nowY: CGFloat

    var body: some View {
        Canvas { context, size in
            let xBody = size.width * 0.28
            let xMind = size.width * 0.68
            for (label, y) in DayDataTools.hourGuides {
                var rule = Path()
                rule.move(to: CGPoint(x: 0, y: y))
                rule.addLine(to: CGPoint(x: size.width, y: y))
                context.stroke(rule, with: .color(AriaTheme.hairline), lineWidth: 1)
                context.draw(Text(label).font(AriaTheme.mono(9)).foregroundColor(AriaTheme.textDim), at: CGPoint(x: 38, y: y - 9))
            }

            let bodyStops = stops.filter { $0.side == .left }.sorted { $0.y < $1.y }
            let mindStops = stops.filter { $0.side == .right }.sorted { $0.y < $1.y }
            drawLine(context: context, x: xBody, stops: bodyStops, color: AriaTheme.mint)
            drawLine(context: context, x: xMind, stops: mindStops, color: AriaTheme.gold.opacity(0.9))

            var now = Path()
            now.move(to: CGPoint(x: 0, y: nowY))
            now.addLine(to: CGPoint(x: size.width, y: nowY))
            context.stroke(now, with: .color(AriaTheme.mint.opacity(0.35)), style: StrokeStyle(lineWidth: 1, dash: [2, 3]))
            context.draw(Text("NOW").font(AriaTheme.mono(10)).foregroundColor(AriaTheme.mint), at: CGPoint(x: size.width - 38, y: nowY - 10))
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

private struct LineStopView: View {
    let stop: LineStop

    private var x: CGFloat { stop.side == .left ? 0.28 : 0.68 }
    private var labelX: CGFloat { stop.side == .left ? 0.15 : 0.82 }

    var body: some View {
        GeometryReader { proxy in
            let lineX = proxy.size.width * x
            let textX = proxy.size.width * labelX
            ZStack {
                Circle()
                    .fill(stop.highlight ? stop.color : AriaTheme.bg)
                    .overlay(Circle().strokeBorder(stop.color, lineWidth: 2))
                    .shadow(color: stop.color.opacity(stop.highlight ? 0.8 : 0.25), radius: stop.highlight ? 18 : 8)
                    .frame(width: stop.highlight ? 14 : 8, height: stop.highlight ? 14 : 8)
                    .position(x: lineX, y: stop.y)
                VStack(alignment: stop.side == .left ? .trailing : .leading, spacing: 2) {
                    Text(stop.time)
                        .font(AriaTheme.mono(10))
                        .tracking(0.8)
                        .foregroundColor(stop.color)
                    Text(stop.title)
                        .font(stop.soft ? AriaTheme.editorial(13) : .system(size: 13, weight: stop.highlight ? .medium : .regular))
                        .foregroundColor(stop.soft ? AriaTheme.textDim : AriaTheme.textPrimary)
                        .lineLimit(2)
                    Text(stop.meta)
                        .font(.system(size: 10))
                        .foregroundColor(AriaTheme.textDim)
                        .lineLimit(2)
                }
                .frame(width: 118, alignment: stop.side == .left ? .trailing : .leading)
                .position(x: textX, y: stop.y + 4)
            }
        }
    }
}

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

private enum DayDataTools {
    static let hourGuides: [(String, CGFloat)] = [
        ("06:00", 70), ("09:00", 230), ("12:00", 430), ("15:00", 630), ("18:00", 840), ("21:00", 1040)
    ]

    static func stops(events: [[String: Any]], summary: [String: Any]?, selectedDate: Date) -> [LineStop] {
        var result: [LineStop] = []

        result += events.enumerated().map { index, event in
            let time = shortTime(event["start_at"] as? String) ?? "종일"
            return LineStop(
                time: time,
                title: title(event) ?? "일정",
                meta: event["location"] as? String ?? "서버 일정",
                y: y(for: time, fallbackIndex: index),
                side: .right,
                color: index == 0 ? AriaTheme.gold : AriaTheme.textSecondary,
                highlight: index == 0
            )
        }

        if Calendar.current.isDateInToday(selectedDate) {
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

    static func fallbackStops() -> [LineStop] {
        [
            .init(time: "07:12", title: "기상 확인", meta: "카메라로 확인", y: 112, side: .left, color: AriaTheme.mint, highlight: true),
            .init(time: "08:30", title: "아침 브리핑", meta: "서버 연결 대기", y: 198, side: .right, color: AriaTheme.gold),
            .init(time: "10:30", title: "오늘 일정", meta: "연결되면 표시", y: 334, side: .right, color: AriaTheme.gold),
            .init(time: "12:30", title: "중간 점검", meta: "ARIA 제안", y: 470, side: .left, color: AriaTheme.mint),
            .init(time: "15:02", title: "변경 기록", meta: "대화에서 반영", y: 640, side: .right, color: AriaTheme.rose),
            .init(time: "19:46", title: "저녁 브리핑", meta: "내일 흐름", y: 955, side: .right, color: AriaTheme.gold),
            .init(time: "22:05", title: "취침 권장", meta: "ARIA 제안", y: 1100, side: .left, color: AriaTheme.mint, soft: true)
        ]
    }

    static func nowY(for date: Date) -> CGFloat {
        guard Calendar.current.isDateInToday(date) else { return 1160 }
        let comps = Calendar.current.dateComponents([.hour, .minute], from: Date())
        let minutes = Double((comps.hour ?? 12) * 60 + (comps.minute ?? 0))
        return y(forMinutes: minutes)
    }

    static func y(for time: String, fallbackIndex: Int) -> CGFloat {
        let pieces = time.split(separator: ":").compactMap { Double($0) }
        guard pieces.count == 2 else { return 160 + CGFloat(fallbackIndex * 128) }
        return y(forMinutes: pieces[0] * 60 + pieces[1])
    }

    static func y(forMinutes minutes: Double) -> CGFloat {
        let start = 6.0 * 60.0
        let end = 23.0 * 60.0
        let clamped = min(max(minutes, start), end)
        return 70 + CGFloat((clamped - start) / (end - start)) * 1090
    }

    static func dateTitle(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "ko_KR")
        f.dateFormat = "M월 d일"
        return f.string(from: date)
    }

    static func weekday(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "ko_KR")
        f.dateFormat = "E"
        return f.string(from: date)
    }

    static func rangeLabel(for date: Date) -> String {
        Calendar.current.isDateInToday(date) ? "06:00 → 지금" : "06:00 → 23:00"
    }

    static func shortTime(_ iso: String?) -> String? {
        guard let iso, iso.count >= 16 else { return nil }
        let start = iso.index(iso.startIndex, offsetBy: 11)
        let end = iso.index(start, offsetBy: 5, limitedBy: iso.endIndex) ?? iso.endIndex
        return String(iso[start..<end])
    }

    static func title(_ item: [String: Any]) -> String? {
        for key in ["title", "label", "name", "text"] {
            if let value = item[key] as? String, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return value
            }
        }
        return nil
    }

    static func list(_ value: Any?) -> [[String: Any]] {
        value as? [[String: Any]] ?? []
    }
}
