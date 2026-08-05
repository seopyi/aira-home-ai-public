import SwiftUI

struct InsightView: View {
    @StateObject private var vm = InsightViewModel()

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    switch vm.state {
                    case .idle, .loading:
                        LoadingRow()
                            .padding(.horizontal, 28)
                            .padding(.top, 28)
                    case .error(let message):
                        ErrorRow(message: message)
                            .padding(.horizontal, 28)
                            .padding(.top, 28)
                    case .success(let data):
                        InsightContent(data: data)
                    }
                    Spacer().frame(height: 112)
                }
            }
        }
        .onAppear { vm.refresh() }
    }
}

private struct InsightContent: View {
    let data: [String: Any]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !InsightDataTools.hasAnyData(data) {
                EmptyState(
                    icon: "chart.xyaxis.line",
                    title: "아직 인사이트가 없어요",
                    subtitle: "수면, 일정, 할 일 기록이 며칠 쌓이면 ARIA가 패턴을 발견해줄게요."
                )
                .padding(.horizontal, 28)
                .padding(.top, 64)
            } else {
                // 헤더
                InsightPageHeader(data: data)
                    .padding(.horizontal, 28)
                    .padding(.top, 24)

                // 1. 수면 차트
                InsightDividerTitle(label: "수면", right: InsightDataTools.sleepRight(data))
                    .padding(.horizontal, 28)
                    .padding(.top, 28)
                SleepStickChart(series: InsightDataTools.sleepSeries(data))
                    .padding(.horizontal, 28)
                    .padding(.top, 12)

                // 2. 이번 주 리포트
                if let report = InsightDataTools.weeklyReport(data) {
                    InsightDividerTitle(label: "이번 주")
                        .padding(.horizontal, 28)
                        .padding(.top, 36)
                    WeeklyReportPanel(text: report)
                        .padding(.horizontal, 28)
                        .padding(.top, 14)
                }

                // 3. ARIA 발견한 패턴 (맨 아래)
                let signals = InsightDataTools.signalBlocks(data)
                if !signals.isEmpty {
                    InsightDividerTitle(label: "ARIA가 발견한 것")
                        .padding(.horizontal, 28)
                        .padding(.top, 36)
                    ForEach(Array(signals.enumerated()), id: \.offset) { _, block in
                        AnalysisBlock(icon: block.icon, label: block.label, text: block.text, color: block.color)
                            .padding(.horizontal, 28)
                            .padding(.top, 18)
                    }
                }

                Text("컨디션 · \(InsightDataTools.conditionLabel(data))")
                    .font(AriaTheme.label())
                    .tracking(1.2)
                    .foregroundColor(AriaTheme.textDim)
                    .padding(.horizontal, 28)
                    .padding(.top, 32)
            }
        }
    }
}

private struct InsightPageHeader: View {
    let data: [String: Any]

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Text("인사이트")
                .font(AriaTheme.editorial(32))
                .foregroundColor(AriaTheme.textPrimary)
            Text("· 7일")
                .font(AriaTheme.editorial(28))
                .foregroundColor(AriaTheme.textDim)
            Spacer()
            Text(InsightDataTools.conditionLabel(data))
                .font(AriaTheme.label())
                .tracking(1.2)
                .foregroundColor(AriaTheme.mint)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(AriaTheme.mint.opacity(0.1), in: Capsule())
        }
    }
}

private struct WeeklyReportPanel: View {
    let text: String

    var body: some View {
        Text(text)
            .font(AriaTheme.editorial(17))
            .foregroundColor(AriaTheme.textSecondary)
            .lineSpacing(8)
            .fixedSize(horizontal: false, vertical: true)
    }
}

private struct InsightDividerTitle: View {
    let label: String
    var right: String? = nil

    var body: some View {
        HStack(spacing: 12) {
            Text(label).font(AriaTheme.label()).tracking(1.5).foregroundColor(AriaTheme.textDim)
            Rectangle().fill(AriaTheme.hairline).frame(height: 1)
            if let right {
                Text(right).font(AriaTheme.mono(10)).tracking(0.8).foregroundColor(AriaTheme.textDim)
            }
        }
    }
}

private struct SleepStickChart: View {
    let series: [(Double, Double)]
    private let days = ["M", "T", "W", "T", "F", "S", "S"]

    var body: some View {
        Canvas { context, size in
            guard !series.isEmpty else { return }
            let start = 22.0
            let end = 33.0
            func y(_ hour: Double) -> CGFloat { 12 + CGFloat((hour - start) / (end - start)) * (size.height - 28) }
            let col = size.width / CGFloat(max(series.count, 1))
            for hour in stride(from: 24.0, through: 32.0, by: 2.0) {
                var path = Path()
                path.move(to: CGPoint(x: 0, y: y(hour)))
                path.addLine(to: CGPoint(x: size.width, y: y(hour)))
                context.stroke(path, with: .color(AriaTheme.hairline), lineWidth: 1)
            }
            let avgStart = series.map(\.0).reduce(0, +) / Double(series.count)
            var avg = Path()
            avg.move(to: CGPoint(x: 0, y: y(avgStart)))
            avg.addLine(to: CGPoint(x: size.width, y: y(avgStart)))
            context.stroke(avg, with: .color(AriaTheme.mint.opacity(0.45)), style: StrokeStyle(lineWidth: 1, dash: [2, 4]))
            for (index, item) in series.enumerated() {
                let x = col * CGFloat(index) + col / 2
                var bar = Path()
                bar.move(to: CGPoint(x: x, y: y(item.0)))
                bar.addLine(to: CGPoint(x: x, y: y(item.1)))
                context.stroke(bar, with: .color(item.0 > 24.5 ? AriaTheme.mint.opacity(0.9) : AriaTheme.textSecondary.opacity(0.45)), style: StrokeStyle(lineWidth: 8, lineCap: .round))
            }
        }
        .frame(height: 132)
        .overlay(alignment: .bottom) {
            HStack {
                ForEach(Array(days.enumerated()), id: \.offset) { index, day in
                    Text(day).font(AriaTheme.mono(9)).foregroundColor(index == days.count - 1 ? AriaTheme.mint : AriaTheme.textDim).frame(maxWidth: .infinity)
                }
            }
        }
    }
}



private struct AnalysisBlock: View {
    let icon: String
    let label: String
    let text: String
    let color: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 7) {
                Image(systemName: icon)
                    .font(.system(size: 11, weight: .medium))
                    .foregroundColor(color)
                Text(label)
                    .font(AriaTheme.label())
                    .tracking(1.2)
                    .foregroundColor(color)
            }
            Text(text)
                .font(AriaTheme.editorial(17))
                .foregroundColor(AriaTheme.textSecondary)
                .lineSpacing(7)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

private struct AnalysisBlockData {
    let icon: String
    let label: String
    let text: String
    let color: Color
}

private enum InsightDataTools {
    static func hasAnyData(_ data: [String: Any]) -> Bool {
        conditionScore(data) != nil
            || sleepAverage(data) != nil
    }

    static func weeklyReport(_ data: [String: Any]) -> String? {
        let weekly = dict(data["weekly_report"])
        if let report = string(weekly["report"]), !report.isEmpty { return report }
        if let advice = string(dict(data["condition"])["advice"]), !advice.isEmpty { return advice }
        return nil
    }

    static func signalBlocks(_ data: [String: Any]) -> [AnalysisBlockData] {
        list(data["signals"]).prefix(3).compactMap { signal in
            guard let msg = string(signal["message"]), !msg.isEmpty else { return nil }
            let category = string(signal["category"]) ?? ""
            return AnalysisBlockData(icon: iconFor(category), label: labelFor(category), text: msg, color: colorFor(category))
        }
    }

    private static func iconFor(_ category: String) -> String {
        switch category {
        case "sleep":    return "moon.stars"
        case "exercise": return "figure.walk"
        case "task":     return "checklist"
        case "focus":    return "scope"
        default:         return "waveform.path.ecg"
        }
    }

    private static func colorFor(_ category: String) -> Color {
        switch category {
        case "sleep":    return AriaTheme.gold
        case "exercise": return AriaTheme.sage
        default:         return AriaTheme.mint
        }
    }

    private static func labelFor(_ category: String) -> String {
        switch category {
        case "sleep":    return "수면 패턴"
        case "exercise": return "활동 패턴"
        case "task":     return "할일 패턴"
        case "focus":    return "집중 패턴"
        default:         return "패턴"
        }
    }

    static func sleepRight(_ data: [String: Any]) -> String? {
        let sleep = dict(data["sleep_stats"])
        if let time = string(sleep["avg_sleep_time"]), !time.isEmpty {
            return "평균 \(time)"
        }
        guard let avg = sleepAverage(data) else { return nil }
        return "평균 \(format(avg))h"
    }

    static func sleepSeries(_ data: [String: Any]) -> [(Double, Double)] {
        let sleep = dict(data["sleep_stats"])
        guard let start = hourValue(string(sleep["avg_sleep_time"])),
              let duration = sleepAverage(data) else { return [] }
        return [(start, min(start + duration, 33.4))]
    }

    static func conditionLabel(_ data: [String: Any]) -> String {
        let condition = dict(data["condition"])
        if let label = string(condition["label"]) { return label }
        if let score = conditionScore(data) { return "\(score)점" }
        return "데이터 없음"
    }

    static func conditionScore(_ data: [String: Any]) -> Int? {
        let condition = dict(data["condition"])
        return int(condition["score"]) ?? int(condition["total"])
    }

    static func sleepAverage(_ data: [String: Any]) -> Double? {
        let sleep = dict(data["sleep_stats"])
        let condition = dict(data["condition"])
        return double(sleep["avg_sleep_hours"])
            ?? double(sleep["avg_duration_h"])
            ?? double(sleep["avg_hours"])
            ?? double(condition["sleep_hours"])
    }

    static func dict(_ value: Any?) -> [String: Any] {
        value as? [String: Any] ?? [:]
    }

    static func list(_ value: Any?) -> [[String: Any]] {
        value as? [[String: Any]] ?? []
    }

    static func string(_ value: Any?) -> String? {
        if let value = value as? String { return value }
        if let value = value { return "\(value)" }
        return nil
    }

    static func int(_ value: Any?) -> Int? {
        if let value = value as? Int { return value }
        if let value = value as? Double { return Int(value) }
        if let value = value as? NSNumber { return value.intValue }
        if let value = value as? String { return Int(value) }
        return nil
    }

    static func double(_ value: Any?) -> Double? {
        if let value = value as? Double { return value }
        if let value = value as? Int { return Double(value) }
        if let value = value as? NSNumber { return value.doubleValue }
        if let value = value as? String { return Double(value.replacingOccurrences(of: "h", with: "")) }
        return nil
    }

    static func hourValue(_ time: String?) -> Double? {
        guard let time else { return nil }
        let pieces = time.split(separator: ":").compactMap { Double($0) }
        guard pieces.count == 2 else { return nil }
        let hour = pieces[0] < 12 ? pieces[0] + 24 : pieces[0]
        return hour + pieces[1] / 60.0
    }

    static func format(_ value: Double) -> String {
        String(format: "%.1f", value)
    }
}
