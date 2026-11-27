import SwiftUI

struct InsightView: View {
    var isActive = true
    @StateObject private var vm = InsightViewModel()
    @StateObject private var statusVm = PersonalStatusViewModel()
    @State private var showWeightEntry = false
    @Environment(\.scenePhase) private var scenePhase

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
                                onWeight: { showWeightEntry = true }
                            )
                        } else {
                            LoadingRow()
                                .padding(.horizontal, AriaTheme.pageInset)
                                .padding(.top, 28)
                        }
                    case .error(let message):
                        InsightContent(
                            data: [:],
                            statusVm: statusVm,
                            insightError: message,
                            onWeight: { showWeightEntry = true }
                        )
                    case .success(let data):
                        InsightContent(
                            data: data,
                            statusVm: statusVm,
                            onWeight: { showWeightEntry = true }
                        )
                    }
                    Spacer().frame(height: 28)
                }
            }
        }
        .sheet(isPresented: $showWeightEntry) {
            WeightEntrySheet(vm: statusVm)
                .presentationDetents([.height(330)])
                .presentationDragIndicator(.visible)
        }
        .onChange(of: statusVm.feedbackMessage) { _, message in
            if message != nil { vm.refresh() }
        }
        .refreshable {
            vm.refresh()
            await statusVm.refreshAndWait()
        }
        .onAppear {
            vm.refresh()
            statusVm.refresh()
        }
        .onChange(of: isActive) { _, active in
            if active { vm.refresh(); statusVm.refresh() }
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active && isActive { vm.refresh(); statusVm.refresh() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .ariaDataChanged)) { _ in
            vm.refresh(); statusVm.refresh()
        }
    }
}

private struct InsightContent: View {
    let data: [String: Any]
    @ObservedObject var statusVm: PersonalStatusViewModel
    var insightError: String? = nil
    let onWeight: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            InsightPageHeader(
                data: data,
                statusLabel: statusVm.snapshot?.condition?.label
            )
            .padding(.horizontal, AriaTheme.pageInset)
            .padding(.top, 24)

            PersonalStatusOverview(
                vm: statusVm,
                onWeight: onWeight
            )
            .padding(.horizontal, AriaTheme.pageInset)
            .padding(.top, 24)

            if let insightError {
                StatusFeedbackRow(
                    icon: "exclamationmark.triangle.fill",
                    message: "인사이트 일부를 불러오지 못했어요. \(insightError)",
                    tint: AriaTheme.gold
                )
                .padding(.horizontal, AriaTheme.pageInset)
                .padding(.top, 16)
            }

            if let summary = data["summary"] as? InsightSummaryResponse {
                InsightPeriodOverview(summary: summary)
                    .padding(.horizontal, AriaTheme.pageInset)
                    .padding(.top, 32)
            } else if let error = data["summary_error"] as? String {
                StatusFeedbackRow(icon: "exclamationmark.triangle", message: error, tint: AriaTheme.gold)
                    .padding(.horizontal, AriaTheme.pageInset)
                    .padding(.top, 28)
            }

            let signals = InsightDataTools.signalBlocks(data)
            if !signals.isEmpty {
                InsightDividerTitle(label: "오늘 참고할 점")
                    .padding(.horizontal, AriaTheme.pageInset)
                    .padding(.top, 32)
                ForEach(Array(signals.enumerated()), id: \.offset) { _, block in
                    AnalysisBlock(label: block.label, text: block.text)
                        .padding(.horizontal, AriaTheme.pageInset)
                        .padding(.top, 18)
                }
            }
        }
    }
}

private struct InsightPageHeader: View {
    let data: [String: Any]
    let statusLabel: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            AriaWordmark()
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text("인사이트").font(AriaTheme.editorial(32)).foregroundStyle(AriaTheme.textPrimary)
                Spacer(minLength: 8)
                Text(statusLabel ?? InsightDataTools.conditionLabel(data))
                    .font(AriaTheme.caption()).foregroundStyle(AriaTheme.mint)
                    .multilineTextAlignment(.trailing)
            }
        }
    }
}

private struct PersonalStatusOverview: View {
    @ObservedObject var vm: PersonalStatusViewModel
    let onWeight: () -> Void

    private let columns = [
        GridItem(.flexible(), spacing: 10),
        GridItem(.flexible(), spacing: 10),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text("오늘 상태")
                            .font(AriaTheme.label())
                            .tracking(1.5)
                            .foregroundColor(AriaTheme.mint)
                        if let date = vm.snapshot?.date {
                            Text(InsightDataTools.dateLabel(date, includeWeekday: true))
                                .font(.system(size: 12))
                                .foregroundColor(AriaTheme.textSecondary)
                                .accessibilityIdentifier("insight-status-date")
                        }
                    }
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
                    icon: "bolt.heart",
                    title: "컨디션",
                    value: conditionValue,
                    detail: conditionDetail,
                    tint: AriaTheme.mint
                )
                StatusMetricCard(
                    icon: "drop",
                    title: "수분",
                    value: waterValue,
                    detail: waterDetail,
                    tint: Color.cyan
                )
                StatusMetricCard(
                    icon: "scalemass",
                    title: "몸무게",
                    value: weightValue,
                    detail: vm.snapshot?.latestWeight == nil ? "오늘 기록 없음" : "오늘 최근 기록",
                    tint: AriaTheme.gold
                )
                StatusMetricCard(
                    icon: vm.isSleeping ? "moon.zzz.fill" : "bed.double",
                    title: "수면",
                    value: sleepValue,
                    detail: vm.isSleeping ? "취침 기록 진행 중" : "최근 수면",
                    tint: AriaTheme.purple
                )
            }

            if let stamp = vm.snapshot?.wakeAt, let wake = ScheduleClock.parse(stamp) {
                Text(GoalReminderClock.string(wake) + " 기상 · 꾸준히와 함께 기록돼요")
                    .font(.caption).foregroundStyle(AriaTheme.mint)
                    .accessibilityIdentifier("insight-wake-time")
            }

            HStack(spacing: 8) {
                StatusActionButton(
                    icon: "drop",
                    label: "+500mL",
                    active: vm.mutation == .water,
                    disabled: vm.isMutating
                ) {
                    Task { _ = await vm.addWater() }
                }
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
                    disabled: vm.isMutating || !vm.sleepStateIsCurrent
                ) {
                    Task { _ = await vm.toggleSleep() }
                }
            }

            if let message = vm.feedbackMessage {
                StatusFeedbackRow(icon: "checkmark.circle.fill", message: message, tint: AriaTheme.mint)
            }
            if let error = vm.errorMessage {
                StatusFeedbackRow(icon: "exclamationmark.triangle.fill", message: error, tint: AriaTheme.rose)
            }
        }

    }

    private var conditionValue: String {
        guard let score = vm.snapshot?.condition?.estimatedTotal else { return "—" }
        return "\(score)점"
    }

    private var conditionDetail: String {
        vm.snapshot?.condition?.deficitResult ?? "취침과 기상을 기록해 주세요."
    }

    private var waterValue: String {
        guard let snapshot = vm.snapshot else { return "—" }
        guard let ml = snapshot.waterMl else { return "\(snapshot.waterCups)잔" }
        return "\(ml)mL"
    }

    private var waterDetail: String {
        guard let snapshot = vm.snapshot else { return "오늘 마신 물" }
        let legacy = snapshot.legacyWaterCups ?? (snapshot.waterMl == nil ? snapshot.waterCups : 0)
        return legacy > 0 ? "용량 미기록 · 이전 \(legacy)잔 별도" : "한 번에 500mL씩 기록"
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
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Image(systemName: icon)
                    .font(.system(size: 17, weight: .regular))
                    .foregroundColor(tint)
                Text(title)
                    .font(AriaTheme.label())
                    .tracking(0.8)
                    .foregroundColor(AriaTheme.textDim)
                Spacer()
            }
            Text(value)
                .font(AriaTheme.editorial(29))
                .foregroundColor(AriaTheme.textPrimary)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
            Text(detail)
                .font(.system(size: 11))
                .foregroundColor(AriaTheme.textSecondary)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(15)
        .frame(maxWidth: .infinity, minHeight: 112, alignment: .leading)
        .ariaSurface(radius: 14)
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
                    .fill(AriaTheme.surface)
                    .overlay(RoundedRectangle(cornerRadius: 15).strokeBorder(AriaTheme.hairline))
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

struct InsightSummaryResponse: Decodable {
    struct Sleep: Decodable {
        struct Day: Decodable, Identifiable {
            let date: String
            let minutes: Int?
            var id: String { date }
        }
        let averageMinutes: Int?
        let records: Int
        let wakeOnlyRecords: Int
        let daily: [Day]
        enum CodingKeys: String, CodingKey {
            case averageMinutes = "average_minutes"
            case wakeOnlyRecords = "wake_only_records"
            case records, daily
        }
    }
    struct Exercise: Decodable { let records: Int; let minutes: Int }
    struct Events: Decodable { let total: Int; let completed: Int }
    struct Water: Decodable {
        let totalMl: Int
        let legacyCups: Int
        let dailyAverageMl: Int
        enum CodingKeys: String, CodingKey {
            case totalMl = "total_ml"
            case legacyCups = "legacy_cups"
            case dailyAverageMl = "daily_average_ml"
        }
    }
    let startDate: String
    let endDate: String
    let days: Int
    let sleep: Sleep
    let exercise: Exercise
    let events: Events
    let water: Water
    enum CodingKeys: String, CodingKey {
        case startDate = "start_date"
        case endDate = "end_date"
        case days, sleep, exercise, events, water
    }

    var periodLabel: String {
        "\(InsightDataTools.dateLabel(startDate)) — \(InsightDataTools.dateLabel(endDate))"
    }
    var eventValue: String {
        events.total == 0 ? "등록된 일정 없음" : "등록 \(events.total)개 · 완료 \(events.completed)개"
    }
}

private struct InsightPeriodOverview: View {
    let summary: InsightSummaryResponse

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("최근 \(summary.days)일의 기록")
                .font(AriaTheme.label())
                .tracking(1.2)
                .foregroundColor(AriaTheme.gold)
            Text(summary.periodLabel)
                .font(AriaTheme.editorial(25))
                .foregroundColor(AriaTheme.textPrimary)
                .padding(.top, 8)
                .accessibilityIdentifier("insight-period")

            InsightDividerTitle(label: "수면", right: summary.sleep.averageMinutes.map {
                "평균 \(PersonalStatusViewModel.durationText($0))"
            } ?? "기록 없음")
            .padding(.top, 24)

            if summary.sleep.records > 0 {
                SleepDurationChart(days: summary.sleep.daily)
                    .padding(.top, 16)
                Text("기상 날짜 기준 · 수면 \(summary.sleep.records)회 기록")
                    .font(.system(size: 11))
                    .foregroundColor(AriaTheme.textDim)
                    .padding(.top, 10)
            } else {
                Text("취침과 기상이 함께 기록되면 수면 시간을 보여드려요.")
                    .font(.system(size: 12))
                    .foregroundColor(AriaTheme.textSecondary)
                    .lineSpacing(5)
                    .padding(.vertical, 18)
            }
            if summary.sleep.wakeOnlyRecords > 0 {
                Text("기상만 기록한 \(summary.sleep.wakeOnlyRecords)회는 수면 평균에서 제외했어요.")
                    .font(.system(size: 11))
                    .foregroundColor(AriaTheme.textDim)
                    .padding(.top, 8)
            }

            VStack(spacing: 0) {
                PeriodSummaryRow(label: "운동", value: summary.exercise.records > 0
                    ? "\(summary.exercise.records)회 · 총 \(summary.exercise.minutes)분" : "기록 없음")
                PeriodSummaryRow(label: "일정", value: summary.eventValue, detail: "이 기간에 시작한 일정 기준")
                PeriodSummaryRow(label: "수분", value: "총 \(summary.water.totalMl)mL",
                    detail: waterDetail)
            }
            .padding(.top, 20)
        }
    }

    private var waterDetail: String {
        let average = "하루 평균 \(summary.water.dailyAverageMl)mL"
        return summary.water.legacyCups > 0
            ? "\(average) · 용량 없는 이전 기록 \(summary.water.legacyCups)잔 별도"
            : average
    }
}

private struct PeriodSummaryRow: View {
    let label: String
    let value: String
    var detail: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 16) {
                Text(label)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundColor(AriaTheme.textDim)
                Spacer(minLength: 0)
                Text(value)
                    .font(.system(size: 15, weight: .medium))
                    .foregroundColor(AriaTheme.textPrimary)
                    .multilineTextAlignment(.trailing)
            }
            if let detail {
                Text(detail)
                    .font(.system(size: 11))
                    .foregroundColor(AriaTheme.textDim)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 16)
        .overlay(alignment: .top) { Rectangle().fill(AriaTheme.hairline).frame(height: 1) }
    }
}

private struct SleepDurationChart: View {
    let days: [InsightSummaryResponse.Sleep.Day]

    private var maximum: Double {
        Double(max(600, days.compactMap(\.minutes).max() ?? 600))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("단위 · 시간")
                Spacer()
                Text("점선 · 7시간 기준")
            }.font(.system(size: 10)).foregroundStyle(AriaTheme.textDim)
            HStack(alignment: .bottom, spacing: 10) {
                ForEach(days) { day in
                    VStack(spacing: 9) {
                        Text(day.minutes.map { String(format: "%.1f", Double($0) / 60) } ?? "—")
                            .font(AriaTheme.mono(10))
                            .foregroundStyle(day.minutes == nil ? AriaTheme.textDim : AriaTheme.textSecondary)
                        ZStack(alignment: .bottom) {
                            RoundedRectangle(cornerRadius: 3).fill(AriaTheme.surface)
                            if let minutes = day.minutes {
                                RoundedRectangle(cornerRadius: 3)
                                    .fill(AriaTheme.mint.opacity(0.72))
                                    .frame(height: max(3, CGFloat(Double(minutes) / maximum) * 104))
                            }
                            GeometryReader { geometry in
                                Path { path in
                                    let y = geometry.size.height * (1 - CGFloat(420 / maximum))
                                    path.move(to: CGPoint(x: 0, y: y))
                                    path.addLine(to: CGPoint(x: geometry.size.width, y: y))
                                }.stroke(AriaTheme.textSecondary.opacity(0.5), style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
                            }
                        }.frame(height: 104)
                        Text(InsightDataTools.shortDate(day.date))
                            .font(AriaTheme.mono(10)).foregroundStyle(AriaTheme.textSecondary)
                    }
                    .frame(maxWidth: .infinity)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("\(InsightDataTools.dateLabel(day.date)), \(PersonalStatusViewModel.durationText(day.minutes))")
                }
            }
        }
    }
}

private struct AnalysisBlock: View {
    let label: String
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(label)
                .font(AriaTheme.label())
                .tracking(1.2)
                .foregroundColor(AriaTheme.mint)
            Text(text)
                .font(.system(size: 14))
                .foregroundColor(AriaTheme.textSecondary)
                .lineSpacing(6)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

struct InsightSignal {
    let label: String
    let text: String
}

enum InsightDataTools {
    static func signalBlocks(_ data: [String: Any]) -> [InsightSignal] {
        (data["signals"] as? [[String: Any]] ?? []).prefix(3).compactMap { signal in
            guard let message = string(signal["message"]) else { return nil }
            let label: String
            switch string(signal["kind"]) ?? string(signal["category"]) {
            case "schedule_conflict": label = "일정 겹침"
            case "task_overdue": label = "미룬 할 일"
            case "departure_window": label = "출발 준비"
            case "low_condition_high_load": label = "오늘의 페이스"
            case "wake_alarm_missing": label = "내일 기상"
            case "sleep": label = "수면 패턴"
            case "exercise": label = "활동 패턴"
            case "task": label = "할 일 패턴"
            case "focus": label = "집중 패턴"
            default: label = "오늘의 제안"
            }
            return InsightSignal(label: label, text: message)
        }
    }

    static func conditionLabel(_ data: [String: Any]) -> String {
        let condition = data["condition"] as? [String: Any] ?? [:]
        return string(condition["label"]) ?? "기록 수집 중"
    }

    static func string(_ value: Any?) -> String? {
        guard let value = value as? String else { return nil }
        let text = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !["null", "<null>", "nil"].contains(text.lowercased()) else { return nil }
        return text
    }

    static func dateLabel(_ date: String, includeWeekday: Bool = false) -> String {
        if includeWeekday, let day = ScheduleClock.parse(date + "T12:00:00") {
            let formatter = DateFormatter()
            formatter.calendar = ScheduleClock.calendar
            formatter.timeZone = ScheduleClock.timeZone
            formatter.locale = Locale(identifier: "ko_KR")
            formatter.dateFormat = "M월 d일 EEEE"
            return formatter.string(from: day)
        }
        let parts = date.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return date }
        return "\(parts[1])월 \(parts[2])일"
    }

    static func shortDate(_ date: String) -> String {
        let parts = date.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return date }
        return "\(parts[1])/\(parts[2])"
    }
}
