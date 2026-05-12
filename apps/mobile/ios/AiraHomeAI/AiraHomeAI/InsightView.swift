import SwiftUI

struct InsightView: View {
    @StateObject private var vm = InsightViewModel()

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()

            VStack(spacing: 0) {
                AriaTopBar()
                AriaScreenTitle(title: "인사이트")

                ScrollView(showsIndicators: false) {
                    VStack(alignment: .leading, spacing: 12) {
                        switch vm.state {
                        case .idle, .loading:
                            LoadingRow()

                        case .error(let msg):
                            ErrorRow(message: msg)

                        case .success(let data):
                            InsightContent(data: data)
                        }

                        Spacer().frame(height: 100)
                    }
                    .padding(.horizontal, 20)
                }
            }
        }
        .onAppear {
            if case .idle = vm.state { vm.refresh() }
        }
    }
}

private struct InsightContent: View {
    let data: [String: Any]

    var condition: [String: Any] { data["condition"] as? [String: Any] ?? [:] }
    var snapshot: [String: Any] { data["snapshot"] as? [String: Any] ?? [:] }
    var loadGuidance: [String: Any] { data["load_guidance"] as? [String: Any] ?? [:] }
    var departurePlan: [String: Any]? { data["departure_plan"] as? [String: Any] }
    var sleepPlan: [String: Any]? { data["sleep_plan"] as? [String: Any] }
    var signals: [[String: Any]] { data["signals"] as? [[String: Any]] ?? [] }
    var taskSuggestions: [[String: Any]] { data["task_replan_suggestions"] as? [[String: Any]] ?? [] }
    var freeWindows: [[String: Any]] { data["free_windows"] as? [[String: Any]] ?? [] }
    var weeklyReport: [String: Any] { data["weekly_report"] as? [String: Any] ?? [:] }

    var score: Int { intValue(condition["score"]) ?? intValue(condition["total"]) ?? 0 }
    var label: String { stringValue(condition["label"], fallback: "보통") }
    var advice: String { stringValue(loadGuidance["message"], fallback: stringValue(condition["advice"], fallback: "")) }
    var focusHours: Double { doubleValue(condition["focus_hours"]) ?? 0 }
    var sleepHours: Double { doubleValue(condition["sleep_hours"]) ?? 0 }
    var waterCups: Int { intValue(condition["water_cups"]) ?? 0 }
    var eventCount: Int { intValue(snapshot["event_count"]) ?? 0 }
    var taskCount: Int {
        intValue(snapshot["task_count"])
            ?? intValue(snapshot["pending_task_count"])
            ?? ((data["today"] as? [String: Any])?["tasks"] as? [[String: Any]] ?? []).count
    }
    var conflictCount: Int { intValue(snapshot["conflict_count"]) ?? 0 }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            InsightHero(score: score, label: label, advice: advice)

            HStack(spacing: 10) {
                InsightMetricCard(title: "수면", value: sleepHours > 0 ? String(format: "%.1fh", sleepHours) : "-", tint: AriaTheme.purple, icon: "moon")
                InsightMetricCard(title: "물", value: "\(waterCups)컵", tint: AriaTheme.mint, icon: "drop")
                InsightMetricCard(title: "집중", value: focusHours > 0 ? String(format: "%.1fh", focusHours) : "-", tint: AriaTheme.amber, icon: "scope")
            }

            LoadCard(events: eventCount, tasks: taskCount, conflicts: conflictCount, score: score)

            if !signals.isEmpty {
                SectionBlock(title: "시그널") {
                    VStack(spacing: 8) {
                        ForEach(Array(signals.prefix(3).enumerated()), id: \.offset) { _, signal in
                            InsightMessageRow(
                                icon: iconForSignal(signal["kind"] as? String),
                                tint: tintForSeverity(signal["severity"] as? String),
                                title: severityLabel(signal["severity"] as? String),
                                message: stringValue(signal["message"], fallback: "확인할 시그널이 있어요.")
                            )
                        }
                    }
                }
            }

            if let departurePlan {
                PlanCard(
                    title: "외출 흐름",
                    icon: "figure.walk",
                    tint: AriaTheme.mint,
                    headline: stringValue(departurePlan["event_title"], fallback: "다음 일정"),
                    detail: departureDetail(departurePlan)
                )
            }

            if let sleepPlan {
                PlanCard(
                    title: "수면 계획",
                    icon: "alarm",
                    tint: AriaTheme.purple,
                    headline: "\(stringValue(sleepPlan["recommended_bedtime_label"], fallback: "오늘 밤")) 취침 권장",
                    detail: sleepDetail(sleepPlan)
                )
            }

            if !taskSuggestions.isEmpty {
                SectionBlock(title: "재배치 제안") {
                    VStack(spacing: 8) {
                        ForEach(Array(taskSuggestions.prefix(3).enumerated()), id: \.offset) { _, item in
                            InsightMessageRow(
                                icon: "arrow.triangle.2.circlepath",
                                tint: AriaTheme.amber,
                                title: stringValue(item["slot_label"], fallback: "조정 필요"),
                                message: stringValue(item["message"], fallback: "할 일 배치를 다시 보면 좋아요.")
                            )
                        }
                    }
                }
            }

            if !freeWindows.isEmpty {
                FreeWindowStrip(windows: freeWindows)
            }

            if !weeklyReport.isEmpty {
                WeeklyReportSection(report: weeklyReport)
            }
        }
    }
}

private struct InsightHero: View {
    let score: Int
    let label: String
    let advice: String

    var tint: Color {
        if score >= 75 { return AriaTheme.mint }
        if score >= 55 { return AriaTheme.amber }
        return AriaTheme.urgent
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("오늘의 리듬")
                        .font(AriaTheme.label())
                        .tracking(1.0)
                        .foregroundColor(tint.opacity(0.75))
                    Text(label)
                        .font(.system(size: 24, weight: .bold))
                        .foregroundColor(AriaTheme.textPrimary)
                }
                Spacer()
                ScoreRing(score: score, tint: tint)
            }

            if !advice.isEmpty {
                Text(advice)
                    .font(.system(size: 13))
                    .foregroundColor(AriaTheme.textSecondary)
                    .lineSpacing(5)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [tint.opacity(0.10), tint.opacity(0.035)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(tint.opacity(0.16), lineWidth: 1))
        )
    }
}

private struct ScoreRing: View {
    let score: Int
    let tint: Color

    var body: some View {
        ZStack {
            Circle()
                .stroke(tint.opacity(0.16), lineWidth: 8)
            Circle()
                .trim(from: 0, to: CGFloat(min(max(score, 0), 100)) / 100)
                .stroke(tint, style: StrokeStyle(lineWidth: 8, lineCap: .round))
                .rotationEffect(.degrees(-90))
            VStack(spacing: 0) {
                Text("\(score)")
                    .font(.system(size: 18, weight: .bold, design: .monospaced))
                    .foregroundColor(AriaTheme.textPrimary)
                Text("점")
                    .font(.system(size: 9, weight: .medium))
                    .foregroundColor(AriaTheme.textDim)
            }
        }
        .frame(width: 68, height: 68)
    }
}

private struct InsightMetricCard: View {
    let title: String
    let value: String
    let tint: Color
    let icon: String

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Image(systemName: icon)
                .font(.system(size: 14, weight: .medium))
                .foregroundColor(tint)
                .frame(width: 30, height: 30)
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(tint.opacity(0.14)))
            Text(title)
                .font(AriaTheme.label())
                .tracking(0.8)
                .foregroundColor(AriaTheme.textDim)
            Text(value)
                .font(.system(size: 17, weight: .semibold))
                .foregroundColor(AriaTheme.textPrimary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
        )
    }
}

private struct LoadCard: View {
    let events: Int
    let tasks: Int
    let conflicts: Int
    let score: Int

    var body: some View {
        SectionBlock(title: "오늘 부하") {
            VStack(alignment: .leading, spacing: 12) {
                LoadBar(label: "일정", value: min(CGFloat(events) / 6, 1), text: "\(events)개", tint: AriaTheme.mint)
                LoadBar(label: "할 일", value: min(CGFloat(tasks) / 8, 1), text: "\(tasks)개", tint: AriaTheme.amber)
                LoadBar(label: "충돌", value: min(CGFloat(conflicts) / 3, 1), text: "\(conflicts)개", tint: conflicts > 0 ? AriaTheme.urgent : AriaTheme.textDim)
                Text(score < 55 && (events + tasks) >= 6 ? "오늘은 새 일을 더 넣기보다 강도를 낮추는 쪽이 좋아 보여요." : "현재 흐름은 무리 없이 관리 가능한 범위예요.")
                    .font(AriaTheme.caption())
                    .foregroundColor(AriaTheme.textSecondary)
            }
        }
    }
}

private struct LoadBar: View {
    let label: String
    let value: CGFloat
    let text: String
    let tint: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(label)
                    .font(AriaTheme.caption())
                    .foregroundColor(AriaTheme.textDim)
                Spacer()
                Text(text)
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .foregroundColor(tint.opacity(0.85))
            }
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.white.opacity(0.08))
                    Capsule()
                        .fill(tint.opacity(0.85))
                        .frame(width: proxy.size.width * value)
                }
            }
            .frame(height: 9)
        }
    }
}

private struct SectionBlock<Content: View>: View {
    let title: String
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            AriaSectionHeader(title: title)
            content()
        }
    }
}

private struct InsightMessageRow: View {
    let icon: String
    let tint: Color
    let title: String
    let message: String

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 14, weight: .medium))
                .foregroundColor(tint)
                .frame(width: 32, height: 32)
                .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(tint.opacity(0.13)))

            VStack(alignment: .leading, spacing: 4) {
                Text(title)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundColor(AriaTheme.textPrimary)
                Text(message)
                    .font(.system(size: 12))
                    .foregroundColor(AriaTheme.textSecondary)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(AriaTheme.hairline, lineWidth: 1))
        )
    }
}

private struct PlanCard: View {
    let title: String
    let icon: String
    let tint: Color
    let headline: String
    let detail: String

    var body: some View {
        SectionBlock(title: title) {
            InsightMessageRow(icon: icon, tint: tint, title: headline, message: detail)
        }
    }
}

private struct FreeWindowStrip: View {
    let windows: [[String: Any]]

    var body: some View {
        SectionBlock(title: "빈 시간") {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(Array(windows.prefix(6).enumerated()), id: \.offset) { _, window in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(stringValue(window["label"], fallback: "빈 시간"))
                                .font(.system(size: 11, weight: .medium, design: .monospaced))
                                .foregroundColor(AriaTheme.mint.opacity(0.8))
                            Text("\(intValue(window["minutes"]) ?? 0)분")
                                .font(.system(size: 13, weight: .semibold))
                                .foregroundColor(AriaTheme.textPrimary)
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 10)
                        .background(
                            RoundedRectangle(cornerRadius: 12, style: .continuous)
                                .fill(AriaTheme.mint.opacity(0.08))
                                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(AriaTheme.mint.opacity(0.14), lineWidth: 1))
                        )
                    }
                }
            }
        }
    }
}

private struct WeeklyReportSection: View {
    let report: [String: Any]

    var text: String { stringValue(report["report"], fallback: "") }

    var body: some View {
        guard !text.isEmpty else { return AnyView(EmptyView()) }
        return AnyView(
            SectionBlock(title: "이번 주 요약") {
                InsightMessageRow(
                    icon: "chart.bar.doc.horizontal",
                    tint: AriaTheme.mint,
                    title: "주간 리포트",
                    message: text
                )
            }
        )
    }
}

private func departureDetail(_ plan: [String: Any]) -> String {
    let label = stringValue(plan["departure_label"], fallback: "")
    let transport = stringValue(plan["transport"], fallback: "이동")
    let minutes = intValue(plan["commute_minutes"]) ?? 0
    if label.isEmpty {
        return "다음 일정 기준 외출 준비 흐름을 계산했어요."
    }
    return "\(label)부터 준비하면 좋아요. \(transport) 기준 이동은 약 \(minutes)분으로 잡았어요."
}

private func sleepDetail(_ plan: [String: Any]) -> String {
    let wake = stringValue(plan["recommended_wake_label"], fallback: "권장 기상 시각")
    let event = stringValue(plan["event_title"], fallback: "내일 첫 일정")
    let alarmMissing = !(plan["wake_alarm_exists"] as? Bool ?? true)
    return alarmMissing
        ? "내일 '\(event)' 기준 \(wake) 기상이 좋아 보여요. 가까운 기상 알람은 아직 안 보여요."
        : "내일 '\(event)' 기준 \(wake) 기상 흐름이 맞춰져 있어요."
}

private func iconForSignal(_ kind: String?) -> String {
    switch kind {
    case "schedule_conflict": return "exclamationmark.triangle"
    case "departure_window": return "figure.walk"
    case "wake_alarm_missing": return "alarm"
    case "low_condition_high_load": return "battery.25"
    default: return "sparkles"
    }
}

private func severityLabel(_ severity: String?) -> String {
    switch severity {
    case "high": return "높은 주의"
    case "medium": return "확인 필요"
    default: return "참고"
    }
}

private func tintForSeverity(_ severity: String?) -> Color {
    switch severity {
    case "high": return AriaTheme.urgent
    case "medium": return AriaTheme.amber
    default: return AriaTheme.mint
    }
}

private func stringValue(_ value: Any?, fallback: String) -> String {
    if let value = value as? String, !value.isEmpty { return value }
    if let value { return "\(value)" }
    return fallback
}

private func intValue(_ value: Any?) -> Int? {
    if let value = value as? Int { return value }
    if let value = value as? Double { return Int(value) }
    if let value = value as? String { return Int(value) }
    return nil
}

private func doubleValue(_ value: Any?) -> Double? {
    if let value = value as? Double { return value }
    if let value = value as? Int { return Double(value) }
    if let value = value as? String { return Double(value) }
    return nil
}
