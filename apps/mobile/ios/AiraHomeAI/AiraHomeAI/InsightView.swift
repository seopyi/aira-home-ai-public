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
                EmptyState(icon: "chart.xyaxis.line", title: "아직 인사이트 데이터가 없어요", subtitle: "수면, 수분, 할 일 기록이 쌓이면 여기서만 표시돼요.")
                    .padding(.horizontal, 28)
                    .padding(.top, 64)
            } else {
                EditorialInsightHero(data: data)
                    .padding(.horizontal, 28)
                    .padding(.top, 28)
                InsightDividerTitle(label: "수면", right: InsightDataTools.sleepRight(data))
                    .padding(.horizontal, 28)
                    .padding(.top, 28)
                SleepStickChart(series: InsightDataTools.sleepSeries(data))
                    .padding(.horizontal, 28)
                    .padding(.top, 12)
                InsightDividerTitle(label: "수분", right: InsightDataTools.waterRight(data))
                    .padding(.horizontal, 28)
                    .padding(.top, 28)
                HydrationEditorialPanel(cups: InsightDataTools.waterCups(data))
                    .padding(.horizontal, 28)
                    .padding(.top, 12)
                InsightDividerTitle(label: "할 일", right: InsightDataTools.taskRight(data))
                    .padding(.horizontal, 28)
                    .padding(.top, 28)
                TasksSparkPanel(series: InsightDataTools.taskSeries(data), remaining: InsightDataTools.remainingTasks(data), total: InsightDataTools.totalTasks(data))
                    .padding(.horizontal, 28)
                    .padding(.top, 14)
                if let pattern = InsightDataTools.patternText(data) {
                    InsightPatternEssay(text: pattern, confidence: InsightDataTools.conditionLabel(data))
                        .padding(.horizontal, 28)
                        .padding(.top, 30)
                }
            }
        }
    }
}

private struct EditorialInsightHero: View {
    let data: [String: Any]

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("인사이트 · 7일")
                .font(AriaTheme.label())
                .tracking(1.6)
                .foregroundColor(AriaTheme.mint)
            VStack(alignment: .leading, spacing: 2) {
                Text("요즘").font(AriaTheme.editorial(38))
                Text(InsightDataTools.heroMiddle(data)).font(AriaTheme.editorial(38)).foregroundColor(AriaTheme.textSecondary)
                Text(InsightDataTools.heroLast(data)).font(AriaTheme.editorial(38)).foregroundColor(AriaTheme.mint)
            }
            .foregroundColor(AriaTheme.textPrimary)
            if let body = InsightDataTools.heroBody(data) {
                Text(body)
                    .font(.system(size: 13))
                    .foregroundColor(AriaTheme.textDim)
                    .lineSpacing(5)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: 320, alignment: .leading)
            }
        }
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

private struct HydrationEditorialPanel: View {
    let cups: Int?

    var body: some View {
        if let cups {
            hydration(cups: cups)
        } else {
            EmptyState(icon: "drop", title: "수분 기록이 없어요", subtitle: "오늘 물 기록이 들어오면 표시돼요.")
                .padding(.vertical, 12)
        }
    }

    private func hydration(cups: Int) -> some View {
        HStack(spacing: 28) {
            ZStack {
                Circle().stroke(AriaTheme.hairline, lineWidth: 2)
                Circle()
                    .trim(from: 0, to: min(CGFloat(cups) / 8.0, 1.0))
                    .stroke(AriaTheme.mint, style: StrokeStyle(lineWidth: 3, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                VStack(spacing: 0) {
                    Text("\(cups)").font(AriaTheme.editorial(34)).foregroundColor(AriaTheme.textPrimary)
                    Text("/ 8").font(AriaTheme.mono(9)).tracking(1.5).foregroundColor(AriaTheme.textDim)
                }
            }
            .frame(width: 124, height: 124)
            VStack(alignment: .leading, spacing: 16) {
                Text("오늘 \(cups)잔 마셨고,\n\(max(8 - cups, 0))잔 남았어.")
                    .font(AriaTheme.editorial(22))
                    .foregroundColor(AriaTheme.textPrimary)
                    .lineSpacing(5)
                HStack(spacing: 6) {
                    ForEach(Array(InsightDataTools.waterBars(cups).enumerated()), id: \.offset) { index, value in
                        Capsule()
                            .fill((index == 6 ? AriaTheme.mint : AriaTheme.textSecondary).opacity(index == 6 ? 1 : 0.35))
                            .frame(width: 12, height: 24 * CGFloat(value))
                            .frame(height: 24, alignment: .bottom)
                    }
                }
            }
        }
    }
}

private struct TasksSparkPanel: View {
    let series: [CGFloat]
    let remaining: Int?
    let total: Int?

    var body: some View {
        if let remaining, let total {
            VStack(alignment: .leading, spacing: 10) {
                Canvas { context, size in
                    guard series.count > 1 else { return }
                    let maxValue = (series.max() ?? CGFloat(max(total, 1))) * 1.2
                    func point(_ value: CGFloat, _ index: Int) -> CGPoint {
                        CGPoint(x: CGFloat(index) / CGFloat(series.count - 1) * size.width, y: size.height - 4 - value / maxValue * (size.height - 18))
                    }
                    var line = Path()
                    line.move(to: point(series[0], 0))
                    for index in series.indices.dropFirst() { line.addLine(to: point(series[index], index)) }
                    context.stroke(line, with: .color(AriaTheme.mint), style: StrokeStyle(lineWidth: 1.6, lineCap: .round, lineJoin: .round))
                }
                .frame(height: 76)
                HStack(alignment: .bottom) {
                    Text("\(remaining)").font(AriaTheme.editorial(24)).foregroundColor(AriaTheme.textPrimary)
                    Text("/ \(total)").font(AriaTheme.editorial(22)).foregroundColor(AriaTheme.textDim)
                    Spacer()
                    Text("today load").font(AriaTheme.mono(10)).tracking(0.8).foregroundColor(AriaTheme.textDim)
                }
            }
        } else {
            EmptyState(icon: "checklist", title: "할 일 데이터가 없어요", subtitle: "오늘 할 일이 서버에 생기면 표시돼요.")
                .padding(.vertical, 12)
        }
    }
}

private struct InsightPatternEssay: View {
    let text: String
    let confidence: String

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            InsightDividerTitle(label: "발견한 패턴")
            Text(text)
                .font(AriaTheme.editorial(17))
                .foregroundColor(AriaTheme.textSecondary)
                .lineSpacing(7)
                .fixedSize(horizontal: false, vertical: true)
            Text("컨디션 · \(confidence)")
                .font(AriaTheme.label())
                .tracking(1.2)
                .foregroundColor(AriaTheme.textDim)
        }
    }
}

private enum InsightDataTools {
    static func hasAnyData(_ data: [String: Any]) -> Bool {
        conditionScore(data) != nil
            || sleepAverage(data) != nil
            || waterCups(data) != nil
            || remainingTasks(data) != nil
            || patternText(data) != nil
    }

    static func heroMiddle(_ data: [String: Any]) -> String {
        guard let score = conditionScore(data) else { return "기록이" }
        if score >= 75 { return "몸 상태가" }
        if score >= 55 { return "조금 느리게" }
        return "평소보다 무겁게"
    }

    static func heroLast(_ data: [String: Any]) -> String {
        guard let score = conditionScore(data) else { return "없어." }
        if score >= 75 { return "괜찮아." }
        if score >= 55 { return "움직여." }
        return "느껴져."
    }

    static func heroBody(_ data: [String: Any]) -> String? {
        let condition = dict(data["condition"])
        if let advice = string(condition["advice"]), !advice.isEmpty {
            return advice
        }
        var parts: [String] = []
        if let avg = sleepAverage(data) {
            parts.append("최근 평균 수면은 \(format(avg))시간")
        }
        if let cups = waterCups(data) {
            parts.append("오늘 물은 \(cups)잔")
        }
        if let tasks = remainingTasks(data) {
            parts.append("할 일은 \(tasks)개")
        }
        return parts.isEmpty ? nil : parts.joined(separator: ", ") + "예요."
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

    static func waterRight(_ data: [String: Any]) -> String? {
        guard let cups = waterCups(data) else { return nil }
        return "목표의 \(Int(min(CGFloat(cups) / 8.0, 1.0) * 100))%"
    }

    static func waterCups(_ data: [String: Any]) -> Int? {
        let condition = dict(data["condition"])
        let today = dict(data["today"])
        return int(condition["water_cups"]) ?? int(today["water_cups"])
    }

    static func waterBars(_ cups: Int) -> [Double] {
        let level = max(Double(cups) / 8.0, 0)
        return [level]
    }

    static func taskRight(_ data: [String: Any]) -> String? {
        guard let remaining = remainingTasks(data), let total = totalTasks(data) else { return nil }
        return "\(remaining) / \(total)"
    }

    static func remainingTasks(_ data: [String: Any]) -> Int? {
        let today = dict(data["today"])
        guard today.keys.contains("tasks") else { return nil }
        return list(today["tasks"]).count
    }

    static func totalTasks(_ data: [String: Any]) -> Int? {
        let snapshot = dict(data["snapshot"])
        let remaining = remainingTasks(data)
        guard let dueToday = int(snapshot["due_today_count"]) ?? remaining else { return nil }
        return max(dueToday, remaining ?? 0)
    }

    static func taskSeries(_ data: [String: Any]) -> [CGFloat] {
        guard let remaining = remainingTasks(data), let total = totalTasks(data) else { return [] }
        return [CGFloat(total), CGFloat(remaining)]
    }

    static func patternText(_ data: [String: Any]) -> String? {
        let signals = list(dict(data["signals"]).isEmpty ? data["signals"] : nil)
        if let first = signals.first, let message = string(first["message"]), !message.isEmpty {
            return message
        }
        let weekly = dict(data["weekly_report"])
        if let report = string(weekly["report"]), !report.isEmpty {
            return String(report.prefix(120))
        }
        return nil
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
