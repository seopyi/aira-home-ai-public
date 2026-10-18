import SwiftUI

struct InsightView: View {
    var isActive = true
    @StateObject private var vm = InsightViewModel()
    @StateObject private var statusVm = PersonalStatusViewModel()
    @State private var showWeightEntry = false
    @State private var showConditionEntry = false

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            ScrollView(showsIndicators: false) {
                VStack(alignment: .leading, spacing: 0) {
                    switch vm.state {
                    case .idle, .loading:
                        if statusVm.snapshot != nil {
                            InsightContent(
                                data: [:],
                                statusVm: statusVm,
                                onWeight: { showWeightEntry = true },
                                onCondition: { showConditionEntry = true }
                            )
                        } else {
                            LoadingRow()
                                .padding(.horizontal, 28)
                                .padding(.top, 28)
                        }
                    case .error(let message):
                        InsightContent(
                            data: [:],
                            statusVm: statusVm,
                            insightError: message,
                            onWeight: { showWeightEntry = true },
                            onCondition: { showConditionEntry = true }
                        )
                    case .success(let data):
                        InsightContent(
                            data: data,
                            statusVm: statusVm,
                            onWeight: { showWeightEntry = true },
                            onCondition: { showConditionEntry = true }
                        )
                    }
                    Spacer().frame(height: 112)
                }
            }
        }
        .sheet(isPresented: $showWeightEntry) {
            WeightEntrySheet(vm: statusVm)
                .presentationDetents([.height(330)])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showConditionEntry) {
            ConditionEntrySheet(vm: statusVm)
                .presentationDetents([.height(420)])
                .presentationDragIndicator(.visible)
        }
        .refreshable {
            vm.refresh()
            statusVm.refresh()
        }
        .onAppear {
            vm.refresh()
            statusVm.refresh()
        }
        .onChange(of: isActive) { _, active in
            if active { vm.refresh(); statusVm.refresh() }
        }
    }
}

private struct InsightContent: View {
    let data: [String: Any]
    @ObservedObject var statusVm: PersonalStatusViewModel
    var insightError: String? = nil
    let onWeight: () -> Void
    let onCondition: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            InsightPageHeader(
                data: data,
                statusLabel: statusVm.snapshot?.condition?.label
            )
            .padding(.horizontal, 28)
            .padding(.top, 24)

            PersonalStatusOverview(
                vm: statusVm,
                onWeight: onWeight,
                onCondition: onCondition
            )
            .padding(.horizontal, 20)
            .padding(.top, 24)

            if let insightError {
                StatusFeedbackRow(
                    icon: "exclamationmark.triangle.fill",
                    message: "인사이트 일부를 불러오지 못했어요. \(insightError)",
                    tint: AriaTheme.gold
                )
                .padding(.horizontal, 28)
                .padding(.top, 16)
            }

            if !InsightDataTools.hasAnyData(data) {
                EmptyState(
                    icon: "chart.xyaxis.line",
                    title: "패턴을 모으는 중이에요",
                    subtitle: "위에서 오늘 상태를 기록하면 며칠 뒤부터 변화와 패턴을 보여드릴게요."
                )
                .padding(.horizontal, 28)
                .padding(.top, 40)
            } else {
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
    let statusLabel: String?

    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Text("인사이트")
                .font(AriaTheme.editorial(32))
                .foregroundColor(AriaTheme.textPrimary)
            Text("· 7일")
                .font(AriaTheme.editorial(28))
                .foregroundColor(AriaTheme.textDim)
            Spacer()
            Text(statusLabel ?? InsightDataTools.conditionLabel(data))
                .font(AriaTheme.label())
                .tracking(1.2)
                .foregroundColor(AriaTheme.mint)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(AriaTheme.mint.opacity(0.1), in: Capsule())
        }
    }
}

private struct PersonalStatusOverview: View {
    @ObservedObject var vm: PersonalStatusViewModel
    let onWeight: () -> Void
    let onCondition: () -> Void

    private let columns = [
        GridItem(.flexible(), spacing: 10),
        GridItem(.flexible(), spacing: 10),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    Text("오늘 상태")
                        .font(AriaTheme.label())
                        .tracking(1.5)
                        .foregroundColor(AriaTheme.mint)
                    Text("기록할수록 ARIA가 더 정확해져요")
                        .font(.system(size: 12))
                        .foregroundColor(AriaTheme.textDim)
                }
                Spacer()
                if vm.isLoading {
                    ProgressView().tint(AriaTheme.mint).scaleEffect(0.8)
                } else {
                    Button(action: vm.refresh) {
                        Image(systemName: "arrow.clockwise")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundColor(AriaTheme.textSecondary)
                            .frame(width: 32, height: 32)
                            .background(Circle().fill(AriaTheme.surface2))
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("오늘 상태 새로고침")
                }
            }

            LazyVGrid(columns: columns, spacing: 10) {
                StatusMetricCard(
                    icon: "bolt.heart.fill",
                    title: "컨디션",
                    value: conditionValue,
                    detail: conditionDetail,
                    tint: AriaTheme.mint
                )
                StatusMetricCard(
                    icon: "drop.fill",
                    title: "수분",
                    value: "\(vm.snapshot?.waterCups ?? 0)잔",
                    detail: waterDetail,
                    tint: Color.cyan
                )
                StatusMetricCard(
                    icon: "scalemass.fill",
                    title: "몸무게",
                    value: weightValue,
                    detail: vm.snapshot?.latestWeight == nil ? "오늘 기록 없음" : "오늘 최근 기록",
                    tint: AriaTheme.gold
                )
                StatusMetricCard(
                    icon: vm.isSleeping ? "moon.zzz.fill" : "bed.double.fill",
                    title: "수면",
                    value: sleepValue,
                    detail: vm.isSleeping ? "취침 기록 진행 중" : "최근 수면",
                    tint: AriaTheme.purple
                )
            }

            HStack(spacing: 8) {
                StatusActionButton(
                    icon: "drop.fill",
                    label: "물 +1",
                    active: vm.mutation == .water,
                    disabled: vm.isMutating
                ) {
                    Task { _ = await vm.addWater() }
                }
                StatusActionButton(
                    icon: "bolt.heart",
                    label: "컨디션",
                    active: vm.mutation == .condition,
                    disabled: vm.isMutating,
                    action: onCondition
                )
                StatusActionButton(
                    icon: "scalemass",
                    label: "몸무게",
                    active: vm.mutation == .weight,
                    disabled: vm.isMutating,
                    action: onWeight
                )
                StatusActionButton(
                    icon: vm.isSleeping ? "sun.max.fill" : "moon.fill",
                    label: vm.isSleeping ? "기상" : "취침",
                    active: vm.mutation == .sleep,
                    disabled: vm.isMutating
                ) {
                    Task { _ = await vm.toggleSleep() }
                }
            }

            if let message = vm.feedbackMessage {
                StatusFeedbackRow(icon: "checkmark.circle.fill", message: message, tint: AriaTheme.mint)
            } else if let error = vm.errorMessage {
                StatusFeedbackRow(icon: "exclamationmark.triangle.fill", message: error, tint: AriaTheme.rose)
            }
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .fill(AriaTheme.surface)
                .overlay(
                    RoundedRectangle(cornerRadius: 24, style: .continuous)
                        .strokeBorder(AriaTheme.hairline, lineWidth: 1)
                )
        )
    }

    private var conditionValue: String {
        if let score = vm.snapshot?.selfReportedCondition?.score {
            return "\(score)/10"
        }
        guard let score = vm.snapshot?.condition?.total else { return "—" }
        return "\(score)점"
    }

    private var conditionDetail: String {
        if vm.snapshot?.selfReportedCondition != nil {
            if let calculated = vm.snapshot?.condition?.label {
                return "직접 기록 · 계산상 \(calculated)"
            }
            return "오늘 직접 기록"
        }
        return vm.snapshot?.condition?.label ?? "직접 기록해 보세요"
    }

    private var waterDetail: String {
        let cups = vm.snapshot?.waterCups ?? 0
        return cups >= 8 ? "오늘 목표 달성" : "8잔까지 \(8 - cups)잔"
    }

    private var weightValue: String {
        guard let weight = vm.snapshot?.latestWeight?.weightKg else { return "—" }
        return "\(PersonalStatusViewModel.weightText(weight))kg"
    }

    private var sleepValue: String {
        if vm.isSleeping { return "수면 중" }
        return PersonalStatusViewModel.durationText(vm.snapshot?.lastSleep?.durationMinutes)
    }
}

private struct StatusMetricCard: View {
    let icon: String
    let title: String
    let value: String
    let detail: String
    let tint: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack {
                Image(systemName: icon)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundColor(tint)
                Text(title)
                    .font(AriaTheme.label())
                    .tracking(0.8)
                    .foregroundColor(AriaTheme.textDim)
                Spacer()
            }
            Text(value)
                .font(AriaTheme.editorial(24, weight: .medium))
                .foregroundColor(AriaTheme.textPrimary)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
            Text(detail)
                .font(.system(size: 10))
                .foregroundColor(AriaTheme.textDim)
                .lineLimit(1)
        }
        .padding(13)
        .frame(maxWidth: .infinity, minHeight: 112, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 17, style: .continuous)
                .fill(AriaTheme.bg.opacity(0.55))
                .overlay(
                    RoundedRectangle(cornerRadius: 17, style: .continuous)
                        .strokeBorder(tint.opacity(0.14), lineWidth: 1)
                )
        )
    }
}

private struct StatusActionButton: View {
    let icon: String
    let label: String
    let active: Bool
    let disabled: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(spacing: 6) {
                if active {
                    ProgressView().tint(AriaTheme.mint).scaleEffect(0.7)
                } else {
                    Image(systemName: icon)
                        .font(.system(size: 14, weight: .semibold))
                }
                Text(label)
                    .font(.system(size: 10, weight: .semibold))
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .foregroundColor(AriaTheme.textSecondary)
            .frame(maxWidth: .infinity)
            .frame(height: 58)
            .background(
                RoundedRectangle(cornerRadius: 15, style: .continuous)
                    .fill(AriaTheme.surface2)
            )
        }
        .buttonStyle(.plain)
        .disabled(disabled)
        .opacity(disabled && !active ? 0.45 : 1)
    }
}

private struct StatusFeedbackRow: View {
    let icon: String
    let message: String
    let tint: Color

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: icon)
                .font(.system(size: 12, weight: .semibold))
                .foregroundColor(tint)
                .padding(.top, 1)
            Text(message)
                .font(.system(size: 11))
                .foregroundColor(AriaTheme.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .transition(.opacity.combined(with: .move(edge: .top)))
    }
}

private struct WeightEntrySheet: View {
    @ObservedObject var vm: PersonalStatusViewModel
    @Environment(\.dismiss) private var dismiss
    @FocusState private var focused: Bool
    @State private var value = ""
    @State private var validationMessage: String?

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 20) {
                SheetHeader(title: "몸무게 기록", subtitle: "오늘 측정한 값을 남겨둘게요.")

                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    TextField("68.2", text: $value)
                        #if os(iOS)
                        .keyboardType(.decimalPad)
                        #endif
                        .font(AriaTheme.editorial(40, weight: .medium))
                        .foregroundColor(AriaTheme.textPrimary)
                        .focused($focused)
                    Text("kg")
                        .font(AriaTheme.editorial(22))
                        .foregroundColor(AriaTheme.textDim)
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 14)
                .background(
                    RoundedRectangle(cornerRadius: 18, style: .continuous)
                        .fill(AriaTheme.surface)
                        .overlay(
                            RoundedRectangle(cornerRadius: 18, style: .continuous)
                                .strokeBorder(validationMessage == nil ? AriaTheme.hairline : AriaTheme.rose.opacity(0.6), lineWidth: 1)
                        )
                )

                if let validationMessage {
                    Text(validationMessage)
                        .font(.system(size: 11))
                        .foregroundColor(AriaTheme.rose)
                }

                SheetSaveButton(title: "기록하기", loading: vm.mutation == .weight, action: save)
            }
            .padding(.horizontal, 24)
        }
        .onAppear {
            vm.clearMessages()
            focused = true
        }
    }

    private func save() {
        let normalized = value.replacingOccurrences(of: ",", with: ".")
        guard let weight = Double(normalized), (20.0...300.0).contains(weight) else {
            validationMessage = "20kg부터 300kg 사이의 숫자를 입력해 주세요."
            return
        }
        validationMessage = nil
        Task {
            if await vm.recordWeight(weight) { dismiss() }
        }
    }
}

private struct ConditionEntrySheet: View {
    @ObservedObject var vm: PersonalStatusViewModel
    @Environment(\.dismiss) private var dismiss
    @State private var score = 7.0
    @State private var note = ""

    var body: some View {
        ZStack {
            AriaTheme.bg.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 22) {
                SheetHeader(title: "오늘 컨디션", subtitle: "지금 몸과 마음의 상태에 가까운 점수를 골라 주세요.")

                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("\(Int(score))")
                        .font(AriaTheme.editorial(52, weight: .medium))
                        .foregroundColor(conditionTint)
                    Text("/ 10")
                        .font(AriaTheme.editorial(22))
                        .foregroundColor(AriaTheme.textDim)
                    Spacer()
                    Text(conditionLabel)
                        .font(AriaTheme.label())
                        .tracking(1.0)
                        .foregroundColor(conditionTint)
                }

                Slider(value: $score, in: 1...10, step: 1)
                    .tint(conditionTint)

                TextField("짧은 메모 (선택)", text: $note, axis: .vertical)
                    .lineLimit(2...3)
                    .font(.system(size: 13))
                    .foregroundColor(AriaTheme.textPrimary)
                    .padding(14)
                    .background(
                        RoundedRectangle(cornerRadius: 16, style: .continuous)
                            .fill(AriaTheme.surface)
                            .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(AriaTheme.hairline, lineWidth: 1))
                    )

                SheetSaveButton(title: "컨디션 기록하기", loading: vm.mutation == .condition) {
                    Task {
                        if await vm.recordCondition(Int(score), note: note) { dismiss() }
                    }
                }
            }
            .padding(.horizontal, 24)
        }
        .onAppear { vm.clearMessages() }
    }

    private var conditionLabel: String {
        switch Int(score) {
        case 8...10: return "좋음"
        case 5...7: return "보통"
        default: return "휴식 필요"
        }
    }

    private var conditionTint: Color {
        switch Int(score) {
        case 8...10: return AriaTheme.mint
        case 5...7: return AriaTheme.gold
        default: return AriaTheme.rose
        }
    }
}

private struct SheetHeader: View {
    let title: String
    let subtitle: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(AriaTheme.editorial(28, weight: .medium))
                .foregroundColor(AriaTheme.textPrimary)
            Text(subtitle)
                .font(.system(size: 12))
                .foregroundColor(AriaTheme.textDim)
        }
    }
}

private struct SheetSaveButton: View {
    let title: String
    let loading: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                if loading { ProgressView().tint(.black).scaleEffect(0.8) }
                Text(loading ? "저장 중..." : title)
                    .font(.system(size: 15, weight: .semibold))
            }
            .foregroundColor(.black)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 14)
            .background(Capsule().fill(AriaTheme.mint))
        }
        .buttonStyle(.plain)
        .disabled(loading)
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
